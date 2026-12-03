"""Phase 13b Part A: locked sandbox for downloaded strategy code (lab only; the live bot never imports this).
Isolation (all kernel-enforced, no unshare/namespaces — the pod lacks CAP_SYS_ADMIN):
  chroot into SBX (copy of the Python runtime + shared libraries only: no /app, /root, /proc, /etc secrets, .git)
  -> setuid/setgid nobody (all capabilities dropped) -> no_new_privs
  -> seccomp: connect / listen / accept / sendmsg / sendto-with-address and escape syscalls kill the
     process (SIGSYS). Creating a socket is allowed and bind (an IPv6 probe binds ::1 port 0 at import) but it can never reach
     anything: no connect, no addressed send, no listening, no raw sockets (no CAP_NET_RAW as nobody).
  -> rlimits: CPU seconds, address space, file size, open files, processes; wall-clock timeout
  -> empty environment; price data is root-owned read-only; each run gets its own /work/<id>."""
import ctypes
import json
import os
import resource
import shutil
import signal
import subprocess
import time

SBX = os.environ.get("SBX_ROOT", "/sbx/root")
NOBODY = 65534
KILL = 0x80000000  # SCMP_ACT_KILL_PROCESS
ALLOW = 0x7FFF0000
DENY = ("connect", "listen", "accept", "accept4", "sendmsg", "sendmmsg", "ptrace", "process_vm_readv", "process_vm_writev", "mount", "umount2", "unshare", "setns", "bpf",
        "keyctl", "add_key", "request_key", "perf_event_open", "io_uring_setup", "init_module", "finit_module",
        "kexec_load", "pivot_root", "chroot", "open_by_handle_at", "name_to_handle_at")
AUDIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_data", "p13b", "sandbox_audit.jsonl")


def _seccomp(act=KILL):
    lib = ctypes.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_rule_add_array.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint, ctypes.c_void_p]
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    ctx = lib.seccomp_init(ALLOW)
    for name in DENY:
        nr = lib.seccomp_syscall_resolve_name(name.encode())
        if nr >= 0 and lib.seccomp_rule_add_array(ctx, act, nr, 0, None) != 0:
            os._exit(97)
    class Cmp(ctypes.Structure):
        _fields_ = [("arg", ctypes.c_uint), ("op", ctypes.c_int), ("a", ctypes.c_uint64), ("b", ctypes.c_uint64)]
    ne_null = Cmp(4, 1, 0, 0)  # sendto with a destination address (send() on a connected/paired socket is fine)
    if lib.seccomp_rule_add_array(ctx, act, lib.seccomp_syscall_resolve_name(b"sendto"), 1, ctypes.byref(ne_null)) != 0:
        os._exit(96)
    if lib.seccomp_load(ctx) != 0:
        os._exit(98)


def _enter(work, cpu_s, mem_mb, act=KILL):
    def pre():
        if NETNS:
            _netns()
        os.chroot(SBX)
        os.chdir(work)
        os.setgroups([])
        os.setgid(NOBODY)
        os.setuid(NOBODY)
        os.umask(0o077)
        _seccomp(act)
        # limits last: a big parent (e.g. a full pytest run) already exceeds RLIMIT_AS, so nothing may allocate after this
        for r, v in ((resource.RLIMIT_CPU, cpu_s), (resource.RLIMIT_AS, mem_mb << 20),
                     (resource.RLIMIT_FSIZE, 512 << 20), (resource.RLIMIT_NOFILE, 256), (resource.RLIMIT_NPROC, 512)):
            resource.setrlimit(r, (v, v))
    return pre


def _outside(err, work):
    import re
    for m in re.finditer(r"(PermissionError|FileNotFoundError|IsADirectoryError): \[Errno \d+\] [^:]+: '([^']+)'", err):
        p = os.path.normpath(os.path.join(work, m.group(2)))
        if p.startswith(work):
            continue
        if m.group(1) == "PermissionError" or not p.startswith(("/data", "/opt", "/usr", "/code")):
            return True  # writing to read-only data, or reaching for files that are not in the sandbox
    return False


