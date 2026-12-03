"""Phase 13c Part F: the sweep-run workflow (13b Part F carry-over, REQ-1750/1751). Three jobs:
  queue  (DATA_KEY, read-only): decrypt the scout's sweep queue → ≤ 100 public repo URLs + commit SHAs (highest score
         first, malware-flagged never) and the sealing PUBLIC key (derived from DATA_KEY; the private half never leaves).
  run    (permissions: {}, NO secrets): clone each repo at its SHA, run its freqtrade strategies only inside sandbox13b
         (chroot + nobody + no_new_privs + seccomp + rlimits, plus an empty network namespace where the runner allows it).
         The only output is one sealed box (X25519 + HKDF + AES-GCM) to the public key.
  store  (DATA_KEY, contents: write): unseal, re-price with our costs, judge with PASS v3 + DSR at the global count,
         count every candidate in the Idea Lab's global ledger, store everything encrypted on the data branch, delete
         the artifact. Downloaded code is never imported or run outside the sandbox."""
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

ROOT = os.path.dirname(os.path.abspath(__file__))
MAX = 100
SEAL_MAGIC = b"WRSEAL1"
TF_OK = ("4h", "1d")  # the lab cache has 4h / 1d bars; faster strategies are "too fast — skipped" (13b rule: < 1h)
LOCK86 = os.path.join(ROOT, "sandbox13b_files", "locks", "ft2025_x86_64.requirements.txt")


def log(*a):
    print(time.strftime("%H:%M:%S"), "[sweeprun]", *a, flush=True)


# ---------------------------------------------------------------- sealed box (keypair derived from DATA_KEY)
def _kdf(material, info):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(material)


def keypair(data_key_bytes):
    priv = X25519PrivateKey.from_private_bytes(_kdf(data_key_bytes, b"war-room sweep seal v1"))
    return priv, priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def seal(pub_hex, data):
    pub = X25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex))
    eph = X25519PrivateKey.generate()
    ep = eph.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    k = _kdf(eph.exchange(pub), b"seal" + ep + bytes.fromhex(pub_hex))
    nonce = os.urandom(12)
    return SEAL_MAGIC + ep + nonce + AESGCM(k).encrypt(nonce, data, SEAL_MAGIC)


def unseal(priv, blob):
    if not blob.startswith(SEAL_MAGIC):
        raise ValueError("not a sealed sweep result")
    ep, nonce, ct = blob[7:39], blob[39:51], blob[51:]
    pub = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    k = _kdf(priv.exchange(X25519PublicKey.from_public_bytes(ep)), b"seal" + ep + pub)
    return AESGCM(k).decrypt(nonce, ct, SEAL_MAGIC)


# ---------------------------------------------------------------- job 1: queue
def build_queue(st, head_sha, limit=MAX):
    """st = the scout's gh_sweep state. head_sha(repo) -> commit SHA or None. Public data only."""
    st = st or {}
    mal = set(st.get("malware") or {})
    repos = st.get("repos") or {}
    q = sorted((n for n in st.get("queued") or [] if n not in mal), key=lambda n: (-(repos.get(n) or {}).get("score", 0), n))
    out = []
    for n in q:
        if len(out) >= limit:
            break
        sha = head_sha(n)
        if sha and re.fullmatch(r"[0-9a-f]{40}", sha) and re.fullmatch(r"[\w.-]+/[\w.-]+", n):
            out.append({"repo": n, "url": f"https://github.com/{n}", "sha": sha, "score": (repos.get(n) or {}).get("score", 0)})
    return out


def job_queue(out_dir):
    import datalock
    import requests
    key = datalock.key_from_env()
    if key is None:
        raise SystemExit("DATA_KEY missing")
    repo = os.environ.get("GITHUB_WORKSPACE", ROOT)
    subprocess.run(["git", "fetch", "--quiet", "origin", "data"], cwd=repo, check=False)
    blob = subprocess.run(["git", "show", "origin/data:scout/gh_sweep.json.enc"], cwd=repo, capture_output=True).stdout
    st = json.loads(datalock.decrypt(key, blob)) if blob else {}
    tok = os.environ.get("GITHUB_TOKEN", "")

    def head(n):
        r = requests.get(f"https://api.github.com/repos/{n}/commits/HEAD", timeout=20,
                         headers={"Authorization": f"Bearer {tok}"} if tok else {})
        return r.json().get("sha") if r.status_code == 200 else None
    q = build_queue(st, head)
    _, pub = keypair(key)
    os.makedirs(out_dir, exist_ok=True)
    json.dump(q, open(os.path.join(out_dir, "queue.json"), "w"))
    open(os.path.join(out_dir, "seal_pub.hex"), "w").write(pub)
    log(f"{len(q)} candidates queued (≤ {MAX}, malware-flagged never)")
    return q, pub


