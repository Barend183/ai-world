"""Track exactly one submitted Kaggle kernel version; never fall back to latest."""
import argparse
import re
import subprocess
import time
from pathlib import Path

TERMINAL_FAILURE = {"ERROR", "CANCEL_REQUESTED", "CANCEL_ACKNOWLEDGED", "CANCELED", "CANCELLED", "FAILED"}
ACTIVE = {"QUEUED", "RUNNING", "PENDING", "COMPILING", "PROVISIONING"}


def submitted_ref(owner, slug, output):
    match = re.findall(r"^Kernel version ([1-9][0-9]*) successfully pushed\.", output, re.M)
    if len(match) != 1 or "not valid dataset sources" in output.lower():
        raise ValueError("Kaggle did not confirm exactly one valid submitted version.")
    return f"{owner}/{slug}/{match[0]}"


def worker_state(ref, output):
    states = re.findall(rf'^{re.escape(ref)} has status "(?:KernelWorkerStatus\.)?([A-Z_]+)"\s*$', output, re.M)
    return states[0] if len(states) == 1 else None


def wait(ref, attempts, interval, query=None, sleep=time.sleep):
    if query is None:
        def query():
            return subprocess.run(["kaggle", "kernels", "status", ref], capture_output=True,
                                  text=True, timeout=60, check=True).stdout
    missed = 0
    for i in range(attempts):
        try:
            state = worker_state(ref, query())
        except (subprocess.SubprocessError, OSError):
            state = None
        print(f"Kaggle status check {i + 1}: {state or 'unavailable'}", flush=True)
        if state == "COMPLETE":
            return 0
        if state in TERMINAL_FAILURE:
            return 2
        missed = 0 if state in ACTIVE else missed + 1
        if missed >= 5:
            return 3
        if i + 1 < attempts:
            sleep(interval)
    return 3


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    pushed = sub.add_parser("pushed")
    for arg in ("owner", "slug", "path"):
        pushed.add_argument(arg)
    waiting = sub.add_parser("wait")
    waiting.add_argument("ref")
    waiting.add_argument("--attempts", type=int, default=150)
    waiting.add_argument("--interval", type=int, default=120)
    args = parser.parse_args()
    if args.command == "pushed":
        try:
            print(submitted_ref(args.owner, args.slug, Path(args.path).read_text(encoding="utf-8")))
        except ValueError as error:
            parser.exit(1, f"{error}\n")
        return 0
    return wait(args.ref, args.attempts, args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