def build():
    """Idempotent: copy only the Python runtime + shared libraries into SBX, minimal /etc and /dev, a sandbox venv, /data, /work."""
    if not os.path.isdir(os.path.join(SBX, "usr")):
        arch = os.uname().machine  # aarch64 on the pod, x86_64 on GitHub runners (13c sweep run)
        loader = "usr/lib/ld-linux-aarch64.so.1" if arch == "aarch64" else "usr/lib64/ld-linux-x86-64.so.2"
        for d in ("usr/local", f"usr/lib/{arch}-linux-gnu", "usr/share/zoneinfo", "usr/bin/env", "usr/bin/sh",
                  "usr/bin/dash", loader):
            dst = os.path.join(SBX, d)
            if not os.path.lexists("/" + d):
                if d in ("usr/share/zoneinfo", "usr/bin/dash"):  # optional (slim / bookworm images may lack tzdata)
                    continue
                raise RuntimeError(f"/{d} is missing on this machine (needed inside the sandbox)")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            subprocess.run(["cp", "-a", "/" + d, dst], check=True, capture_output=True, text=True)
        for d in ("bin", "lib", "lib64", "sbin"):
            if os.path.islink("/" + d):
                os.symlink(os.readlink("/" + d), os.path.join(SBX, d))
    os.makedirs(os.path.join(SBX, "etc"), exist_ok=True)
    os.makedirs(os.path.join(SBX, "opt"), exist_ok=True)
    open(os.path.join(SBX, "etc", "passwd"), "w").write("nobody:x:65534:65534::/work:/usr/sbin/nologin\n")
    open(os.path.join(SBX, "etc", "group"), "w").write("nogroup:x:65534:\n")
    if os.path.exists("/etc/ld.so.cache"):
        shutil.copy("/etc/ld.so.cache", os.path.join(SBX, "etc"))
    dev = os.path.join(SBX, "dev")
    os.makedirs(dev, exist_ok=True)
    for n, mn in (("null", (1, 3)), ("zero", (1, 5)), ("urandom", (1, 9)), ("random", (1, 8))):
        p = os.path.join(dev, n)
        if not os.path.exists(p):
            os.mknod(p, 0o666 | 0o020000, os.makedev(*mn))
    os.makedirs(os.path.join(dev, "shm"), exist_ok=True)  # sandbox-local scratch for POSIX shared memory (not host shm)
    os.chmod(os.path.join(dev, "shm"), 0o1777)
    for d, mode in (("data", 0o755), ("work", 0o711), ("opt", 0o755), ("code", 0o755)):
        os.makedirs(os.path.join(SBX, d), exist_ok=True)
        os.chmod(os.path.join(SBX, d), mode)
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sandbox13b_files")
    for f in os.listdir(here):  # our drivers (kept in the repo; the pod may lose /sbx); locks/ stays host-side
        if os.path.isfile(os.path.join(here, f)):
            shutil.copy(os.path.join(here, f), os.path.join(SBX, "opt", f))
    os.makedirs(os.path.join(SBX, "data", "ft"), exist_ok=True)
    return SBX


CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_data", "p13b", "cache")
VENVS = {"venv": "pyne", "ft": "ft", "ft2025": "ft2025", "ft2024": "ft2024"}  # sandbox venv -> cache/<name>_requirements.lock + cache/wheels_<name>