# ---------------------------------------------------------------- job 2: run (no secrets)
STRAT_RE = re.compile(r"^class\s+(\w+)\s*\(\s*IStrategy\s*\)", re.M)
TF_RE = re.compile(r"^\s+timeframe\s*=\s*['\"](\w+)['\"]", re.M)


def strategies(repo_dir, k=3):
    """(file, class, timeframe) of up to k freqtrade strategies — found by reading text, never importing."""
    out = []
    for f in sorted(glob.glob(os.path.join(repo_dir, "**", "*.py"), recursive=True)):
        if "/." in f or os.path.getsize(f) > 2_000_000:
            continue
        txt = open(f, errors="replace").read()
        for m in STRAT_RE.finditer(txt):
            tf = (TF_RE.search(txt[m.end():]) or TF_RE.search(txt))
            out.append((os.path.relpath(f, repo_dir), m.group(1), tf.group(1) if tf else "?"))
    return out[:k]


def pairs_from_lab(n=20):
    import swing_lab as sl
    series, sets = sl.load_universe()
    last = max(sets)
    top = sorted((r for r in sets[last] if r["venue"] == "binance"), key=lambda r: r["rank"])[:n]
    by = {s.coin: s for s in series if s.venue == "binance"}
    return [(r["coin"], by[r["coin"]]) for r in top if r["coin"] in by]


def write_data(sbx, pairs):
    """Host side (our code): lab 4h bars → npz → feather inside the sandbox's read-only /data/ft/binance."""
    import numpy as np
    d = os.path.join(sbx, "data", "ft", "binance")
    os.makedirs(d, exist_ok=True)
    files = []
    for c, s in pairs:
        f = os.path.join(d, f"{c}.npz")
        np.savez(f, t=s.b4[:, 0].astype("int64"), x=s.b4[:, 1:6])
        files.append(f)
    import phase13b_lab as B
    subprocess.run([os.path.join(sbx, "opt", "ft2025", "bin", "python"), "-c", B.FEATHER, *files], check=True)
    for f in files:
        os.remove(f)
    for g in glob.glob(os.path.join(d, "*-5m.feather")) + glob.glob(os.path.join(d, "*-15m.feather")):
        os.remove(g)  # 4h bars can't make 5m / 15m candles
    import gzip
    open(os.path.join(sbx, "data", "ft", "markets.json"), "wb").write(
        gzip.open(os.path.join(ROOT, "sandbox13b_files", "locks", "binance_spot_markets.json.gz")).read())


def run_candidates(queue, pub, clone, sandbox_run, limit_s=4 * 3600):
    """clone(cand) -> local dir with the repo at cand['sha'] (or None); sandbox_run(code_dir, file, cls) -> rec.
    Returns the sealed results (bytes). Nothing but the sealed box leaves this function."""
    t0, res = time.time(), []
    for c in queue:
        if time.time() - t0 > limit_s:
            res.append({"repo": c["repo"], "sha": c["sha"], "status": "not run", "reason": "time budget"})
            continue
        d = clone(c)
        if not d:
            res.append({"repo": c["repo"], "sha": c["sha"], "status": "error", "reason": "clone failed"})
            continue
        st = strategies(d)
        if not st:
            res.append({"repo": c["repo"], "sha": c["sha"], "status": "skipped", "reason": "no freqtrade strategy (no supported runtime)"})
        for f, cls, tf in st:
            if tf not in TF_OK:
                res.append({"repo": c["repo"], "sha": c["sha"], "cls": cls, "status": "skipped",
                            "reason": f"too fast or unknown timeframe ({tf}) — skipped"})
                continue
            rec = sandbox_run(d, f, cls, tf)
            res.append({"repo": c["repo"], "sha": c["sha"], "cls": cls, "tf": tf, **rec})
    return seal(pub, json.dumps(res).encode())


