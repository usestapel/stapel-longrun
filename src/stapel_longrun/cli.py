#!/usr/bin/env python3
"""longrun: run a long command while nobody waits for it.

  longrun start NAME [--handoff FILE] -- CMD [ARG...]   detach, print the run id, return at once
  longrun wait ID      block until it ends, print a short summary, exit with its code
  longrun status ID    same summary, without blocking (exit 75 while running)
  longrun stop ID      stop this run only
  longrun list         the latest 20 runs

The run survives the end of the agent and of the terminal. State: ~/.stapel/runs/ID
(log, status, a copy of the handoff); LONGRUN_DIR moves it. Exit 70: the run was lost
(reboot, kill). Do not put secrets on the command line: it is stored.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field

RUNNING, GREEN, RED, LOST = "RUNNING", "GREEN", "RED", "LOST"
EXIT_USAGE, EXIT_LOST, EXIT_RUNNING, EXIT_NOT_FOUND = 64, 70, 75, 127
PROBLEM = re.compile(
    r"(^FAILED|^ERROR|\bFAIL\b|^E  |AssertionError|Traceback|BUILD FAILED|error:|✗|× )"
)
_NAME = re.compile(r"[A-Za-z0-9._-]{1,60}")
_TAIL_BYTES = 2_000_000


class LongrunError(Exception):
    """A request that cannot be carried out; ``code`` is the exit code of the CLI."""

    def __init__(self, message: str, code: int = EXIT_USAGE) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Result:
    """What is known about a run. ``code`` is 75 while it runs and 70 when it was lost."""

    id: str
    state: str
    code: int
    seconds: float | None
    log: str
    handoff: str | None
    problems: list[str] = field(default_factory=list)
    tail: list[str] = field(default_factory=list)


def _root() -> str:
    return os.environ.get("LONGRUN_DIR") or os.path.expanduser("~/.stapel/runs")


def _dir(run_id: str) -> str:
    path = os.path.join(_root(), run_id)
    if "/" in run_id or run_id in ("", ".", "..") or not os.path.isdir(path):
        raise LongrunError("no run " + run_id)
    return path


def _load(path: str, name: str):
    try:
        with open(os.path.join(path, name), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def _save(path: str, name: str, data: object) -> None:
    target = os.path.join(path, name)
    with open(target + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(target + ".tmp", target)


def start(name: str, cmd: list[str], *, handoff: str | None = None, cwd: str | None = None) -> str:
    """Detach ``cmd`` and return the id of the run. The environment is inherited, not stored."""
    if not _NAME.fullmatch(name):
        raise LongrunError("NAME: latin letters, digits, . _ -")
    if not cmd:
        raise LongrunError("a command is needed")
    if handoff and not os.path.isfile(handoff):
        raise LongrunError("no handoff file " + handoff)
    where = os.path.abspath(cwd or os.getcwd())
    if not shutil.which(os.path.join(where, cmd[0]) if "/" in cmd[0] else cmd[0]):
        raise LongrunError("command not found: " + cmd[0], EXIT_NOT_FOUND)
    os.makedirs(_root(), mode=0o700, exist_ok=True)
    base = f"{name}-{time.strftime('%m%d-%H%M%S')}-{os.getpid()}"
    run_id, n = base, 1
    while True:
        path = os.path.join(_root(), run_id)
        try:
            os.mkdir(path, 0o700)
            break
        except FileExistsError:
            n += 1
            run_id = f"{base}-{n}"
    if handoff:
        shutil.copyfile(handoff, os.path.join(path, "handoff.md"))
    _save(path, "run.json", {"cmd": list(cmd), "cwd": where, "started": time.time()})
    # The runner inherits this lock and holds it until it ends, however it ends:
    # waiting is taking the lock, so there is no pid to poll and none to be reused.
    lock = os.open(os.path.join(path, "lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "_run", path],
            pass_fds=(lock,),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            # A detached run outlives the place its parent holds in the heavy queue.
            env={k: v for k, v in os.environ.items() if k != "HEAVY_HELD"},
        )
    finally:
        os.close(lock)
    return run_id


def _runner(path: str) -> None:
    run = _load(path, "run.json")
    with open(os.path.join(path, "log"), "wb") as log:
        try:
            p = subprocess.Popen(
                run["cmd"],
                cwd=run["cwd"],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
            _save(path, "pid.json", p.pid)
            code = p.wait()
        except OSError as e:
            log.write(f"longrun: {e}\n".encode())
            code = EXIT_NOT_FOUND
    _save(path, "status.json", {"code": code if code >= 0 else 128 - code, "ended": time.time()})


def _running(path: str) -> bool:
    with open(os.path.join(path, "lock"), encoding="utf-8") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True


def status(run_id: str) -> Result:
    """Look at a run without waiting for it."""
    path = _dir(run_id)
    run, end = _load(path, "run.json"), _load(path, "status.json")
    log = os.path.join(path, "log")
    note = os.path.join(path, "handoff.md")
    handoff = note if os.path.exists(note) else None
    if not end:
        if _running(path):
            return Result(run_id, RUNNING, EXIT_RUNNING, time.time() - run["started"], log, handoff)
        end = _load(path, "status.json")  # it may have ended between the two looks
    code = end["code"] if end else EXIT_LOST
    state = LOST if not end else GREEN if code == 0 else RED
    lines: list[str] = []
    if os.path.exists(log):
        with open(log, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - _TAIL_BYTES))
            text = f.read().decode("utf-8", "replace")
        lines = [x[:240] for x in text.splitlines() if x.strip()]
    return Result(
        run_id,
        state,
        code,
        end["ended"] - run["started"] if end else None,
        log,
        handoff,
        [x for x in lines if PROBLEM.search(x)][-20:] if code else [],
        lines[-(12 if code else 3):],
    )


def wait(run_id: str) -> Result:
    """Block until the run ends, then describe it."""
    with open(os.path.join(_dir(run_id), "lock"), encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_SH)
    return status(run_id)


def stop(run_id: str) -> None:
    """Send TERM to the process group of this run and to nothing else."""
    path = _dir(run_id)
    pid = _load(path, "pid.json")
    if not pid or _load(path, "status.json") or not _running(path):
        raise LongrunError("not running", 1)
    os.killpg(pid, signal.SIGTERM)


def runs(limit: int = 20) -> list[Result]:
    """The latest runs, newest first."""
    root = _root()
    names = os.listdir(root) if os.path.isdir(root) else []
    known = [(r["started"], n) for n in names if (r := _load(os.path.join(root, n), "run.json"))]
    return [status(n) for _, n in sorted(known, reverse=True)[:limit]]


def _print(r: Result) -> int:
    took = "" if r.seconds is None else f", {r.seconds:.0f} s"
    if r.state == RUNNING:
        print(f"RUNNING {r.id}{took}")
        return r.code
    print(f"{r.state} {r.id} exit={r.code}{took}")
    for x in r.problems:
        print("  ! " + x)
    for x in r.tail:
        print("  | " + x)
    print("log: " + r.log)
    if r.handoff:
        print("handoff: " + r.handoff)
    return r.code


def _start_args(args: list[str]) -> str:
    usage = "usage: longrun start NAME [--handoff FILE] -- CMD..."
    if "--" not in args:
        raise LongrunError(usage)
    i = args.index("--")
    opts, cmd, handoff = args[:i], args[i + 1:], None
    if "--handoff" in opts:
        j = opts.index("--handoff")
        if j + 1 >= len(opts):
            raise LongrunError("--handoff needs a file")
        handoff = opts[j + 1]
        del opts[j:j + 2]
    if len(opts) != 1:
        raise LongrunError(usage)
    return start(opts[0], cmd, handoff=handoff)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args else EXIT_USAGE
    os.umask(0o077)
    verb, rest = args[0], args[1:]
    try:
        if verb == "start":
            print(_start_args(rest))
            return 0
        if verb == "_run" and len(rest) == 1:
            _runner(rest[0])
            return 0
        if verb == "list" and not rest:
            for r in runs():
                print(r.id, r.state.lower() if r.state in (RUNNING, LOST) else f"exit={r.code}")
            return 0
        if verb in ("wait", "status", "stop") and len(rest) == 1:
            if verb == "stop":
                stop(rest[0])
                print("stop sent")
                return 0
            return _print(wait(rest[0]) if verb == "wait" else status(rest[0]))
        raise LongrunError("see longrun --help")
    except LongrunError as e:
        print(f"longrun: {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