def ensure():
    """The pod can lose /sbx: rebuild it from the persistent caches under backtest_data/p13b (hash-locked wheels,
    pinned code, converted data). Serialised with a lock file so parallel workers rebuild once."""
    import fcntl
    os.makedirs(CACHE, exist_ok=True)
    with open(os.path.join(CACHE, ".lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        build()
        for v, name in VENVS.items():
            lock = os.path.join(CACHE, f"{name}_requirements.lock")
            dst = os.path.join(SBX, "opt", v)
            if os.path.exists(lock) and not os.path.exists(os.path.join(dst, ".ok")):
                shutil.rmtree(dst, ignore_errors=True)
                subprocess.run(["/usr/local/bin/python3.11", "-m", "venv", dst], check=True)
                subprocess.run([os.path.join(dst, "bin", "pip"), "install", "-q", "--require-hashes", "--no-deps",
                                "--no-index", "--find-links", os.path.join(CACHE, f"wheels_{name}"), "-r", lock], check=True)
                extra = os.path.join(CACHE, f"{name}_extra.lock")  # root-approved indicator allowlist
                if os.path.exists(extra):
                    subprocess.run([os.path.join(dst, "bin", "pip"), "install", "-q", "--require-hashes", "--no-deps",
                                    "--no-index", "--find-links", os.path.join(CACHE, f"wheels_{name}"), "-r", extra],
                                   check=True)
                open(os.path.join(dst, ".ok"), "w").close()
        src = os.path.join(os.path.dirname(CACHE), "src")
        for repo in [x for x in os.listdir(src) if os.path.isdir(os.path.join(src, x))] if os.path.isdir(src) else []:
            d = os.path.join(SBX, "code", repo)
            if not os.path.exists(d):
                shutil.copytree(os.path.join(src, repo), d, ignore=shutil.ignore_patterns(".git"))
        for sub, dst in (("ohlcv", "data/ohlcv"), ("ft_binance", "data/ft/binance")):
            if os.path.isdir(os.path.join(CACHE, sub)) and not os.path.exists(os.path.join(SBX, dst)):
                shutil.copytree(os.path.join(CACHE, sub), os.path.join(SBX, dst))
        mk = os.path.join(os.path.dirname(CACHE), "binance_spot_markets.json")
        if os.path.exists(mk):
            shutil.copy(mk, os.path.join(SBX, "data", "ft", "markets.json"))
        subprocess.run(["chown", "-R", "root:root", os.path.join(SBX, "code"), os.path.join(SBX, "data")], check=True)
        subprocess.run(["chmod", "-R", "a+rX,go-w", os.path.join(SBX, "code"), os.path.join(SBX, "data")], check=True)


NETNS = os.environ.get("SBX_NETNS") == "1"  # 13c sweep run: also an empty network namespace where the runner allows it


def netns_ok():
    return subprocess.run(["unshare", "--net", "true"], capture_output=True).returncode == 0


def _netns():
    """Fresh, empty network namespace for this process (root, before chroot/setuid); fails closed."""
    if ctypes.CDLL(None, use_errno=True).unshare(0x40000000) != 0:  # CLONE_NEWNET
        raise OSError(ctypes.get_errno(), "unshare(CLONE_NEWNET) failed")


def run(run_id, argv, cpu_s=600, mem_mb=4096, wall_s=900, files=None, debug_errno=False):
    """Run argv (paths inside the sandbox) as nobody in /work/<run_id>. -> dict(status, reason, rc, out, err, dir).
    With SBX_NETNS=1 the process starts in a fresh network namespace (no interfaces) on top of seccomp."""

    work = os.path.join("/work", run_id)
    host = SBX + work
    shutil.rmtree(host, ignore_errors=True)
    os.makedirs(host)
    for name, text in (files or {}).items():
        open(os.path.join(host, name), "w").write(text)
    os.chown(host, NOBODY, NOBODY)
    for f in os.listdir(host):
        os.chown(os.path.join(host, f), NOBODY, NOBODY)
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": work, "TMPDIR": work,
           "PYTHONDONTWRITEBYTECODE": "1", "MPLCONFIGDIR": work, "OMP_NUM_THREADS": "1", "NUMBA_DISABLE_JIT": "0"}
    t0 = time.time()
    try:
        p = subprocess.run(argv, env=env, preexec_fn=_enter(work, cpu_s, mem_mb, 0x00050001 if debug_errno else KILL), capture_output=True, text=True,
                           timeout=wall_s, close_fds=True, cwd="/")
        rc, out, err = p.returncode, p.stdout[-20000:], p.stderr[-20000:]
    except subprocess.TimeoutExpired as e:
        rc, out, err = "timeout", (e.stdout or b"")[-2000:], (e.stderr or b"")[-2000:]
    status, reason = "ok", ""
    if rc == "timeout":
        status, reason = "blocked", "wall-clock limit"
    elif rc == -signal.SIGSYS:
        status, reason = "blocked", "forbidden system call (network or escape attempt)"
    elif rc == -signal.SIGXCPU:
        status, reason = "blocked", "CPU limit"
    elif rc == -signal.SIGKILL:
        status, reason = "blocked", "killed (memory guard or limit)"
    elif rc != 0 and "MemoryError" in str(err):
        status, reason = "blocked", "memory limit"
    elif rc != 0 and _outside(str(err), work):
        status, reason = "blocked", "file access outside its folder"
    elif rc != 0:
        status, reason = "error", (str(err).strip().splitlines() or ["exit %s" % rc])[-1][:200]
    rec = {"run": run_id, "status": status, "reason": reason, "rc": rc if isinstance(rc, int) else -1,
           "secs": round(time.time() - t0, 1)}
    os.makedirs(os.path.dirname(AUDIT), exist_ok=True)
    with open(AUDIT, "a") as f:
        f.write(json.dumps(rec) + "\n")
    return dict(rec, out=out, err=err, dir=host)