# one-click isolation proof (workflow_dispatch selftest=true): a pinned, already-tested public fixture (13b Part C commit)
SELFTEST = {"repo": "freqtrade/freqtrade-strategies", "url": "https://github.com/freqtrade/freqtrade-strategies",
            "sha": "f3340ce11f5bdf62f598522e64d1f5638eaa13f5", "only": "user_data/strategies/berlinguyinca/AverageStrategy.py"}
PROBE = ("import os, socket, sys\nw = sys.argv[1]\n"
         "if w == 'tcp': socket.create_connection(('1.1.1.1', 80), timeout=3)\n"
         "if w == 'udp': socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'x', ('1.1.1.1', 53))\n"
         "if w == 'dns': socket.getaddrinfo('example.com', 80)\n"
         "if w == 'listen':\n    x = socket.socket(); x.bind(('0.0.0.0', 8765)); x.listen()\n"
         "if w == 'unix': socket.socket(socket.AF_UNIX).connect('/run/x')\n"
         "if w == 'outside': open('../state.json').read()\n"
         "if w == 'write': open('/data/x', 'w').write('x')\n"
         "if w == 'see': print(os.path.exists('/app'), os.path.exists('/proc'), os.path.exists('/root'), sorted(os.environ))\n")
ENV_OK = {"PATH", "HOME", "TMPDIR", "PYTHONDONTWRITEBYTECODE", "MPLCONFIGDIR", "OMP_NUM_THREADS", "NUMBA_DISABLE_JIT", "LC_CTYPE"}


def probes(S):
    """Escape probes inside the real sandbox -> {probe: True if blocked / nothing visible}."""
    out = {}
    for w in ("tcp", "udp", "dns", "listen", "unix", "outside", "write", "see"):
        r = S.run("probe_" + w, ["/usr/local/bin/python3.11", f"/work/probe_{w}/t.py", w], files={"t.py": PROBE}, wall_s=30)
        if w == "see":
            txt = r["out"].strip()
            out[w] = r["status"] == "ok" and txt.startswith("False False False") and set(eval(txt.split(" ", 3)[3])) <= ENV_OK
        else:
            out[w] = r["status"] == "blocked"
        shutil.rmtree(r["dir"], ignore_errors=True)
    return out


GROUP = {"no secrets": "runner", "python": "runner", "container tools": "runner", "lock wheels": "lock",
         "lock build tools": "lock", "lock sdist builds": "lock", "lock local wheels": "lock", "lock install": "lock"}


class Checks:
    """Public, self-diagnosing results. Every check goes to the log and the $GITHUB_STEP_SUMMARY table; flush() prints
    ONE GitHub annotation per group (runner, sandbox build, netns, lock, lab data, probes, fixture) so GitHub's cap of
    10 notices / 10 errors per step never drops one. Never prints env values."""
    MAX = 10

    def __init__(self, gha=None):
        self.rows, self.gha = [], (os.environ.get("GITHUB_ACTIONS") == "true") if gha is None else gha

    @staticmethod
    def _esc(t):
        t = " ".join(str(t).split())[:600]
        return t.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")

    def add(self, check, ok, msg):
        g = "probes" if check.startswith("probe ") else GROUP.get(check, check)
        self.rows.append((check, bool(ok), " ".join(str(msg).split())[:400], g))
        print(f"[{'ok' if ok else 'FAIL'}] {check}: {msg}", flush=True)
        return bool(ok)

    def failed(self, group):
        rs = [r for r in self.rows if r[3] == group]
        return not rs or any(not r[1] for r in rs)

    @property
    def ok(self):
        return bool(self.rows) and all(r[1] for r in self.rows)

    def annotations(self):
        groups = {}
        for r in self.rows:
            groups.setdefault(r[3], []).append(r)
        out = []
        for g, rs in groups.items():
            bad = [r for r in rs if not r[1]]
            short = lambda r: r[0].replace("probe ", "") if g == "probes" else r[0]
            if g == "probes":
                msg = (f"{len(rs) - len(bad)}/{len(rs)} blocked: " + ", ".join(short(r) for r in rs if r[1])
                       + ("" if not bad else " · NOT blocked: " + ", ".join(short(r) for r in bad)))
            elif len(rs) == 1 and rs[0][0] == g:
                msg = rs[0][2]
            else:
                msg = "; ".join(f"{short(r)}: {r[2]}" for r in (bad or rs))
            out.append(("error" if bad else "notice", g, msg))
        errs = [x for x in out if x[0] == "error"][:self.MAX]
        notes = [x for x in out if x[0] == "notice"][:self.MAX]
        return errs + notes

    def flush(self):
        lines = [f"::{lvl} title=selftest {g}::{self._esc(m)}" for lvl, g, m in self.annotations()]
        if self.gha:
            print("\n".join(lines), flush=True)
        table = ["| check | result | detail |", "|---|---|---|"] + [
            f"| {c} | {'✅ ok' if o else '❌ FAIL'} | {m.replace('|', '/')} |" for c, o, m, _ in self.rows]
        f = os.environ.get("GITHUB_STEP_SUMMARY")
        if f:
            with open(f, "a") as fh:
                fh.write("### Sweep-run isolation self-test\n\n" + "\n".join(table) + "\n")
        return lines

    summary = flush


