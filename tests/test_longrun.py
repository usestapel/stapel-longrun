import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import stapel_longrun as lr
from stapel_longrun import cli

HEAVY = str(Path(__file__).parents[1] / "bin" / "heavy")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("LONGRUN_DIR", str(tmp_path / "runs"))
    for k, v in {"DIR": tmp_path, "POLL": 1, "SLOTS": 1, "BASE": 1}.items():
        monkeypatch.setenv("HEAVY_" + k, str(v))
    return tmp_path


def test_a_run_is_started_at_once_and_ends_green(home):
    note = home / "note.md"
    note.write_text("next")
    began = time.time()
    run = lr.start("ok", ["sh", "-c", "sleep 2; echo fine"], handoff=str(note))
    assert time.time() - began < 1.5
    assert (lr.status(run).state, lr.status(run).code) == (lr.RUNNING, 75)
    r = lr.wait(run)
    assert (r.state, r.code, r.tail) == (lr.GREEN, 0, ["fine"])
    assert Path(r.handoff).read_text() == "next"


def test_a_red_run_keeps_its_code_and_names_the_failures():
    r = lr.wait(lr.start("red", ["sh", "-c", "echo FAILED test_x; exit 7"]))
    assert (r.state, r.code, r.problems) == (lr.RED, 7, ["FAILED test_x"])


def test_stop_reaches_the_children_of_the_run_only():
    other = lr.start("other", ["sleep", "3"])
    run = lr.start("stop", ["sh", "-c", "sleep 60 & wait"])
    time.sleep(1)
    lr.stop(run)
    assert lr.wait(run).code == 128 + signal.SIGTERM
    assert lr.wait(other).code == 0


def test_a_killed_runner_is_lost_not_green():
    run = lr.start("lost", ["sleep", "2"])
    time.sleep(1)
    subprocess.run(["pkill", "-9", "-f", "_run .*" + run], check=True)
    assert (lr.wait(run).state, lr.wait(run).code) == (lr.LOST, 70)


def test_two_runs_started_together_do_not_share_a_directory():
    assert len({lr.start("same", ["true"]) for _ in range(5)}) == 5


def test_the_run_outlives_the_process_group_that_started_it():
    code = "import stapel_longrun as l, time; print(l.start('x', ['sh','-c','sleep 2; echo alive']), flush=True); time.sleep(30)"
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).parents[1] / "src")}
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, start_new_session=True, env=env)
    run = p.stdout.readline().strip()
    os.killpg(p.pid, signal.SIGKILL)
    p.wait()
    p.stdout.close()
    assert lr.wait(run).tail == ["alive"]


def test_state_is_private(home):
    run = lr.start("private", ["true"])
    lr.wait(run)
    assert (home / "runs" / run).stat().st_mode & 0o077 == 0


@pytest.mark.parametrize(
    "args,code",
    [([], 64), (["--help"], 0), (["start"], 64), (["start", "a"], 64), (["start", "a b", "--", "true"], 64),
     (["start", "a", "--", "no-such-command"], 127), (["start", "a", "--handoff", "/none", "--", "true"], 64),
     (["wait", "../x"], 64), (["wait", "none"], 64), (["nope"], 64)],
)
def test_usage(args, code, capsys):
    assert cli.main(args) == code


def heavy(*args, **env):
    return subprocess.run([HEAVY, *args], check=False, env={**os.environ, **env}, capture_output=True, text=True)


def test_heavy_keeps_the_code_and_caps_the_time():
    assert heavy("sh", "-c", "exit 7").returncode == 7
    assert heavy().returncode == 64
    capped = heavy("sleep", "30", HEAVY_MAX="1")
    assert capped.returncode == 124 and "HEAVY_MAX" in capped.stderr
    assert heavy("no-such-command").returncode == 127


def test_a_nested_place_does_not_wait_for_itself(home):
    slot = str(Path(HEAVY).with_name("gradle-slot"))
    for outer, inner in ((HEAVY, HEAVY), (slot, HEAVY), (HEAVY, slot)):
        done = subprocess.run([outer, inner, "sh", "-c", "exit 7"], check=False, timeout=20,
                              env={**os.environ, "HEAVY_SLOTS": "1"})
        assert done.returncode == 7


def test_a_detached_run_does_not_inherit_the_place(monkeypatch):
    monkeypatch.setenv("HEAVY_HELD", "1")
    assert cli.wait(cli.start("held", ["sh", "-c", 'test -z "$HEAVY_HELD"'])).code == 0


def test_heavy_runs_one_at_a_time_in_order(home):
    order = home / "order"
    ps = []
    for i in range(3):
        ps.append(subprocess.Popen([HEAVY, "sh", "-c", f"echo s{i} >> {order}; sleep 1; echo e{i} >> {order}"], stderr=subprocess.DEVNULL))
        time.sleep(0.4)
    assert [p.wait() for p in ps] == [0, 0, 0]
    assert order.read_text().split() == ["s0", "e0", "s1", "e1", "s2", "e2"]


def test_install_puts_working_commands_in_place(home):
    root = Path(__file__).parents[1]
    out = home / "bin"
    subprocess.run(["sh", str(root / "install.sh"), str(out)], check=True, capture_output=True)
    run = subprocess.run([out / "longrun", "start", "i", "--", str(out / "heavy"), "echo", "hi"], capture_output=True, text=True, check=True)
    assert lr.wait(run.stdout.strip()).tail[-1] == "hi"
