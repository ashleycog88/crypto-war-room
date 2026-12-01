"""Order-dependence guard: wallets / coinalyze / github_sweep must not capture a test's fake time.sleep / time.time
when they are first imported inside another test (the flaky test_jrn405 in the independent check)."""
import os
import subprocess
import sys

CODE = """
import time
real_sleep, real_time = time.sleep, time.time
time.sleep = lambda s: (_ for _ in ()).throw(AssertionError("fake sleep captured"))
time.time = lambda: 0.0
import wallets as wl, coinalyze as ca, github_sweep as gs
time.sleep, time.time = real_sleep, real_time
es = wl.Etherscan("K", None, {})
assert abs(es.clock() - time.time()) < 5, "fake clock captured"
es.sleep(0)
ca.Coinalyze(None, "K").sleep(0)
sw = gs.Sweep(None, None, gs.new_state(), lambda: None)
assert abs(sw.clock() - time.time()) < 5
sw.sleep(0)
print("ok")
"""


def test_clients_bind_sleep_and_clock_at_call_time():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run([sys.executable, "-c", CODE], cwd=root, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, PYTHONPATH=root))
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr[-500:]