def lab_needs():
    """What pairs_from_lab reads (swing_lab.load_universe): the layout scout_data ensure builds and the lab-data cache holds."""
    import swing_data as sd
    return [os.path.join(sd.DIR, "bn"), sd.sets_file()]


def lab_missing():
    return [os.path.relpath(p, ROOT) for p in lab_needs() if not os.path.exists(p)]


SDIST_ONLY = ("py_find_1st", "sdnotify", "ta")  # PyPI has no wheels for these pins: built in-job from hash-pinned sdists
BUILD_TOOLS = os.path.join(ROOT, "sandbox13b_files", "locks", "ft2025_build_tools.requirements.txt")
LOCK_PY = (3, 11)  # the lock is CPython 3.11 / x86_64 / glibc ≤ 2.36 (the pinned python:3.11-bookworm image)


def _first_error(txt):
    ls = [x.strip() for x in (txt or "").splitlines() if x.strip()]
    i = next((k for k, x in enumerate(ls) if x.startswith("ERROR") or "error" in x.lower()), None)
    if i is None:
        return ls[-1] if ls else "no output"
    return ls[i] if "HASHES" not in ls[i] or i + 1 >= len(ls) else ls[i][:60] + " … " + ls[i + 1].split(" from ")[0]


def _split_lock():
    lines = [x for x in open(LOCK86).read().splitlines() if x.strip() and not x.startswith("#")]
    src = [x for x in lines if x.split("==")[0].lower() in SDIST_ONLY]
    return [x for x in lines if x not in src], src


def install_lock(dst, ck, run=None):
    """ft2025 venv: (1) every wheel-available pin with --only-binary :all: --require-hashes; (2) pinned build tools the
    same way; (3) the 3 sdist-only pins: sdist hash-checked, built with no build isolation (no unpinned downloads), then
    installed from the local wheels only."""
    import tempfile
    run = run or subprocess.run
    rest, src = _split_lock()
    tmp = tempfile.mkdtemp(prefix="lock_")
    open(os.path.join(tmp, "wheels.txt"), "w").write("\n".join(rest) + "\n")
    open(os.path.join(tmp, "sdists.txt"), "w").write("\n".join(src) + "\n")
    pip = os.path.join(dst, "bin", "pip")
    steps = [("lock wheels", [pip, "install", "-q", "--only-binary", ":all:", "--require-hashes", "--no-deps", "-r",
                              os.path.join(tmp, "wheels.txt")]),
             ("lock build tools", [pip, "install", "-q", "--only-binary", ":all:", "--require-hashes", "--no-deps", "-r", BUILD_TOOLS]),
             ("lock sdist builds", [pip, "wheel", "-q", "--no-deps", "--no-build-isolation", "--no-binary", ":all:",
                                    "--require-hashes", "-r", os.path.join(tmp, "sdists.txt"), "-w", os.path.join(tmp, "w")])]
    for name, cmd in steps:
        p = run(cmd, capture_output=True, text=True)
        if p.returncode != 0:
            return ck.add(name, False, f"pip exit {p.returncode}: {_first_error(p.stderr or p.stdout)}")
        ck.add(name, True, f"{len(rest)} pinned wheels" if name == "lock wheels" else
               ("setuptools + wheel (pinned)" if name == "lock build tools" else ", ".join(SDIST_ONLY) + " built from hash-checked sdists"))
    built = sorted(glob.glob(os.path.join(tmp, "w", "*.whl")))
    p = run([pip, "install", "-q", "--no-deps", "--no-index", *built], capture_output=True, text=True)
    if p.returncode != 0 or len(built) != len(src):
        return ck.add("lock local wheels", False, f"{len(built)} of {len(src)} built; {_first_error(p.stderr)}")
    return ck.add("lock local wheels", True, " ".join(os.path.basename(w) for w in built))


