"""Runs inside the sandbox as nobody: argv = mode args... (our code; strategies are separate files)."""
import os, shutil, subprocess, sys, time
os.environ["PYNE_NO_LOGO"] = "1"
mode = sys.argv[1] if __name__ == "__main__" else None  # a spawn child re-imports this file as __mp_main__
os.makedirs("workdir/data", exist_ok=True)
os.makedirs("workdir/output", exist_ok=True)
os.makedirs("workdir/scripts", exist_ok=True)
if mode == "convert":
    for f in sys.argv[2:]:
        shutil.copy(f, "workdir/data/")
        b = os.path.basename(f)
        r = subprocess.run([sys.executable, "-c", "import sys; from pynecore.cli import app; sys.argv[0] = \"pyne\"; app()", "data", "convert-from", "workdir/data/" + b, "-p", "binance",
                            "-s", b.split("_")[0] + "USDT"], capture_output=True, text=True)
        print(b, r.returncode, r.stderr[-300:])
elif mode == "batch":
    import json
    src, jobs = sys.argv[2], sys.argv[3:]
    broker = "tv" if jobs[:1] == ["--broker=tv"] else "stop_first"  # default: conservative stop-first brackets
    jobs = [j for j in jobs if not j.startswith("--broker=")]
    shutil.copy(src, "workdir/scripts/")
    if os.path.isdir("/code/pynecore-strategies/scripts/lib"):
        shutil.copytree("/code/pynecore-strategies/scripts/lib", "workdir/scripts/lib", dirs_exist_ok=True)
    name = os.path.basename(src)[:-3]
    os.makedirs("res", exist_ok=True)
    import signal
    import multiprocessing
    _starts = multiprocessing.get_all_start_methods
    # request.security children: forkserver talks over a unix socket (connect/listen are killed in the sandbox);
    # spawn uses pipes only, so hide forkserver before pynecore picks its start method
    multiprocessing.get_all_start_methods = lambda: [m for m in _starts() if m != "forkserver"]
    from pynecore.cli import app as APP
    if broker == "stop_first":
        import pyne_stopfirst
        pyne_stopfirst.apply()
    open("res/_broker.txt", "w").write(broker)
    log = {}
    running = {}  # pid -> (key, t0)

    def reap():
        pid, status = os.wait()
        key, t0 = running.pop(pid)
        rc = os.waitstatus_to_exitcode(status)
        rc = "timeout" if rc == -signal.SIGALRM else rc
        err = open(f"job_{key}.log", errors="replace").read()[-600:]
        tc = f"workdir/output/{key}_trade.csv"
        if rc == 0 and os.path.exists(tc):
            shutil.move(tc, f"res/{key}.csv")
        log[key] = {"rc": rc, "secs": round(time.time() - t0, 1), "err": "" if rc == 0 else err}
        json.dump(log, open("res/_jobs.json", "w"))

    def hopeless():  # the first 10 jobs all failed the same way (e.g. a screener asking for other symbols): stop
        v = list(log.values())
        tail = {x["err"].strip().splitlines()[-1] if x["err"].strip() else str(x["rc"]) for x in v[:10]}
        return len(v) >= 10 and all(x["rc"] != 0 for x in v) and len(tail) == 1

    for job in jobs:
        key, f, t = job.split("|")
        coin = key.split("_")[0]
        sec = []
        for k, tf in (("1D", "1D"), ("D", "1D"), ("1W", "1W"), ("W", "1W"), ("240", "240")):
            if os.path.exists(f"/data/ohlcv/{coin}_{tf}.ohlcv"):
                sec += ["--security", f"{k}=/data/ohlcv/{coin}_{tf}.ohlcv"]
        while len(running) >= 3:  # 3 jobs side by side (screeners fork many security children); own output files
            reap()
        if hopeless() or any(x["rc"] != 0 and "No module named" in x["err"] for x in log.values()):
            break
        t0 = time.time()
        pid = os.fork()  # pynecore is imported once (above); each job runs in a forked child
        if pid == 0:
            fd = os.open(f"job_{key}.log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            os.dup2(fd, 1)
            os.dup2(fd, 2)
            signal.alarm(900)
            sys.argv = ["pyne", "run", "workdir/scripts/" + name + ".py", f"/data/ohlcv/{key}.ohlcv", "-f", f, "-t", t,
                        "--no-plot", "-tp", f"workdir/output/{key}_trade.csv", "-sp", f"workdir/output/{key}_strat.csv",
                        *sec]
            code = 0
            try:
                APP()
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
            except BaseException:
                import traceback
                traceback.print_exc()
                code = 1
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(code)
        running[pid] = (key, t0)
    while running:
        reap()
    if hopeless() and len(log) < len(jobs):
        log["_stopped"] = {"rc": "skipped", "secs": 0, "err": f"first 10 jobs failed the same way; {len(jobs) - len(log)} not run"}
        json.dump(log, open("res/_jobs.json", "w"))
elif mode == "run":
    src, data = sys.argv[2], sys.argv[3]
    shutil.copy(src, "workdir/scripts/")
    if os.path.isdir("/code/pynecore-strategies/scripts/lib"):
        shutil.copytree("/code/pynecore-strategies/scripts/lib", "workdir/scripts/lib", dirs_exist_ok=True)
    script = "workdir/scripts/" + os.path.basename(src)
    extra = sys.argv[4:]
    t0 = time.time()
    r = subprocess.run([sys.executable, "-c", "import sys; from pynecore.cli import app; sys.argv[0] = \"pyne\"; app()", "run", script, data, *extra], capture_output=True, text=True)
    print("RC", r.returncode, "SECS", round(time.time() - t0, 1))
    print(r.stdout[-1500:])
    print(r.stderr[-1500:], file=sys.stderr)
    sys.exit(r.returncode)
