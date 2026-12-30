# stapel-longrun

Run a long command while **no AI agent waits for it**.

A coding agent that waits for a build keeps its whole conversation open. Prompt
caches are short: for example, Claude Code keeps a subagent's cache for five
minutes by default. Wait longer than that and the agent's next step writes the
entire conversation to the cache again, just to read "42 passed". An agent with
200k tokens of context that waits for six builds pays for over a million tokens
of nothing.

`longrun` splits the work at the wait:

1. The agent saves its edits, writes a short **handoff**, starts the command and **ends**.
2. The coordinator is told once, when the command is over.
3. If work remains, a **new** agent reads the result, then the handoff, and goes on with a small context.

```sh
longrun start api-tests --handoff handoff.md -- pytest -q
# api-tests-0131-101500-4242

longrun wait api-tests-0131-101500-4242
# RED api-tests-0131-101500-4242 exit=1, 412 s
#   ! FAILED tests/test_pay.py::test_refund - AssertionError
#   | 1 failed, 812 passed in 409.11s
# log: ~/.stapel/runs/api-tests-0131-101500-4242/log
# handoff: ~/.stapel/runs/api-tests-0131-101500-4242/handoff.md
```

The run survives the end of the agent, of the terminal and of the editor. `wait`
exits with the command's own code, so it works in scripts and as a background task.

## Install

The `longrun` command and the Python module:

```sh
pip install stapel-longrun
```

or, without pip, also `heavy` and `gradle-slot`:

```sh
git clone https://github.com/usestapel/stapel-longrun && sh stapel-longrun/install.sh   # into ~/.stapel/bin
```

macOS and Linux, Python 3.9+, no dependencies. `install.sh` may be run again
while the commands are in use: files are replaced whole.

## Commands

| Command | What it does |
|---|---|
| `longrun start NAME [--handoff FILE] -- CMD...` | Detaches the command and prints the run id at once |
| `longrun wait ID` | Blocks until the end, prints a summary, exits with the command's code |
| `longrun status ID` | The same without blocking; exit 75 while it runs |
| `longrun stop ID` | Stops this run and its children, nothing else |
| `longrun list` | The latest 20 runs |

Exit 70 means the run was **lost** (reboot, kill): it is never reported as green.
Runs live in `~/.stapel/runs`, readable by you only; `LONGRUN_DIR` moves them.
Nothing is deleted automatically. The command line is stored, so keep secrets
out of it: pass them in the environment, which is inherited and not stored.

## Rules for your agents

Paste this into `AGENTS.md` or `CLAUDE.md`:

```markdown
## Long commands: nobody waits with a full context

- Anything that may take over ~3 minutes, queue time included: save the edits,
  write a handoff of one page at most, run
  `longrun start NAME --handoff FILE -- CMD`, return the run id and finish.
- The coordinator runs `longrun wait ID` in the background and gets one
  notification. No agent is spawned to wait.
- Green: do the handoff's "if green" step; if it is mechanical, without an agent.
- Red, or work remains: spawn a NEW agent, and only AFTER the run has ended. It
  reads the summary, then the handoff, then the files the handoff names. If it
  needs another long run, it extends the same handoff and hands off again.
- Do not resume the old agent after a pause longer than the cache lifetime.
- At ~150k tokens an agent hands off even without a long run.
- Handoff: goal and done-criteria; repo, branch, commit; what is done; what this
  run proves; if green, the next step; if red, likely causes and where to look;
  decisions taken and approaches ruled out; prohibitions. Paths, not retold code.
```

The order matters: an agent that reads the handoff first and then waits is back
to paying for the wait.

## Python

```python
import stapel_longrun as longrun

run = longrun.start("api-tests", ["pytest", "-q"], handoff="handoff.md")
result = longrun.wait(run)          # or longrun.status(run)
if result.state != longrun.GREEN:
    print(result.code, result.problems, result.handoff)
```

`start` raises `LongrunError` when there is nothing to run. `wait` blocks its
thread; in async code call it through `asyncio.to_thread`.

## heavy: a queue for one machine

Several agents on one computer can run it out of memory. `heavy` lets N commands
run at a time, first come, first served:

```sh
longrun start suite --handoff handoff.md -- heavy pytest -q
```

Settings are environment variables, listed by `heavy --help`. One command may
hold a place for an hour; then it is stopped with exit code 124. For a longer
build set `HEAVY_MAX=7200` (seconds) or `HEAVY_MAX=0` (no cap) before `longrun`
or `heavy`; waiting in the queue does not count. `gradle-slot ./gradlew ...`
is the same queue with two places of its own and no cap. Inside a command that
holds a place already, both run at once instead of queueing again.

## License

MIT