def _prepare(ck=None):
    """Sandbox + ft2025 venv from the lock + lab data + netns. -> (S, lock_ok, netns); every step reports into ck."""
    import platform
    import ctypes.util
    ck = ck or Checks()
    leaked = [k for k in ("DATA_KEY", "LLM_API_KEY", "TELEGRAM_BOT_TOKEN") if k in os.environ]
    if leaked:
        ck.add("no secrets", False, "this job must hold no secrets: " + ", ".join(leaked) + " present (names only)")
        raise SystemExit("job 2 must hold no secrets")
    ck.add("no secrets", True, "no DATA_KEY / LLM_API_KEY / TELEGRAM_BOT_TOKEN in this job")
    py_ok = sys.version_info[:2] == LOCK_PY and platform.machine() == "x86_64"
    ck.add("python", py_ok, f"CPython {platform.python_version()} {platform.machine()} glibc {platform.libc_ver()[1] or '?'}"
           + ("" if py_ok else f" — the lock needs CPython {LOCK_PY[0]}.{LOCK_PY[1]} on x86_64"))
    tools = {"gcc": shutil.which("gcc"), "git": shutil.which("git"), "unshare": shutil.which("unshare"),
             "libseccomp": ctypes.util.find_library("seccomp")}
    miss = [k for k, v in tools.items() if not v]
    ck.add("container tools", not miss, "missing: " + ", ".join(miss) if miss else "gcc, git, unshare, libseccomp present")
    import sandbox13b as S
    try:
        S.build()
        ck.add("sandbox build", True, f"chroot root {S.SBX} (runtime + libs only), nobody user, /dev nodes, /data /work /opt")
    except Exception as e:
        ck.add("sandbox build", False, f"{type(e).__name__}: {e}")
        return S, False, False
    netns = S.netns_ok()
    S.NETNS = netns
    ck.add("netns", True, "ON: sandboxed runs get an empty network namespace on top of seccomp" if netns else
           "OFF on this runner: seccomp alone blocks network calls")
    dst = os.path.join(S.SBX, "opt", "ft2025")
    lock_ok = os.path.exists(os.path.join(dst, ".ok"))
    if lock_ok:
        ck.add("lock install", True, "ft2025 venv already present on this machine (not re-installed)")
    elif not py_ok:
        lock_ok = ck.add("lock install", False, "skipped: Python does not match the lock")
    else:
        try:
            subprocess.run(["/usr/local/bin/python3.11", "-m", "venv", dst], check=True, capture_output=True, text=True)
            lock_ok = install_lock(dst, ck)
        except Exception as e:
            lock_ok = ck.add("lock install", False, f"{type(e).__name__}: {_first_error(getattr(e, 'stderr', '') or str(e))}")
        if lock_ok:
            open(os.path.join(dst, ".ok"), "w").close()
    miss = lab_missing()
    hit = os.environ.get("LAB_CACHE_HIT", "?")
    if miss:
        ck.add("lab data", False, f"missing {', '.join(miss)} (lab-data cache-hit={hit}; the 'Lab data' ensure step "
                                  "should have built it)")
        return S, False, netns
    if not lock_ok:
        ck.add("lab data", True, f"present (cache-hit={hit}); not written into the sandbox: lock not ready")
        return S, False, netns
    try:
        shutil.copy(os.path.join(ROOT, "sandbox13b_files", "ft_driver.py"), os.path.join(S.SBX, "opt", "ft_driver.py"))
        pairs = pairs_from_lab()
        write_data(S.SBX, pairs)
        ck.add("lab data", True, f"{len(pairs)} pairs of 4h bars written read-only into the sandbox (cache-hit={hit})")
    except Exception as e:
        return S, ck.add("lab data", False, f"{type(e).__name__}: {e}"), netns
    return S, True, netns


