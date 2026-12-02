"""Our wrapper: prints every Python-level network event (sys.audit) to stderr, then runs the target script."""
import runpy
import sys


def hook(ev, args):
    if ev.startswith("socket.") and ev not in ("socket.__new__",):
        print("NETAUDIT", ev, repr(args)[:200], file=sys.stderr, flush=True)


sys.addaudithook(hook)
target = sys.argv[1]
sys.argv = sys.argv[1:]
runpy.run_path(target, run_name="__main__")
