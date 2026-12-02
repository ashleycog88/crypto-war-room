"""Host-side guard (our code): the pod has an 8 GB memory limit; kill the largest sandbox (nobody) process
when anonymous memory passes 6.5 GB, so a strategy can never take the pod down."""
import os
import signal
import time

LIMIT = 6.5 * 2 ** 30
while True:
    anon = next(int(x.split()[1]) for x in open("/sys/fs/cgroup/memory.stat") if x.startswith("anon "))
    if anon > LIMIT:
        best = None
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                st = open(f"/proc/{pid}/status").read()
                uid = int(st.split("Uid:")[1].split()[0])
                rss = int(st.split("VmRSS:")[1].split()[0]) if "VmRSS:" in st else 0
            except (OSError, IndexError, ValueError):
                continue
            if uid == 65534 and (best is None or rss > best[1]):
                best = (int(pid), rss)
        if best:
            os.kill(best[0], signal.SIGKILL)
            with open("/app/backtest_data/p13b/memguard.log", "a") as f:
                f.write(f"{time.strftime('%H:%M:%S')} killed {best[0]} rss {best[1] // 1024} MB anon {anon >> 20} MB\n")
    time.sleep(2)