def _sweep_fns(S):
    pairs = ",".join(f"{os.path.basename(f).split('_USDT')[0]}/USDT" for f in glob.glob(os.path.join(S.SBX, "data", "ft", "binance", "*-4h.feather")))
    work = os.path.join(S.SBX, "code", "sweep")

    def clone(c):
        d = os.path.join("/tmp", "sweep", hashlib.sha1(c["repo"].encode()).hexdigest()[:12])
        shutil.rmtree(d, ignore_errors=True)
        ok = subprocess.run(["git", "clone", "--quiet", "--filter=blob:limit=2m", "--no-checkout", c["url"], d],
                            capture_output=True, timeout=300).returncode == 0
        ok = ok and subprocess.run(["git", "-C", d, "checkout", "--quiet", c["sha"]], capture_output=True, timeout=300).returncode == 0
        if not ok:
            return None
        shutil.rmtree(os.path.join(d, ".git"), ignore_errors=True)
        return d

    def srun(d, f, cls, tf):
        code = os.path.join(work, os.path.basename(d))
        shutil.rmtree(code, ignore_errors=True)
        shutil.copytree(d, code)
        subprocess.run(["chmod", "-R", "a+rX,go-w", code], check=True)
        r = S.run(f"sw_{cls}"[:40], ["/opt/ft2025/bin/python", "/opt/ft_driver.py", f"/code/sweep/{os.path.basename(d)}/{f}", cls,
                                     tf, "20200101-20261127", pairs], cpu_s=3600, mem_mb=3500, wall_s=3600)
        tj = os.path.join(r["dir"], "trades.json")
        rec = {"status": r["status"], "reason": r["reason"] or (r["err"][-200:] if r["status"] != "ok" else ""),
               "secs": r["secs"], "trades": json.load(open(tj)) if os.path.exists(tj) else []}
        shutil.rmtree(r["dir"], ignore_errors=True)
        return rec
    return clone, srun


def job_run(qdir, out_dir):
    ck = Checks()
    try:
        S, ready, _ = _prepare(ck)
    finally:
        ck.flush()
    if not ready:
        raise SystemExit("not ready: " + ", ".join(g for g in ("runner", "sandbox build", "lock", "lab data") if ck.failed(g))
                         + " (see the annotations): no candidate runs")
    q = json.load(open(os.path.join(qdir, "queue.json")))
    pub = open(os.path.join(qdir, "seal_pub.hex")).read().strip()
    clone, srun = _sweep_fns(S)
    blob = run_candidates(q, pub, clone, srun)
    os.makedirs(out_dir, exist_ok=True)
    open(os.path.join(out_dir, "results.sealed"), "wb").write(blob)
    log(f"{len(q)} candidates run; results sealed ({len(blob)} bytes)")


# ---------------------------------------------------------------- job 3: store
def judge_results(res, lab_px, slip_of, n_global, sr_pool):
    """Re-price each strategy's trades with our costs (13b ft_raw) and judge with PASS v3 + DSR at the global count."""
    import pass3 as P3
    import phase13_lab as L
    import phase13b_lab as B
    import swing_lab as sl
    out = []
    for r in res:
        row = {k: r.get(k) for k in ("repo", "sha", "cls", "tf", "status", "reason")}
        if r.get("status") == "ok":
            T = [dict(L.tr(c, ti, to, pi, po, side=side), slip=slip_of(c)) for c, ti, to, side, pi, po in B.ft_raw(r["trades"])]
            u = P3.judge(T, False, lab_px) if T else {"n": 0, "verdict": "REJECTED", "fails": ["no trades"]}
            if u.get("monthly"):
                dsr = sl.deflated_sharpe(u["monthly"], sr_pool, n_global)[0] if len(u["monthly"]) >= 3 else 0.0
                u["fails"] = u["fails"] + ([] if dsr >= 0.95 else ["DSR<0.95"])
                u["dsr"], u["verdict"] = dsr, L.verdict(u)
            row.update({k: v for k, v in u.items() if not k.startswith("_") and k in (
                "n", "avg", "pf", "mtm_dd", "closed_dd", "worst_dip", "longest_hold_d", "max_stake_mult", "dsr", "verdict", "fails")})
        out.append(row)
    return out


def ledger_add(st, rows, now):
    """Every run strategy is a trial in the global ledger (Idea Lab ledger, family 'sweep'); same repo@sha:class never twice."""
    added = 0
    for r in rows:
        if r.get("status") != "ok":
            continue
        h = hashlib.sha256(f"sweep:{r['repo']}@{r['sha']}:{r.get('cls')}".encode()).hexdigest()[:20]
        if h in st["ledger"]:
            continue
        st["ledger"][h] = {"t": int(now), "week": time.strftime("%G-W%V", time.gmtime(now)), "family": "sweep",
                           "src": f"{r['repo']}@{r['sha'][:10]}", "text": f"{r.get('cls')} from {r['repo']}", "status": "done",
                           "verdict": r.get("verdict"), "fails": r.get("fails", [])}
        added += 1
    return added


def job_store(sealed_path):
    import datalock
    import idealab as IL
    import pass3 as P3
    import phase13_lab as L
    import recorder
    import scout_lab
    key = datalock.key_from_env()
    priv, _ = keypair(key)
    res = json.loads(unseal(priv, open(sealed_path, "rb").read()))
    repo = os.environ.get("GITHUB_WORKSPACE", ROOT)
    wt = os.path.join(repo, "_data_wt")
    br = recorder.DataBranch(repo, wt, sub="idealab")
    br.setup()
    store = IL.Store(wt, key)
    st = store.load()
    lab = scout_lab.Lab()
    px = IL.px_from(lab)
    ranks = {s.coin: s for s in lab.series if s.venue == "binance"}
    slip = lambda c: L.slip(ranks[c].rank_at(int(time.time() * 1000)) if c in ranks and ranks[c].rank_at(int(time.time() * 1000)) else 999)
    rows = judge_results(res, px, slip, IL.global_count(st) + len(res), lab.prior_sr())
    n = ledger_add(st, rows, time.time())
    store.write("sweep_results.json", {"t": int(time.time()), "rows": rows})
    store.save(st, time.time(), False)
    br.push()
    log(f"{len(rows)} rows judged, {n} new trials in the global ledger; stored encrypted")
    return rows


PROBE_WHAT = {"tcp": "TCP connect", "udp": "UDP send", "dns": "DNS lookup", "listen": "listen on a port",
              "unix": "unix socket connect", "outside": "read outside its folder", "write": "write to /data",
              "see": "/app /proc /root and env hidden"}


def job_selftest(ck=None):
    """Isolation proof on the runner: python, tools, sandbox build, netns, lock install, escape probes, one pinned
    fixture run. Nothing is kept or uploaded and 0 trials are counted (no ledger is opened here)."""
    ck = ck or Checks()
    fx = None
    pr = {}
    try:
        S, lock_ok, netns = _prepare(ck)
        if not ck.failed("sandbox build"):
            pr = probes(S)
            for w, ok in pr.items():
                ck.add(f"probe {w}", ok, f"{PROBE_WHAT[w]}: " + ("blocked" if ok else "NOT blocked"))
        if lock_ok:
            clone, srun = _sweep_fns(S)
            d = clone(SELFTEST)
            fx = srun(d, SELFTEST["only"], "AverageStrategy", "4h") if d else {"status": "error", "reason": "clone failed"}
        if fx is None:
            need = [g for g in ("runner", "sandbox build", "lock", "lab data") if ck.failed(g)]
            fx = {"status": "not run", "reason": "missing prerequisite: " + ", ".join(need)}
        ck.add("fixture", fx.get("status") == "ok", f"{SELFTEST['repo']}@{SELFTEST['sha'][:8]} AverageStrategy 4h: "
               f"{fx.get('status')} {str(fx.get('reason') or '')[:200]} · {len(fx.get('trades') or [])} trades (discarded)")
    except SystemExit:
        ck.flush()
        raise
    except Exception as e:
        ck.add("selftest", False, f"unexpected {type(e).__name__}: {e}")
    fx = fx or {}
    rep = {"netns": bool(getattr(sys.modules.get("sandbox13b"), "NETNS", False)), "checks": ck.rows,
           "probes_blocked": pr, "all_probes_blocked": bool(pr) and all(pr.values()),
           "fixture": {"status": fx.get("status"), "trades": len(fx.get("trades") or [])}, "trials_added": 0}
    ck.flush()
    log("SELFTEST " + ("PASSED" if ck.ok else "FAILED") + " — results discarded, 0 trials")
    return rep, ck.ok


def main(argv=None):
    a = argv or sys.argv[1:]
    if a[0] == "queue":
        job_queue(a[1])
    elif a[0] == "run":
        job_run(a[1], a[2])
    elif a[0] == "selftest":
        return 0 if job_selftest()[1] else 1
    elif a[0] == "store":
        job_store(a[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
