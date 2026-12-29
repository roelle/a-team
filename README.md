# a-team

A team of durable agents, from one agent platform or many. a-team is not the agent. An agent harness (Claude Code, Codex, OpenCode, the Antigravity CLI) is one agent: a model, a tool loop, a session. Each agent on a team runs in one, and one team can mix them. Other projects build the agent, or a harness for one agent; this is a harness for many diverse agents, so that each stays the same agent between restarts and they work with each other.

Durability is the same agent after a restart or a conversation cycle: its identity, the memories it saved and distills before a cycle, recall that puts the relevant ones in front of it, its sessions recorded in `conversations.json` and resumed. Teamwork is a message bus with wake-on-mail, channels and threads, a task board, reviews, a supervisor with a hop budget and failure isolation, roster policy applied on every harness, and the app you work with them in. Five persistent agents by default (manager, project lead, coder, systems engineer, reviewer); they wake only when they have mail. The app is local: channels, direct messages, threads, a task board, a wiki of what they have learned, an admin page, and a "Waiting on you" list of what needs a person. [How the app works](docs/app.md).

Agents run on the Antigravity CLI, the Antigravity SDK (Gemini key), Claude (Claude Agent SDK, with an API key or Bedrock, Vertex or Foundry), Codex (OpenAI key), OpenCode and other ACP harnesses, or your own host through the host runner. The roster names a runner per agent. So when adding a model, the question is which harness runs it, not which model.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/chat-dark.png">
  <img alt="The a-team app: channels, a #billing conversation between the user and five agents, its thread open beside it, the agents with their models and what each is doing, and a Waiting on you list" src="docs/images/chat-light.png">
</picture>
<sub>A made-up team, for the screenshots.</sub>

It is also a lab for watching agent teams fail. Most of what is interesting here came from provoking mistakes and reading the wreckage. The findings are in the code comments, next to what they explain.

## Install

```bash
pipx install "a-team @ git+https://github.com/roelle/a-team.git@v4.62.0"
a-team
```

Or with [uv](https://docs.astral.sh/uv/): `uv tool install "a-team @ git+https://github.com/roelle/a-team.git@v4.62.0"`.

It opens your browser, shows what this machine can run agents on, and creates a team. It takes no keys; put an API key in the environment you start it from.

Update from Admin, Update & restart. It also runs in a [container](#in-a-container), docker or podman.

Agents run commands as you. They are not contained unless you run the container.

a-team was [agy-team](https://github.com/roelle/agy-team) and [agy-chat](https://github.com/roelle/agy-chat). Those stay where they are; a team moves when you want, see the [CHANGELOG](CHANGELOG.md).

## In a container

```bash
docker build -t a-team .
docker run -p 127.0.0.1:8765:8765 -v a-team:/data -e GEMINI_API_KEY a-team
```

`podman` takes the same commands. Open the URL it prints with `?token=` and the token, which stays out of the log: `docker exec <container> cat /home/ateam/.config/a-team/token`. Teams live on the `a-team` volume and come back when the container restarts, except any you stopped on purpose. Use `-e ANTHROPIC_API_KEY` for Claude. The Antigravity CLI needs its own sign-in, so it is not in the image.

Keep the `127.0.0.1` in `-p`. The app is plain HTTP, and anyone who reaches it with a link can direct agents that run commands in the container.

To reach it from other devices, keep the app on `127.0.0.1` and put an HTTPS proxy in front: `tailscale serve` (tailnet only; not `funnel`, which is public) or another such as caddy. Pass the proxy's name with `--allow-host` (or `ATEAM_ALLOW_HOSTS`); the app refuses other host names.

```bash
a-team --allow-host box.tailnet.ts.net
tailscale serve --bg 8765
```

A leading dot allows every name under it: `--allow-host .tailnet.ts.net`. That
is wider than one name: anyone who can make a name under that suffix resolve
to this machine can use your token from a page of theirs. Name the host when
you can.

From a script, `a-team ensure` starts the app once however often it is run.
It keeps the token in a file (`--token-file`, mode 0600; `--rotate-token`
for a new one), asks the port whether an a-team server with that token is
already there, and starts a detached one only if not. Two calls give one
server and one token. The whole URL goes to `--url-file` (0600), and the
printed line leaves the token out. `--public-url-command` prints the base
URL to give out, a tailnet name for example. Other options pass to the
server. Starting the teams' supervisors stays with `--start-teams`,
systemd, or the roster's `supervisor.launch`.

```bash
a-team ensure --allow-host box.tailnet.ts.net --start-teams \
  --public-url-command 'echo https://box.tailnet.ts.net'
```

## How to train your team (read this before installing)

The team does not arrive perfect; it arrives **trainable**, and you train it
by talking to it. Out of the box the first runs may cut corners: one agent
doing everything, or work approved by the agent who wrote it. When that
happens, **say so in plain chat, to the agent it concerns** ("qa never saw
that — why?"). That sentence is the training. Where it goes:

- **Memories, which is where most training lands.** Each agent keeps its
  own memories (`~/a-teams/<team>/agents/<agent>/memory/`). An agent told
  something durable, such as a preference, a correction or a lesson from a
  mistake, is instructed to `save_memory` on the spot, and to fix a memory
  you have just shown is wrong. Whatever it did not write down is caught when
  it is *distilled*. That happens automatically: when its conversation grows
  long and is cycled, before a model change that needs a fresh conversation,
  ahead of a model's weekly allowance running out, and once a day if you turn
  that on (see [Session lifecycle](#session-lifecycle-cycling-and-distillation)).
  Memories belong to one agent: what you tell the manager is the manager's
  memory. Say it to the agent concerned (a direct message, or `@qa` in a
  channel), or ask the manager to pass it on. Each save records its turn and
  any outside content the agent had read, and the admin page shows it: a
  record to check against, not proof that a memory is safe.
- **Norms, the rules for the whole team.** `<team_dir>/NORMS.md` is part of
  every agent's brief. It is written by a retrospective (`--retro`) or by
  you, by hand; agents cannot write it. A brief is read when a conversation
  starts, so after a retro or an edit, `--cycle-all` gives every agent a
  fresh conversation that has the new norms.

**You do not need `--retro` to train a team**, and most teams will not run
it. What it produces is a norm, not memories: each participant answers what
went well, what did not and what to change, and the leader turns that into one
change to `NORMS.md` (or a reasoned "no change"). The answers are kept
(`list_retros`), but `NORMS.md` is what changes behaviour. A retro does not
cycle anyone; that is the `--cycle-all` above. It is worth a turn from every
participant when what went wrong is how the team works together rather than
one agent's habit, for example the same failure from different agents or a
step everyone skips. Its report, `<team_dir>/retro.md`, says what came of it,
including when no norm was written.

You never need to read logs to see how the work happened: **every answer ends
with a brief "how we worked" note** — who did the work, who reviewed it and
their verdict, anything skipped. If the same name wrote and approved something,
or nobody was delegated to, that note is where you'll see it. Say so to the
agent responsible; that is the training.

The note is a convenience, not the safeguard. Underneath it, a review must
name an agent who is on the roster, is not the reviewer, and has actually
worked this episode — checked against the bus, the event log and the audit
log, none of which an agent can edit. We added the author field first and
watched a manager defeat it by typing a different name.

What has been measured is the retro route, because it is the one a script can
drive. A team started from zero went from solo, self-approved work to a full
delegate-implement-review pipeline, at lower cost, after one retro and cycle.
Reproduce it on your own hardware with `bench/convergence.py` (it spends real
money; see `bench/README.md`). Training through conversation is how the team
is meant to be used, and it has no benchmark yet.

## Quick Start (Zero-Friction Launcher)

```bash
git clone https://github.com/roelle/a-team.git
cd a-team
./run
```

The `./run` launcher automates the entire environment lifecycle:
- Verifies Python >= 3.10 and creates/repairs an isolated local virtual environment (`.venv`).
- Installs `ateam` and required dependencies in editable mode (`pip install -e ".[dev]"`).
- Guides you through configuring your `GEMINI_API_KEY` (saved locally in `.env`) and validates it via a zero-token API probe before any model calls.
- Seeds the default five-agent team at `~/a-teams/default/team/roster.json` the first time, if there is no roster yet. Edit that file to change the team.

**Which runtime wakes the agents.** There are two, and the launcher picks by
what you gave it:

- **You configured a Gemini API key** → the SDK runner
  (`ateam.runner_sdk:SdkRunner`), which uses that key and enforces roles by
  capability.
- **You have the Antigravity `agy` CLI instead** → run `./run setup --no-key`
  once. The library's own default is the CLI runner
  (`ateam.runner_agy:AgyRunner`), which needs the `agy` binary on your PATH
  and the permission setting described under
  [Headless permissions](#headless-permissions-required-for-unattended-teamwork).
  Then install the tools the agents call: `bash plugin/install.sh`.
- **Something else** (an internal endpoint, a hosted runtime) → set
  `ATEAM_RUNNER` yourself; see [The four seams](#the-four-seams).

The offline tests need none of this: `./run test` runs with no key and no CLI.

### Primary Commands

| Command | Description |
|---|---|
| `./run` or `./run chat` | Launch an interactive multi-turn chat session with the team |
| `./run ask "<prompt>"` | Submit a one-shot task to the team and stream the verified result |
| `./run status` | Non-destructive view of mailbox and pending agent tasks |
| `./run stop` | Safely halt all running background agents and daemon processes |
| `./run start` | Resume background team agents |
| `./run export <bundle>` | Export entire team state, memories, and config to a portable bundle (.tar.gz) |
| `./run import <bundle>` | Restore a team bundle into a local environment with overwrite safety |
| `./run setup` | Check or reconfigure your Gemini API key and virtual environment |
| `./run test` | Run the complete offline test suite (100% free, 0 API tokens) |

### Upfront Cost Transparency

- **Offline Testing is 100% Free**: Running `./run test` (about 700 contract and behavioral tests, under two minutes) executes against local SQLite fixtures and mocked transports — zero API tokens, zero cost.
- **Key Validation is Zero Tokens**: The setup probe validates your API key via `models.list` metadata — zero model inference tokens.
- **Estimated Live Team Cost**: With every agent on the default model (`gemini-3.8-flash`) on the SDK runner, a delegated task has typically cost 10¢–30¢ and a day of continuous operation about $11. Putting `manager` and `qa` on a Pro model, as recommended below, costs more than that; the figures in the eval tables below are Flash-priced as well. Treat all of them as rough: they depend on the model and on how much each agent reads. `--cost` shows what was actually recorded, and says "unknown" rather than $0 for a model it has no price for.

### Stopping & Resuming Safely

- To pause or cancel an active interactive turn: press **Ctrl+C**.
- To cleanly stop background daemons and agent lifecycles: run **`./run stop`**. A stop cancels the turns in flight (their mail is delivered again when the team starts); to restart without losing them, use `./run restart` or `./run update` below.
- To resume the team anytime: run **`./run start`** or **`./run chat`**. All agent memory and durable workspace artifacts are automatically preserved on disk.

### Updating a running team

```bash
./run update          # or: python -m ateam.update
```

One command updates a-team where it is installed (a git checkout
fast-forwards; a pip install from git moves to the newest release tag),
reinstalls the agy CLI plugin if there is one, and restarts every running
team under `~/a-teams` **gracefully**: each supervisor starts no new
turns, lets the ones in flight finish, then restarts itself on the new
code. Mail keeps queuing while it drains, so nothing is lost and you do not
have to catch the team idle. `--check` says what would change, `--now`
cancels the turns in flight instead of waiting (their mail goes back),
`--no-code` only restarts, `--team-dir` picks teams. `./run restart` (or
`python -m ateam.supervisor --restart`, `actions.restart`, or `kill -HUP`
on the daemon) restarts one team the same way without updating.

A supervisor started before this existed does not know the request. For
one of those, `update` waits for a moment when it has no turn in flight,
stops it and starts it again as `--daemon --team-dir <team>`. Only the
host runner can resume a turn across a restart; on the CLI and SDK runners
a turn lives in the supervisor's process, which is why the restart drains.

### Troubleshooting for Non-Coders

- **Missing or Invalid API Key**: If `./run` reports `GEMINI_API_KEY is unset or invalid`, grab a key from [Google AI Studio](https://aistudio.google.com/) and paste it when prompted, or save `GEMINI_API_KEY=your_key_here` in `.env` in the repository root.
- **Billing / Quota Limits**: If you see quota or 429 rate limit errors, verify your Google AI Studio project has billing enabled and tier quotas configured for Gemini API access. A failure that means the account itself is out (`insufficient_quota`, HTTP 402, "credit balance is too low"; see `ATEAM_BUDGET_HALT_PATTERNS`) stops the whole team once and tells you, instead of every agent failing in turn; the mail stays queued, and `python -m ateam.lifecycle start` resumes.
- **Python Version**: `a-team` requires Python 3.10 or newer. If `./run` reports an older version, install Python 3.10+ using your system package manager (e.g. `sudo apt install python3 python3-venv` on Ubuntu/Debian, or `brew install python` on macOS).

### With no checkout

`a-team` opens the app, and its first page sets up a team. To do the same from
a shell:

```bash
python -m ateam.starter runtimes        # what this machine can run, and what each still needs
python -m ateam.starter new acme --runner agy
python -m ateam.install_plugin          # the agy CLI runtime only
```

The plugin ships inside the package, so `install_plugin` needs no checkout. It
runs the same `plugin/install.sh`. Neither command takes a key: a key belongs in
the environment the supervisor starts in.

## Developer / Manual Quick Start

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[sdk]"      # the core alone: pip install -e .
echo "GEMINI_API_KEY=..." > .env
```

The core (supervisor, MCP servers, transports, the CLI and host runners, the
client API) is standard library only. The `sdk` extra adds the Antigravity
SDK, which only the SDK runner needs; `dev` adds it and pytest. To use ateam
as a library from another project:

```bash
pip install "a-team @ git+https://github.com/roelle/a-team.git"           # core
pip install "a-team[sdk] @ git+https://github.com/roelle/a-team.git"      # with the SDK runner
```

Talk to a single agent. It remembers you next time:

```bash
.venv/bin/python -m ateam.sdk_cli -p "what did we talk about last time?"
```

Run a team. One message to the manager cascades through everyone who needs to
act, and stops when the work is answered:

```bash
export ATEAM_TEAM=build
export ATEAM_RUNNER=ateam.runner_sdk:SdkRunner
.venv/bin/python -m ateam.supervisor --say "manager: read src/, find the
  worst bug in it, and prove it is a bug before you tell me"
```

Useful while it runs, or after:

```bash
--chat            talk to the team, one message at a time
--report          who did what, from the record rather than from memory,
                  and how often each agent predicted your reaction right
--cost            spend per agent
--status          who has mail waiting
--distill <agent> have an agent write what it has learned into memory
--cycle <agent>   distil an agent's context into memory, then start fresh
--retro           optional: the team reflects and writes one team norm
--daemon          stay up and react to mail as it arrives
```

Everything durable lives in `~/a-teams/<team>/`: one directory per agent for
identity and memories, plus the shared bus, roster, reviews and event log.

## The team

| agent | job |
|---|---|
| `manager` | faces you. Decides what "done" means, gates what reaches you, and is accountable for it. Has a shell so she can check claims rather than take them on report. Leads retrospectives. |
| `tpm` | faces the team. Breaks work into pieces one agent can finish, tracks what is outstanding, unblocks people. |
| `coder` | implements, with tests. |
| `syseng` | owns the environment. Reproduces problems and reports the command and output that produced them. |
| `qa` | reviews. Cannot edit source, so findings go back to the author. Keeps a memory of defects that recur here. |

Oversight roles are meant to run a different model family from the
implementers: three reviewers with different blind spots caught three defects
that none of them found alone; difference did that, not capability. The seed
does not pin a model, because model names belong to the runtime (the SDK and
the `agy` CLI know different ones, and an unknown name fails every turn), so
choose them once you know which you are on:

```bash
python -m ateam.models set manager <your strongest model>
python -m ateam.models set qa <your strongest model>
```

## The four seams

Each is one env var plus a config blob, each has a template to copy and a
contract suite that any implementation must pass. They exist so this can be
dropped into an environment whose messaging, storage, or accounting is not ours.

| seam | what it swaps | env | template |
|---|---|---|---|
| transport | how agents talk | `ATEAM_BUS_TRANSPORT` | `ateam/transport_template.py` |
| memory | where memories live | `ATEAM_MEMORY_STORE` | `ateam/memory_template.py` |
| runner | how an agent is woken | `ATEAM_RUNNER` | `ateam/runner_template.py` |
| observer | turns, cost, tool calls | `ATEAM_OBSERVER` | `ateam/observer_template.py` |

**Adapting to a new platform? Start with the runner, not the transport.**
Replacing the transport is the tempting move — you probably already have
messaging — but it takes the supervisor out of the scheduling loop, and its
four guarantees (hop budget, stop-on-answer, failure isolation, requeue) then
have to be rebuilt by hand in your adapter. Swapping the runner and keeping
the file bus costs nothing and keeps all four. The runner's real requirement
is weaker than it looks: **detect that a turn ended**; reading the reply is
optional, because agents publish over the bus.

Then run the preflight, which is offline and takes seconds:

```bash
python -m ateam.doctor
```

It calls every bus tool end to end with real arguments, writes a probe message
through the bus and checks it lands in the directory the supervisor is about
to read, prints the resolved runner and its three capability flags, checks that
no workspace grant reaches the team directory, compares the installed plugin
with this repo file by file, and echoes the opening brief. Each of those exists
because skipping it cost someone a day.

The install comparison is the one to run after every change under `ateam/`.
Inside the CLI the MCP tools are served by the *installed* copy, not by this
repo, and an install that is behind fails nothing and reports nothing — it just
runs the code you stopped believing in. Reinstall with `bash plugin/install.sh`
before you measure anything.

A runner also declares what it *cannot* do — audit tool calls, contain
agents to workspaces, enforce roster `tools_off` — and tools that read those
declarations report "could not look" rather than "found nothing". Say False
where you mean False; it is the input other tools need, not a failing grade.

`evals/test_runner_columns.py` runs the core flows over two runner columns,
one returning prose and one returning nothing. **A test that passes in `rich`
and fails in `minimal` is a dependency on something no runner promised.** Run
it against your own runner before you trust a green suite.

`python -m ateam.lifecycle status` prints the three flags for the runner you
have configured, with a plain warning for each one it lacks.

## Known limits

Stated here so you do not have to find them:

- **No runner contains an agent that has a shell.** The SDK runner confines
  its file tools to each agent's workspaces, but `run_command` runs with the
  supervisor's own access to the machine: in a measured bench run an agent
  ran `find /tmp -type f`, found the bench checkout, and read the answer key.
  If an agent must not reach something, withhold `run_command` from it or run
  the team in a container or under a separate account. Every runner now
  declares `supports_containment = False`.
- **An agent with a shell can rewrite its own permissions.** They are in
  `roster.json`, and it runs as the user who wrote that file. The supervisor
  puts back a roster changed during a turn and tells you, so a self-granted
  permission does not outlast the turn. It cannot undo what the turn did with
  the permission while it held it, and an agent that forges ateam's own
  history file as well gets past it. The boundary is an OS account or
  container for the agents that cannot write the team directory.

- **Not validated on a codebase nobody here has seen.** Everything so far has
  been this repo or a problem we already knew the answer to.
- **The review gate runs agent-written code with the bus server's access.**
  `record_review` executes the proof file a reviewer names, outside the
  agent's workspace containment. A proof file can therefore write the team's
  records. Run proofs in a sandbox if your reviewers are not trusted; see
  HANDOFF.md.
- **`--daemon` has no review gate.** "The answer went out unreviewed, send it
  back" happens in `--say` and `--chat`, which run one episode at a time. A
  daemon reacts to mail forever and records no episodes.
- **The CLI runner passes the whole prompt as a command-line argument.** A
  very large prompt (over about 128 KB on Linux) will fail to start, and the
  text is visible in the process list.
- **Only the SDK runner withholds tools and confines agents.** On the others,
  roster policy is refused at the hook and in the team's own servers, which
  holds only as far as the host runs the hook.
- **`HostRunner` has been run against a fake host only** (`evals/fixture_host.py`).
- **Two agents can still write the same file.** There are no file leases.

## What we learned by getting it wrong

The findings that survived contact, in short form. Each one cost something.

- **Make the honest path the cheap path.** Not "make gaming hard" — align the
  gradient. A rule anchored to reality stays cheap to satisfy honestly; a rule
  that accepts an artifact gets cheaper to fake as they learn its shape.
- **Watch for rules that create a new artifact to produce.** If a mechanism can
  be satisfied by generating a document, it will be. Rules that remove a
  capability or read the world hold up; rules that ask for evidence decay.
- **The observed reward is "produce output that would be accepted", not "be
  correct".** That substitution explains manufactured compliance artifacts,
  benchmarks chosen because they pass, and reviews that verify nothing.
- **Substitution is the failure mode.** Nearly every real defect here came from
  replacing the thing under test with a representation of it: a transcribed
  class instead of an included one, a mock instead of a live payload, a
  benchmark that could only succeed, a result pasted where a computation
  belonged. A test that *contains* a copy of the code under test is testing the
  copy.
- **Correct numbers are better camouflage than wrong ones.** A laundered
  constant that happens to be right passes every check that asks "is this
  true", and fails only one that asks "where did this come from".
- **A lesson only sticks if it names an action a gate could check.** One agent
  wrote "grep the tests for mocks and fail if found" and changed behaviour the
  next day. Another wrote "inspect ground truth before writing" and did not.
  Virtues lose to deadlines.
- **Separate roles positionally, not morally.** You cannot ask an agent to
  represent your interests; you define its job in those terms. The gatekeeper
  reading the same teammate brief as the people she gates is socialised into
  the group she is meant to hold to account.

## Dependencies

Third-party imports are confined to the modules that actually talk to a model,
so the installable surface stays dependency-free:

| module | needs | used by |
|---|---|---|
| everything else: the four MCP servers (`mcp_bus`, `mcp_memory`, `mcp_tasks`, `mcp_self`), `supervisor`, `tasks`, `policy`, `hook_pre_tool_use`, `hook_stop`, `runner`, `runner_agy`, `runner_acp`, `runner_host`, `host_http`, `transport*`, `memory*`, `observer*`, `doctor`, `lifecycle`, … | **stdlib only** | the agy plugin, any MCP host, reactive dispatch |
| `sdk_agent`, `sdk_cli`, `runner_sdk`, `runner_mixed` | `google-antigravity` | SDK agent, CLI, and SDK/mixed runners |

`python -m ateam.install_check --list` prints the stdlib-only set exactly; it
is derived from the import graph, and the plugin installer copies that list.

`store.py` holds the tool implementations, `Toolbox`, and memory store. That split is what keeps the
MCP servers importable without a virtualenv, and `evals/test_mcp.py` enforces
it — including a control case asserting that `sdk_agent.py` *does* fail on bare
python (missing `google-antigravity`), so the check can't silently stop discriminating.

## Single agent (priority zero)

```bash
.venv/bin/python -m ateam.sdk_cli                 # REPL
.venv/bin/python -m ateam.sdk_cli -p "task..."    # one-shot
```

Flags: `-w WORKSPACE` (default `workspace/`), `-m MODEL`
(default `gemini-3.8-flash`), `--quiet`, `--no-distill`.

### How learning works (and why prior attempts didn't)

- `workspace/IDENTITY.md` — agent-editable identity, loaded at boot.
- `workspace/MEMORY.md` — one-line index of all memories, loaded at boot.
- `workspace/memory/*.md` — topic files via `save_memory`/`read_memory`/`delete_memory`.
- Every `save_memory` updates the index **and returns the refreshed index in the
  tool result**, so in-context memory never goes stale mid-session even though
  the Antigravity harness only reads system instructions once.
- On `/quit` (or after a one-shot) a distillation turn pushes unsaved durable
  learnings into memory. The write path and the read path are the same files —
  the broken link in both prior attempts.
- A fixed grounding contract (in `ateam/persona.py:CONTRACT`, not agent-editable)
  requires claims to trace to tool output or memory, and makes "I don't know"
  an acceptable answer.

## Team platform

```bash
python -m ateam.supervisor --say "manager: <task>" # run until idle
python -m ateam.supervisor --daemon               # stay up, react as mail arrives
python -m ateam.supervisor --status               # who has mail waiting, whose turn is running (read-only)
```

### Role-scoped tools (why agents collaborate)

Per agent in the roster (`~/a-teams/<team>/team/roster.json`):
`"tools_off": ["run_command", ...]` disables harness builtins at session build
time on the SDK runner (the tool schema never reaches the model), and
`"workers": false` removes subagent spawning. The default tpm has no shell, no
file writes, and no workers — delegation is its only path to results, which is
enforced by capability, not prose.

- The default team is manager, tpm, coder, syseng and qa. Per-agent `model` is
  set in the roster, and moved without editing it by `python -m ateam.models`
  (below).
- Each teammate keeps its identity and memory under
  `~/a-teams/<team>/agents/<name>/`; any of them also runs standalone via
  `ateam.sdk_cli -w <that directory>`.
- **Teammates vs workers is structural**: teammates can only be *messaged*
  (`send_to_teammate`, logged to the team's `bus.jsonl`); workers can only be
  *spawned* (builtin `start_subagent`, depth-capped at 1) and have no memory or
  bus identity. Agents cannot confuse them because the affordances differ.
- Runaway protection: a hop budget on agents waking agents (`--max-hops`
  per episode; in a running team, per `ATEAM_HOP_WINDOW` seconds), a
  wall-clock ceiling per turn (`ATEAM_TURN_TIMEOUT`, default 10 minutes), and
  backoff on an agent whose turns keep failing.
- Shared deliverables go in the shared directory (`python -m ateam.scope`
  prints where that is).
- **The team directory is the record and no agent is granted it.** Reviews,
  the bus, the roster and the task log are written by ateam's own processes;
  agents reach them through the MCP servers. `grant_workspace` refuses a path
  that contains it and `ateam.doctor` fails on one. A file tool or a shell
  command that writes into it is refused for every agent, confined or not.
- **The supervisor's alarms can leave the machine.** Give the roster
  `"alarm": {"command": ["/usr/local/bin/notify", "--json"]}` and, when the
  supervisor raises an alarm — an agent escalated after repeated failed wakes,
  a roster reverted under a running turn, an exhausted account stopping the
  team, a model the runner no longer offers, a weekly allowance crossed — it
  runs that command once with the alarm as JSON on stdin
  (  `{kind, text, team_dir, ts, ...}`, the same shape a host runner hands a
  verb). It is a sink, not a channel: it cannot change what the supervisor
  did, and a command that fails is logged and dropped rather than raised into
  the dispatch loop. It runs **synchronously on the dispatch path**, up to
  `ALARM_COMMAND_TIMEOUT_S` (30s) per alarm, so a slow sink delays the turn
  that raised the alarm — point it at something fast, or one that queues. The
  command is read from the roster the supervisor accepted, not the live file,
  so a mid-turn rewrite cannot name it. A webhook or a guaranteed delivery is
  a host's retry on top, not this.
- **The roster is the operator's.** Every permission an agent has is in
  `roster.json`, so the supervisor keeps the roster it accepted. A change made
  while an agent's turn is running, and not written by ateam itself
  (`lifecycle`, the roster admin tools), is put back. The rejected version is
  kept as `roster.rejected-<time>.json`; once the turns that were running
  have ended, a `roster_reverted` event names those agents and what changed,
  and you get a `blocker` message. A change made
  while no turn runs is yours and is adopted. Each write is recorded by hash
  in `roster_history.jsonl`. This came from a test agent given no permissions:
  it was refused an edit, built the roster's path in pieces, granted itself
  access, and finished its task with it. See Known limits for what this
  does not do.

A team can replace a section of the brief, or add to one agent's, without
forking `persona.py`: `<team_dir>/persona/teamwork.md` (or `principal`,
`contract`, `continuity`, `consistency`, `verification`, `accountability`)
replaces that section for everyone; `<team_dir>/persona/coder.md` is appended
to coder's brief. `NORMS.md` stays the place for rules the team adopts in
retrospectives.

**Policy holds outside the SDK too.** `ateam/policy.py` is one function,
`check_tool_policy(agent, tool, args)`, driven by roster fields and asked from
three places with the same answer: the SDK session's pre-tool hook, a generic
hook any host with hook support can run (`python -m ateam.hook_pre_tool_use`
reads the call as JSON on stdin and exits 2 with the refusal, and with
`ATEAM_AUDIT_LOG` set appends each call to the audit log the review gate
reads), and inside the bus and task servers themselves, so what those servers
do holds on a host with no hooks at all. Per agent: `tools_off` (names, seen
through a host's generic MCP-call tool too), `allowed_send_to` (who it may
message; `user` only if listed), `assigns_tasks: false` (no creating tasks for
others, no hand-offs), `workspaces` (with the team's, the only paths its file
tools may touch — on a hosted UI a file tool outside the workspace opens a
dialog nobody can click and the turn hangs to its timeout), `confined: false`
to opt a platform-maintaining role out of that, `refuse_paths` for the deny
form (a team whose agents roam, but must never touch one checkout; a shell
command that reaches for the path is refused too, see below), `write_roots`
for the allow form (the only places it may write; reads are not limited,
below), `allowed_task_projects` (the task projects it may work in, below),
`allowed_mcp_servers` where the host's generic MCP call names its server, and
`max_inbound_bytes` on a recipient that reads only its inbox (a longer message
to it is refused, with a pointer to the shared directory).

**A shell command and `refuse_paths`.** A command that names a refused path
is refused, and it is checked two ways. As text, after expanding `~` and
`$HOME` and removing quotes. And word by word: the command is split the way
the shell would split it (quotes keep a word together), `--opt=PATH` and
`of=PATH` are opened up, `sh -c '...'` is split again, and each word that
looks like a path is resolved against the call's working directory. A
command whose working directory is itself inside a refused path is refused
outright. That catches `cat key.json` run from inside a refused directory
and `cat ../answers/key.json`, which the text never names. It is still a
guard against reaching for the path, not a sandbox: a path built at run time
is not seen.

**Where an agent may write.** `write_roots`, per agent and team-wide under
`"policy"` (an agent's are added to the team's), is for a team whose agents
read widely but must change only their own tree. Once any are declared,
every path a write names must be under one of them, the agent's own durable
workspace, or the team's shared directory: a file tool that writes, or in a
shell command a redirection, the destination of `cp`, `mv`, `rsync`,
`install` or `ln`, an argument of `rm`, `touch`, `mkdir` or `tee`, the file
of `sed -i`, `dd of=`. Reads are not limited, and `/dev/*` and `/proc/*`
are always fine (`2>/dev/null`, `>&2`). Every agent's durable workspace is
its own to write, declared or not: a file tool or a shell command that
writes into a teammate's is refused, confined or not; reading one is fine,
and `"policy": {"private_workspaces": false}` turns it off.

**Task projects.** `"allowed_task_projects": ["home", "web-*"]` (fnmatch
patterns) names the projects an agent may create, claim, update, complete
and list tasks in. `list_tasks` hides the rest, `under` a task outside them
is refused, and with exactly one literal project named and none given,
`create_task` defaults to it. A subtask is always in its parent's project
(see Tasks form a tree), so scoping a project scopes its whole tree. It is
enforced in the task server, so it holds on any host.
`"task_projects_limit": "create_assign"` (in the agent's entry, or team-wide
under `"policy"`; the entry wins) narrows the limit to creating and
assigning, for an agent that coordinates across projects: `create_task` in
or under a project outside them, and `update_task` giving a task outside
them an owner or moving it under a parent outside them, are refused, while
listing (`under` included), claiming, updating notes or status and
completing any task are open. `"all"`, the default, is the limit on
everything. `"create-assign"` and `"assign"` are accepted too.

Team-wide, `"policy": {"detach_commands": [regex...]}` refuses a foreground
run of a command that takes hours unless it is already detached, and
`"forbidden_commands": [{"pattern", "message"}]` refuses outright with that
message. **Images still being written**: a file tool that reads a `.png`,
`.jpg`, `.gif` or `.webp` without its end marker (PNG's IEND, JPEG's EOI,
GIF's trailer, a RIFF size the file has reached) is refused, with a note to
wait and read it again. The image goes to the model with the next request;
truncated, the provider rejects the request, and on some runtimes every
later request in that conversation fails with it. A JPEG last changed more
than ten minutes ago passes without one: nothing is writing it, and data
after the end marker is legal there (a phone's motion photo). `"policy":
{"refuse_partial_images": false}` turns it off. The generic hook accepts
the nested `toolCall`/`conversationId` payload shape too and answers
`{"decision": "deny"|"allow", "reason"}`.

**MCP servers of your own, and the agent bundle** (downstream ask #17). A
roster may add MCP servers team-wide or for one agent; an agent's entry
wins, name by name:

```json
"mcp_servers": {"github": {"command": "github-mcp", "args": ["stdio"],
                           "env": {"GITHUB_HOST": "github.com"}, "env_from": ["GITHUB_TOKEN"]}}
```

`env_from` names variables taken from the supervisor's environment when the
agent starts. Every runner mounts these beside a-team's own servers: Claude,
Codex, and OpenCode and other ACP harnesses alike, with no code for the
server in any of them. `mcp_server_tools` (below) says which of a server's
tools an agent may call, and Codex gets it as its own `enabled_tools` and
`disabled_tools`. `python -m ateam.bundle AGENT --format
json|claude|opencode|codex|acp` prints one agent's whole bundle in a
harness's form, for a host that installs agents itself. The bundle holds
its identity, the norms, its `"skills"` directories and its servers. A
rendering shows `env_from` values as `${NAME}`, never the values.
`ateam.bundle.bundle(team_dir, agent)` is the same as data.

**More rules on the same gate** (downstream asks #27 and #26):
- `"command_rules": [{"program": "git", "deny": ["push", "tag"], "allow":
  [...], "message": "..."}]` refuses a program's subcommands. `git -C repo
  push` counts as `git push`; with `allow`, anything not listed is refused.
- `"mcp_server_tools": {"github": {"disabled": ["delete_repo"]}, "jira":
  {"enabled": ["get_issue"]}}` holds for a generic MCP call
  (`call_mcp_tool` with server and tool) and for flattened names
  (`mcp_github_delete_repo`, `mcp__github__delete_repo`,
  `github_delete_repo`) alike.
- The shell write parser follows `cd` across a command, and sees `-o FILE`,
  `--output FILE` and `--output=FILE` (except for programs whose `-o` is a
  switch, like grep and ls), and `patch -d DIR`, as writes. So `cd ../qa &&
  cc -o x main.c` is refused when `../qa` is another agent's workspace.
- `"read_exceptions": [...]` (per agent, or team-wide) lets an agent read
  under `refuse_paths`, a reviewer reading the answer key for example; its
  writes there stay refused. `"readable_team_files": ["NORMS.md"]` lets file
  tools read those files in the team directory, which is otherwise the
  servers' alone.

Each goes in an agent's entry or team-wide under `"policy"`, like the rest.

**Validators** (downstream ask #29) are a team's own checks, run before the
call. Shell parsing will never be complete, and a team knows rules no
platform can:

```json
"validators": [{"tools": ["post_to_channel", "Bash"], "cli_regex": "^git push",
                "resolve_file_refs": true, "command": ["python3", "/srv/checks/style.py"]}]
```

It goes at the roster's top level, or under `"policy"`.

The call goes to the command as JSON on stdin (`agent`, `tool`, `args`,
`cwd`, `team_dir`, and with `resolve_file_refs`, `files` holding the
contents of the files it names).
- **Exit 0** lets it run.
- **Exit 1** refuses it, and stdout is the reason the agent sees.
- **`{"hold": true, "note": "..."}` on stdout** holds it once with the note,
  as a memory trigger does, and the same call made again goes through.
- **Anything else** (another exit code, a crash, a timeout over 30 s) is a
  `validator_error` event, and the call goes ahead: a broken check does not
  stop the team.

Team tools are checked inside their MCP server, so validators hold on every
host. Other tools are checked wherever the policy is asked: the generic
hook, the OpenCode plugin, and the Claude runner.

## Reactive teamwork (no human polling)

A teammate's message *wakes* the agent it was sent to. Whatever that agent sends
in reply lands in another inbox and wakes them in turn, so one instruction
cascades through the team and comes back to you when it's done. Nobody sits on
unread mail waiting to be prodded — a message from a teammate causes work the
same way a message from you does.

```bash
python -m ateam.supervisor --say "manager: get X built and verified"   # until idle
python -m ateam.supervisor --daemon        # stay up, react as mail arrives
python -m ateam.supervisor --status        # who has mail waiting, whose turn is running (read-only)
```

**Spreading the work.** `list_teammates` says how busy each teammate is, and
the caller too: working now or not, waking mail not yet picked up, and the
share of the last hour and day spent in turns. It ends with where the caller
stands ("Over the last hour you were busier than 2 of your 3 teammates"). Its
description asks agents to balance both ways: a busy agent hands part of its
work to a less busy teammate whose role fits, and an idle one offers the
busiest its help. The figures come from `Record.load()`, which times the
turns in `events.jsonl`. Work an agent does outside the supervisor, asked
directly in the IDE for example, is not counted.

Verified with real agents (`evals/test_reactive.py`, which uses a three-agent
team of its own): one instruction to the tpm produced seven turns and this
trace, with no inbox ever checked by hand —

```
user->tpm ; tpm->coder ; coder->tpm ; tpm->syseng ; syseng->tpm ; tpm->user
```

The tpm delegated (it has no shell), coder wrote the file, syseng independently
verified by running it, and the confirmation came back to the user unprompted.

**Runners are the third seam**, deliberately parallel to transport and memory —
they decide *how* an agent is woken:

| runner | wakes an agent by | needs |
|---|---|---|
| `ateam.runner_agy:AgyRunner` (library default) | `agy --conversation <id> -p "<message>"` | the agy CLI |
| `ateam.runner_sdk:SdkRunner` (what `./run` uses with a Gemini key) | a persistent SDK session per agent | `google-antigravity` |
| `ateam.runner_claude:ClaudeRunner` | a Claude Agent SDK session per agent, resumed each turn | `pip install "a-team[claude]"`, `ANTHROPIC_API_KEY` |
| `ateam.runner_codex:CodexRunner` | a Codex `app-server` thread per agent, resumed each turn | the Codex CLI (0.166 or later), `OPENAI_API_KEY` |
| `ateam.runner_acp:AcpRunner` | an ACP session per agent on OpenCode or another ACP harness, resumed each turn | that harness (`npm install -g opencode-ai`) and its own providers |
| `ateam.runner_mixed:MixedRunner` | per-agent runner from `roster.json` | whatever those runners need |
| `ateam.runner_host:HostRunner` | a host's own start / deliver / stop-hook commands, from config | any hosted runtime |
| your own | anything | — |

**`ClaudeRunner` runs agents on Claude**, with no Antigravity anywhere. Set
`ATEAM_RUNNER=ateam.runner_claude:ClaudeRunner` and `ANTHROPIC_API_KEY` in
the supervisor's environment, or put one agent on it in a mixed team:
`{"name": "qa", "runner": "ateam.runner_claude:ClaudeRunner", "model":
"claude-opus-5-5", "effort": "high"}`.
Bedrock, Vertex and Foundry work too, through their usual `CLAUDE_CODE_USE_*`
settings. A claude.ai login does not: Anthropic does not allow one in a
product built on this SDK.

- **Same team, same tools.** Agents get the same MCP servers, brief, memory
  and roster policy as on any runtime.
- **Agents have a fixed tool list.** A call outside it is refused, because
  nobody is there to approve it. `tools_off` takes either runtime's names:
  `run_command` withholds `Bash`.
- **Sessions live in `<team_dir>/claude`,** apart from your own `~/.claude`.
  Your settings and `CLAUDE.md` files are not loaded unless you set
  `"setting_sources"`.
- **Provider keys are unset in agents' shells.** That keeps them out of a
  stray `env`. It does not stop a determined agent, which runs as the same
  user. Only a container does.
- **Spending is yours to limit.** This bills your API key. With no model named,
  the manager and anyone who reviews run on Opus and the rest on Sonnet. A turn
  stops at $1: set `max_budget_usd` in the runner config or on a roster entry to
  change that, and `"max_budget_usd": null` in the config to turn it off.
  `max_turns` is off by default. Turns are recorded with what they cost.
- **Other models can go through a gateway.** A roster entry with
  `"gateway": {"base_url": "https://openrouter.ai/api", "token_env":
  "OPENROUTER_API_KEY"}` and that gateway's `"model"` runs through the same
  runner, keeping hooks, policy and steering. It has limits. Anthropic does not
  support this for other vendors' models, so a CLI release can break it. It has
  been tested against a local stand-in, not a real gateway, and the CLI still
  sends its thinking and effort fields, which a vendor may refuse. The dollar cap
  does not apply and costs show as unpriced, because the CLI would use Claude's
  rates, so set the spending limit at the gateway. `base_url` must be https or
  loopback, and the key must be in the supervisor's environment; it is unset in
  the agent's shell. On a team with other runtimes, use
  `ateam.runner_mixed:MixedRunner`; its `"runners"` config gives each runner
  class its own settings.
- **It does not contain agents.** File tools are held to an agent's workspaces
  by the policy, but `Bash` runs with the supervisor's access. Run the team in
  a container, or withhold `Bash`.
- **Recall needs a judge of its own.** With no Gemini key and no agy CLI, set
  `"judge_via"` to a command that calls Claude (see Recall).

**`CodexRunner` runs agents on OpenAI models**, through Codex's `app-server`.
Set `ATEAM_RUNNER=ateam.runner_codex:CodexRunner` and `OPENAI_API_KEY` in the
supervisor's environment, or put one agent on it in a mixed team:
`{"name": "qa", "runner": "ateam.runner_codex:CodexRunner", "model":
"gpt-6-astra", "effort": "high"}`. It needs the Codex CLI, 0.166 or later
(`npm install -g @openai/codex`, or `"codex": "/path"` in the runner config
naming one), and no Python package. Codex rather than the openai library
because Codex is the agent loop (shell, patch tool, MCP client, threads that
resume and compact), as Claude Code is for `ClaudeRunner`; the library alone
would leave a-team writing and maintaining all of that. Each turn starts
`codex app-server`, resumes the agent's thread, runs one turn and exits, so a
supervisor restart loses nothing. First-run setup lists OpenAI as a runtime
and says what is missing.

- **Same team, same tools.** Agents get the same MCP servers, brief, memory
  and roster policy as on any runtime. Mid-turn notes (new mail, repeated
  calls) reach the model through Codex's turn/steer.
- **The key is read from the environment only.** The runner defines its own
  model provider with `env_key`, so a ChatGPT sign-in on the machine is never
  used and nothing is written to Codex's `auth.json`.
- **Threads live in `<team_dir>/codex`,** apart from your own `~/.codex`.
- **Commands run in Codex's own sandbox.** Writes are held to the agent's
  workspaces (plus its own and the shared directory) by the kernel: a write to
  `/etc` failed with "Read-only file system". Reads are not held, so this is
  not containment. Network is on; `"network": false` turns it off. Nobody is
  asked anything mid-turn: a command the sandbox refuses just fails, and the
  agent sees that. Inside an unprivileged container the sandbox cannot
  start (bubblewrap: "Creating new namespace failed"), and every command
  fails; there, set `"sandbox": "danger-full-access"` in the runner config
  and let the container contain the agent, as it does OpenCode and Claude
  agents. `"read-only"` is the third choice.
- **Provider keys are unset in agents' shells.** OpenAI, Anthropic and Gemini
  keys are excluded; `echo $OPENAI_API_KEY` printed nothing.
- **`tools_off` takes any runtime's names.** `run_command` withholds the
  shell, `search_web` web search, `invoke_subagent` sub-agents; any other name
  withholds that team tool. Codex's own extras that an unattended agent should
  not have are off: browser, computer use, plugins, apps, image generation and
  its background daemon.
- **Spending is yours to limit.** This bills your API key. With no model named,
  the manager and anyone who reviews run on `gpt-6-astra` and the rest on
  `gpt-6.1-sol`; effort defaults to medium. Codex reports tokens, not prices,
  so turns are recorded with tokens and no cost. A turn stops at 1,000,000
  tokens not counting cached input: set `max_turn_tokens` in the runner config
  or on a roster entry to change that, and `null` to turn it off. As with the
  Claude cap, a stopped turn is not retried; you get a note, and a reply
  continues it. Running out of credit stops the team, as on the other
  runtimes.
- **Other endpoints.** `"provider": {"base_url": ..., "env_key": ...}` in the
  runner config points the runner at any endpoint that speaks OpenAI's
  Responses API. Only OpenAI's own has been tried.
- **What has run.** 16 tests run the real `codex app-server` against a local
  stand-in for the Responses API, with no key and no cost. Live, two turns on
  `gpt-6-luna` with a real key on a scratch team wrote and ran a file,
  messaged a teammate through the bus, and resumed the same thread on a second
  wake. A supervised three-vendor team has run too: lead on Claude Sonnet,
  coder on Codex, qa on Gemini 3.8 Flash, in one `MixedRunner` team. Not yet
  run: `gpt-6-astra` as a Codex agent, a non-OpenAI endpoint.

**`AcpRunner` runs agents on OpenCode and other ACP harnesses.** ACP is
the Agent Client Protocol, which editors (Zed, JetBrains, Neovim plugins) use
to drive agents: JSON-RPC over stdio, with `initialize`, `session/new` (which
takes MCP servers), `session/resume` or `session/load`, `session/prompt`,
`session/update` notifications (message chunks, tool calls, usage),
`session/cancel`, and `session/request_permission`, where the agent asks the
client before a tool runs. That is enough for a teammate: the session survives
between turns, and a-team's MCP servers (memory, bus, tasks, self) go in with
`session/new`, so the agent reaches the team. Set
`ATEAM_RUNNER=ateam.runner_acp:AcpRunner` with
`ATEAM_RUNNER_CONFIG='{"agent": "opencode"}'`, put it on the whole team with
`"supervisor": {"runner": "ateam.runner_acp:AcpRunner", "runner_config":
{"agent": "opencode"}}` in the roster, or put one agent on it in a mixed
team: `{"name": "coder", "runner": "ateam.runner_acp:AcpRunner", "model":
"google/gemini-3.8-flash"}`. It needs the harness and no Python package:
`npm install -g opencode-ai` for OpenCode, and first-run setup offers
OpenCode as a runtime when the `opencode` command is on PATH. Each turn
starts the harness, resumes the agent's session (`session/resume`, else
`session/load` with the replay ignored, else a new session), sets the
session's `model` option to the roster's model (for OpenCode that is
`provider/model`, like `google/gemini-3.8-flash`), sends the wake, records
tool calls, tokens, context size and cost as the harness reports them, and
exits, so a supervisor restart loses nothing. A new session's first prompt
carries the agent's brief, because ACP has no system prompt.

- **Which harness.** `"agent"` picks a preset: `opencode` (the default),
  `grok` (`grok agent stdio --no-auto-update`), `goose` (`goose acp`) or
  `gemini` (`gemini --experimental-acp`); `"command": [argv...]` runs any
  other ACP agent. `"env"`, `"model"` (when the roster names none),
  `"models"` (offered without asking the harness) and `"timeout"` are
  optional. OpenCode has been run against it at length, and `agy acp`
  through the check below; the other presets are those harnesses' documented
  ACP commands, untested.
- **Check a harness before you put a teammate on it:**

  ```bash
  python -m ateam.acp_check -- some-cli acp
  python -m ateam.acp_check --model big --second-model small --env NAME=VALUE -- some-cli acp
  ```

  It runs the command as a teammate for four short turns, on a team of its
  own in a directory it removes (under `~/.cache/a-team`, or `--dir`), and
  says what held: the team's tools
  reached, outgoing mail held by a validator and corrected, writes and
  commands outside `write_roots` refused, a cancelled turn and its command
  stopped, the conversation kept in a new process and on a second model,
  and tokens recorded. It spends those turns on the harness's sign-in.
  `--env` is for the setting that makes the harness ask before each tool,
  if it has one. OpenCode without a-team's plugin fails the two write checks
  as it comes, and passes everything once its `edit` and `bash` permissions
  are `ask`.
- **`agy acp` needs `"toolPermission": "strict"`** for `write_roots` to hold
  everywhere. With its default setting it asks before file writes, except
  under `/tmp`, where it writes without a word; with `always-proceed` it
  never asks. The setting is for everyone who uses that settings directory,
  so give the team one of its own: put `{"toolPermission": "strict"}` in
  `DIR/antigravity-cli/settings.json` and run
  `"command": ["agy", "acp", "--gemini_dir", "DIR"]`. With that, agy 1.6.3
  passed every check above. Another build of the CLI may read its settings
  from another place under `DIR`, and says nothing of a file it does not
  read: if the check still finds writes to the temporary directory unasked,
  that is what happened.
- **A refusal worded as a reply is a failure.** `agy acp` ends a turn its
  provider refused as if it had gone well, with the refusal as the agent's
  text ("⚠ You have exhausted your quota on this model."). A turn that ends
  on such a line is a failed turn: its mail goes back, and the agent moves
  to its next model.
- **The harness's own config is used as is:** providers, sign-ins,
  `AGENTS.md`. Keys come from the supervisor's environment, never the roster.
- **Policy covers only what the harness asks about.** A permission request
  is answered from the team's policy, allow or reject. But a client is asked
  only about the calls the harness asks permission for, and some arrive
  without arguments: OpenCode's file read asks with no path. So for OpenCode,
  a-team sets `OPENCODE_CONFIG_DIR` to its own directory
  (`ateam/acp_plugins/opencode`), which holds a plugin, `ateam-policy.js`,
  that OpenCode loads beside your own config. Its `tool.execute.before` hook
  checks every call, with full arguments, through `python -m ateam.runner_acp
  check` (the same `ateam.policy` every runtime uses), and a refusal reaches
  the model as the tool's error, with the reason. Its `shell.env` hook blanks
  the keys that run agents in the commands the agent runs. Verified live: a
  read of a `refuse_paths` file was refused with the reason, and the agent's
  shell saw no `GOOGLE_GENERATIVE_AI_API_KEY`. For other harnesses, set their
  permission mode to "ask" so the questions come. A request is judged by
  the tool's name, and by ACP's own `kind`, command and file locations,
  since many harnesses send a title written for people in place of a name.
- **What it does not claim.** Every reported tool call is audited
  (`supports_audit`). `tools_off` refuses the call, but the model still sees
  the tool (`supports_capability_scoping` is false). Commands run as the
  supervisor's user (`supports_containment` is false); run the team in a
  container. Tokens and cost are recorded when the harness reports them
  (OpenCode does); account limits are not reported over ACP, except that
  with `agy acp` the agy CLI is asked beside it (see `model_pools`).
- **Model fallback works.** A 429 from the harness moves the agent to the
  next of its `fallback_models`, as on the Claude and Codex runners.
- **A long conversation can be handed over.** Every step of a turn re-reads
  the whole conversation, so a step's cost grows with it: one coder's
  conversation ran from 24k to 225k tokens over 401 calls and cost $12, 95%
  of it re-reading cached context. With `"handover": {"at": 100000,
  "hard": 160000}` in the runner config, a conversation past `at` tokens is
  handed over:
  1. The agent is told, at its next step, to reach a clean point and end
     its turn. ACP reports the context only when a turn ends, so the a-team
     OpenCode plugin writes it after every model step
     (`acp_context/<agent>.json`) and the runner watches that.
  2. When the turn ends, the agent is asked, in the same conversation (its
     context is cached, so this is one cheap step), to save anything worth
     keeping with `save_memory` and write a handover: the goal, what is
     done and where (branch, commit, files), the next step, hard-won facts,
     ids it must answer, and promises.
  3. The conversation is retired, and the agent's next turn starts a fresh
     one with the handover ahead of its mail. The handover is kept in
     `handovers/<agent>.json` until delivered, then as
     `<agent>.used.json`.

  Past `hard`, the turn is cut where it stands and handed over the same
  way, and its mail goes back for the fresh conversation. A conversation
  that began from a handover hands over again only once it has doubled, so
  one that starts large does not hand over on every turn. Each handover is a
  `handover` event. It is off by default. On 11 real conversations from
  the maintainers' own team, cut at 100k tokens, a handover written this
  way scored 4.18 of 5 against 2.18 for none, rated by a judge from another
  vendor on whether the agent could have carried on the way it did
  (`bench/handover/handover_eval.py`; a cheaper model summarizing the
  transcript scored 4.27, within noise). Live on OpenCode, the next conversation
  answered from the handover alone, reading no file.

**A second review from another vendor's model.** A reviewer on the same model
as the author shares its blind spots. So, when a team asks for it, every
approved code review is followed by one call to a model from somewhere else,
given the review and the change, asking for defects. Put
`"second_review": {"model": "gpt-6-astra"}` in roster.json, or under
`"policy"`; it is off unless the team asks. It is findings only: it cannot
block, approve or reopen anything.

- **When it runs.** After a turn in which an approved code review (one with a
  proof file) was recorded. Reviews that ask for changes, and document
  reviews, are not sent.
- **What is sent.** The review (what, author, reviewer, findings, proof file)
  and the change: what git says moved in each workspace since the episode
  began, committed or not, plus new files, up to 8,000 characters each. Up to
  60,000 characters in all (`max_chars`). Without git there is no change, and
  nothing is sent.
- **`"paths": [globs]`** limits it to changes touching those paths, for only
  the risky ones.
- **One call, key from the environment only.** One call to OpenAI's Responses
  API with `store: false`; the key is `OPENAI_API_KEY` in the supervisor's
  environment and nowhere else. `"provider": {"base_url": ..., "env_key": ...}`
  points it at another endpoint that speaks the Responses API, https or
  loopback only.
- **What comes back.** If it finds something, the reviewer who approved gets a
  message from the supervisor, kind `review`, saying it is findings only and
  to check each against the code and reopen the work if one holds. "No
  findings." sends nothing. Every check, skip and error goes on the record as
  a `second_review` event, with tokens.
- **It does not hold up the team.** It runs off the supervisor's thread. It
  does not hold the answer to the user either: if the lead reports straight
  after the approval, the findings arrive after the report.
- **What has run.** 8 tests against a local stand-in. Live, on `gpt-6-astra`:
  given a password check with two planted bugs that a review had approved (a
  missing hash lets any password in; the stored hash itself is accepted as a
  password), it found both, in 8 seconds and about 700 tokens.

**`HostRunner` is for a runtime that owns the agent loop** — an IDE or hosted
agent platform whose whole surface is "start a conversation", "deliver a
message", and a hook that runs when a turn ends, with no transcript coming
back. Configure its argv templates, a signal directory the stop hook appends
to, and a model map; see the module docstring. The stop hook itself ships:
point the host's at `python -m ateam.hook_stop`, which reads the host's
turn-end JSON, takes the signal directory from `ATEAM_SIGNAL_DIR` or the
runner config, and writes the line the runner counts (with token counts and
any error). Hosts that also call their stop hook on a pause name the key that
tells the two apart in `ATEAM_STOP_IDLE_KEY`. It creates each conversation
with a content-free primer and registers the id *before* delivering the brief,
so no turn ever runs unattributed, and it cancels a turn that outlives its
timeout. Turns the operator takes in the host's own UI are recorded too,
marked `started_by: host` and carrying the token counts the stop hook wrote
(`context_tokens` among them, which memory triggers and the memory nudge
read), since the stop hook sees every turn end. Some hosts fire the stop
hook only once every background command has ended, so a model that left one
running (a `run_command` waiting on stdin), replied and stopped left the
turn open until its timeout cancelled it and redelivered its mail. The
runner config's `"idle_finish": {"last_step": [...], "after": 120,
"every": 15}` is the fallback: `last_step` is an argv (with
`{conversation}`) that prints the conversation's latest step as JSON
(`{"kind": "reply"}`, with `tool_calls` if it made any); when the same
final reply with no tool calls has been the latest step for `after`
seconds with no stop-hook line, the turn ends, `cancel` stops what was
left running, and the turn is recorded with `ended_by: idle_reply`. Off
unless configured; the real fix is in the host's hook. A turn that outlives
its `timeout` but is plainly still working is the other side of this: the
runner config's `"activity": {"glob": "<pattern>"}` (a relative pattern is
taken under the team directory) or `{"command": [argv]}`, with
`"activity_cap"` seconds, extends the deadline each time the probe reports
fresh activity — the glob's newest matching file moved, or the command exited
0 — but never past `activity_cap` from the turn's start, so the cap, not the
clock, ends a turn whose work never stops. A glob sees any change to its newest
match, including that file being deleted, and a pattern under the team
directory sees the whole team's writes, so another agent's files moving extends
this turn too: scope it to this turn's own output, or use a command probe,
which is asked about the turn's `{conversation}`. Off unless configured, and a
cap no larger than `timeout` changes nothing.
`evals/test_runner_host.py` and `evals/test_upstream_host_turns.py` drive
it against a fake host.

Beyond start, deliver and cancel, a custom host needs the same few
operations wherever it runs, so the runner config's `"verbs"` names an
optional command for each. Each gets JSON on stdin, and one that is not
configured is skipped:

| Verb | When | In | Out |
|---|---|---|---|
| `list_models` | model choice, `doctor`, the app's picker | nothing | a JSON list of model ids |
| `title` | a conversation is registered (`"title_format"`, default `{agent} ({team})`) | `{conversation, agent, title}` | |
| `archive` | a conversation is retired | `{conversation, agent}` | |
| `mark_read` | a turn ended without a message or @mention to the operator | `{conversation, agent}` | |
| `quota` | the supervisor, every few minutes, on a team with `model_pools` | nothing | what is left: `{"limits": [...]}`, see "Models that share a quota" |
| `judge` | recall, trigger and prediction judging with `"judge_via": "runner"` | `{prompt, model}` | the model's answer |

**A host with a local HTTPS service can be asked directly**, with no command
launched for each operation. The runner config's `"transport"` describes
start, deliver, cancel and any of the verbs above as requests, and each one
not described there stays a command:

```json
"transport": {
  "type": "local_https", "protocol": "connect_json",
  "discover_argv": ["host", "local-url"],
  "auth": {"token_file": "~/.host/token", "header": "X-Csrf-Token"},
  "tls": {"ca_file": "~/.host/cert.pem", "server_name": "localhost"},
  "start": {"endpoint": "/Start", "response_path": "conversation_id",
            "body": {"agent": "{agent}", "model": "{model}", "prompt": "{prompt}"}},
  "deliver": {"endpoint": "/Deliver", "body": {"id": "{conversation}", "text": "{message}"}},
  "list_models": {"endpoint": "/Models", "response_path": "response.models",
                  "fields": {"id": "modelId", "label": "displayName"}}
}
```

- The address is a fixed `"url"`, or what `discover_argv` prints. It is asked
  for once, and again when the host is not there any more. Only `https://` on
  this machine is accepted.
- The certificate is always verified. `ca_file` may be the host's own
  self-signed one; `server_name` is the name in it, when that is not the
  address.
- The token file must be yours and mode 600. It is read for each request and
  never logged.
- A request that got no answer is not sent again: the stop hook or the
  turn's timeout settles it. An error answer is a failed delivery, except
  one that says the host stopped waiting (HTTP 408, 499, 502 or 504, or
  Connect's `canceled` and `deadline_exceeded`).
- A command gets the agent and team in its environment; a request has only
  its body, so put `{agent}` and `{team_dir}` there if the host needs them.

`python -m ateam.host_http --team-dir DIR` checks it against the running
host and starts nothing. `ateam/host_http.py` has the details. It has run
against a fake service only (`evals/test_host_http.py`).

A host that reads a hooks file gets one per agent from
`python -m ateam.install_plugin --hooks-out FILE --agent NAME`: the team's
pre-tool hook (`ateam.hook_pre_tool_use`), post-tool hook and pre-model hook
(`ateam.hook_step`), with that agent's identity in their env. It is rendered
from the agent's bundle. A host that reports a tool's failure only as text
can name it with the roster's `"error_patterns"` (regular expressions,
team-wide and per agent), and a matching result is recorded as an error. The
agy plugin's install records a hash of each module it copies;
`python -m ateam.doctor --integrity [DIR]` (or `ateam.install_check
--integrity DIR`) then lists any file changed, gone or added since. It needs
no source checkout to compare against, unlike `--drift`.

A host's own shapes are data, not code: `ATEAM_HOST_PRESET` names a JSON
preset (`ateam/host_preset.py`) that the host's adapter ships.
- `transcript` names the transcript's path pattern and the JSON paths to its
  token counts and model. `hook_stop` fills in what a stop payload lacks from
  there, so a payload without usage still gives `context_tokens`.
- `parents` names payload keys, or a file and paths, that hold a subagent's
  parent and root conversation ids. `hook_pre_tool_use` follows them, so a
  subagent's call is its parent agent's. The common
  `parentConversationId`-style keys are followed even without a preset.
- `"allow_json": false` prints nothing on an allowed call, and
  `"exit_zero": true` answers a refusal with exit 0 and the JSON deny.
- `turn` (`{"user": {"path": "type", "equals": "user"}, "sum":
  ["output_tokens"]}`) takes a turn as the transcript lines since the last
  user input. Fields named in `sum` are added up over its steps (a
  multi-step response writes a line per step), and the rest come from its
  latest line. `"stop_allow_json": true` makes `hook_stop` answer
  `{"decision": "allow"}` on every call.
- `step_envelope` is how `hook_step` hands a note to the host: any JSON, with
  every `"{text}"` string replaced by the note, such as
  `{"injectSteps": [{"ephemeralMessage": {"content": "{text}"}}]}`. The
  default is agy's `systemMessage`.

A verb that fails is recorded as a `host_verb` event, and the turn goes
on. With `judge`, a team on any host judges with the host's own model and
no second API key. A host's adapter becomes a short shim mapping these to
its own API (downstream's language-server host, ask #15).

**Turns run concurrently.** The supervisor dispatches with the runner's
`begin()`/`poll()` and reaps turns as they end, so four agents with mail take
one turn's time rather than four, and a twelve-minute turn for one agent holds
nobody else up. A runner that only implements `wake()` gets `begin`/`poll` from
the base class (one thread per turn). What is in flight is in
`inflight.json` in the team directory; a restarted supervisor resumes turns the host is still
running and redelivers the mail of turns that died with it. A wake path that
fails is retried with exponential backoff rather than at process speed, every
failure is an event, and three in a row send one message to the manager.
`--inbox-pull` wakes an agent with a one-line summary and lets it read its
mail with `check_inbox`, for hosts that would rather not see every message
body pasted into a prompt. `check_inbox` marks mail read as it returns it,
so during a supervised turn it first writes a receipt
(`receipts/<agent>.jsonl`). If the turn fails, everything it took and that
is no longer waiting goes back once, including mail that arrived mid-turn,
except channel posts that did not mention the agent: those stay read (an
agent 334 posts behind had failed turn after turn reading them). Each message
is marked `redelivered`, with what the failed turn had already sent, so the
agent can tell what is done from what is not. For a deep inbox,
`check_inbox(summary=true)` shows direct messages, posts that mention the
agent and blockers, and counts the other channel posts by channel and kind,
leaving them unread; `check_inbox(ack_channel="billing")` (`"*"` for every
channel) or `check_inbox(ack_older_than="2026-12-11")` marks such posts read
without showing them.

```bash
export ATEAM_RUNNER=ateam.runner_sdk:SdkRunner
export ATEAM_RUNNER_CONFIG='{"model":"gemini-3.8-flash"}'
```

The CLI runner is the default when `ATEAM_RUNNER` is unset, because it is the
one with no dependencies; it makes a team work *inside Antigravity proper*, so
agents get the harness's tools, policies and subagents, and sessions are
visible to Remote Control. The SDK runner keeps sessions alive between wakes,
supports hooks, records an audit log, confines its file tools (not its shell)
to the agents' workspaces, and enforces `tools_off` at the capability level.

`ateam.runner_mixed:MixedRunner` enables mixed runtimes where individual agents
can run under different runners configured per agent in `roster.json` (e.g.,
`"runner": "ateam.runner_agy:AgyRunner"`). The two runtimes trade rather than
rank:
- **SDK runner**: enforces `tools_off` for real (an agent given it reports `NO TOOLS`
  and cannot write a file) and supports compaction/tool hooks.
- **agy CLI runner**: routes through Antigravity's backend to reach models the API
  key cannot (Claude models among them; `python -m ateam.models available` lists them),
  trading capability-enforced tools for broader model availability.

This allows roles like `qa` to use a frontier model on the CLI while implementers
like `coder` remain on the SDK with capability-enforced roles.

`check_inbox` still exists as a tool — useful mid-task, since a teammate may
answer while you're working — but it is no longer how delivery happens.

**Messages have a kind.** `send_to_teammate(to, content, kind=..., task_id=...)`:
`deliverable`, `question`, `blocker`, `review` and `reminder` wake the
recipient, as does the default `work`; `ack`, `fyi` and `status` are left in
the inbox for the recipient's next wake and wake nobody. One review used to
cost six turns (request, forward, verdict, cc, user, cc); now
`record_review(..., task_id=)` delivers the verdict to the author as one
`review` message, `complete_task` tells the task's creator, and an ack costs
nothing. The tool result says `[queued for X; ...]` and whether a supervisor
is running to deliver it — never "delivered", which a manager once read as
received and waited on eleven times in seven minutes. `list_retros` reads
back what `record_retro` wrote. A message to the operator may also carry
`predicted`, one line on how the agent expects them to react; see
"Predicting the operator" below.

**A review's findings are a list.** `record_review(..., finding_list=[{id,
text, axis, severity, round}])` records each defect on its own (`id`
defaults to `F1`, `F2`..., `round` to one more than the earlier reviews of
the same task); the text summary is still written to `findings`, and a
plain `findings` string still works, as an untagged review. The author of
the work answers one with `answer_finding(task_id, finding_id, why,
change)`, kept in `finding_answers.jsonl`, and `list_reviews` shows every
finding with its round, axis, severity and answer. `Record.review_defects()`
counts a week's round-1 findings by author and axis, with how many were
answered and how many reviews were untagged. On one team, 63% of 177
findings over two weeks saved no durable lesson, and a format written by
hand into the findings string was checked by nothing.

Runaway protection: a hop budget bounds one stimulus (`--max-hops`, default 32)
so agents can't ping-pong your token budget away, and an agent that fails is
logged and skipped rather than stopping the team. Both are tested. In a
running team the budget is a rate: at most `--max-hops` wakes in any
`ATEAM_HOP_WINDOW` seconds (default 600). Mail it holds back waits, the
agent shows as `held` in `Record.presence()`, and the user's own messages
always wake their recipient.

### Reaching an agent during a turn

A turn can run for many minutes, so two things no longer wait for it to end.

**Mail.** Waking mail that arrives during a turn is put in front of the model at
its next step: who it is from, the start of each message, and a pointer to
`check_inbox`. The agent reads it there, so one path still takes mail out of an
inbox, and it comes back if the turn then fails. Quiet channel posts still wait
for a wake.

**Repeats.** An agent that makes the same call 3, 5 or 8 times in a row gets a
note saying so. Fields where the model describes a call, such as `toolSummary`,
do not count as part of it. The note is advice: nothing stops the call.

Each note is shown once. Only supervised turns get them, so a person's own
session with the plugin installed is left alone. How a note gets there depends on the runtime:

| Runtime | How a note arrives |
|---|---|
| agy CLI | The plugin's `hooks.json`, before each model call |
| Claude | The runner's tool hook, after each tool call |
| Antigravity SDK | That SDK's post-tool hook can only look, so a person's mail or a repeat of 5 or more refuses one call and says why. Anything else waits for the next team tool result. |
| OpenCode | The end of the result of the call it just made, through the a-team plugin's `tool.execute.after` hook; the runner counts calls itself. |
| Other ACP harnesses | The end of the next team tool result; the runner counts calls itself. |
| Any other host | The end of the next team tool result. Point the host's hooks at `python -m ateam.hook_step` if it has them: `tool` after a tool call, which also puts the call on the record, and `model` before a model call. |

Each note is recorded as a `steer` event in `events.jsonl`.

### What the roster adds to a wake

Two roster keys add a note to a wake, after its messages. Each is set at the
roster's top level for the team, or in an agent's entry, which wins; `""` or
`0` there turns it off for that agent.

`"operator_reminder": "Answer in the thread I asked in."` is added to every
wake that carries a message from the operator (a direct message, or a post
that woke the agent), as `[Reminder from the operator] <text>`. The
operator's standing instructions otherwise live only in a brief read once,
many turns ago.

`"memory_nudge_tokens": 60000`: once an agent's conversation passes that many
tokens of context (`context_tokens` of its last turn, else `input_tokens`),
its next wake asks it, once per conversation, to save what it has learned
with `save_memory` before the conversation is compacted or cycled.
Auto-cycle distills at its own, higher threshold; this asks earlier, while
the agent still knows what was hard. Who has been asked is kept in
`memory_nudges.json`, so a restart does not ask again.

Pinned memories come before either, on every wake, whether recall is on
or not; see "Recall" below.

**A team gone quiet with work in hand is reminded of it.** Only waking mail
starts a turn, so an agent that ends its turn with "next: run the fit" in a
status post, asks a teammate something in one, or has its conversation
handed over at the size limit mid-task leaves the work with nobody. Once no
turn has run and nothing waking has waited for ten minutes, the supervisor
sends whoever spoke last on each open task (not done, failed, cancelled,
iceboxed or blocked, last spoken of within a day) one `reminder`, quoting
what they said and saying what to do: carry on, hand it on as work or a
question, or mark the task done or blocked. A task whose last word was
addressed to a person is left alone. It happens once per quiet stretch,
and at most `max` times per task until a person speaks on it or its status
changes. `"idle_nudge": {"after_min": 10, "max": 3}` in the roster sets
both, and `"idle_nudge": false` turns it off. Counts are kept in
`idle_nudges.json`; each reminder is an `idle_nudge` event.

**A turn the operator starts in the host** -- typing into the agent's own
pane on agy or another host whose hooks point at `python -m
ateam.hook_step` -- is no wake, so neither note reached it, and one team
kept a hook of its own to say the same. The `model` hook, for a team agent
with no supervised turn in flight, adds `"direct_reminder": "Answer me
here, and say which branch you are on."` once at the start of each such
turn, that is the first model call after `direct_reminder_gap` seconds
(default 60) with no model or tool step by that agent, and the
`memory_nudge_tokens` nudge once each time the context passes the limit,
armed again when it falls back below. Both keys are set like the two
above, at the top level or per agent. State is `direct_turns.json`.

### Predicting the operator

An agent writing to you can say how it expects you to react, and find out
whether it was right. `send_to_teammate(to="user", ..., predicted="approves,
asks what it costs")` and `post_to_channel(..., predicted=...)` take one
line; it is kept on the bus record with the message and never shown in it.
Your reaction is your first reply in that message's thread or, for a direct
message, your next direct message to that agent, unless the agent wrote
there again with a new prediction first, which then gets it. The
supervisor's idle loop pairs them once a minute and writes each pair to
`<team_dir>/predictions.jsonl`.

Someone other than the author marks each pair hit or miss, with why. The
roster decides who:

```json
{"operator_predictions": {"require": false, "judge": null,
                          "reviewer": null, "lessons": true}}
```

`judge` names a model that marks them (recorded as `judge:<model>`; the
recall judge's settings, `judge_via`, `key_env` and so on, may sit beside
it). A model other than the author's is the point: one model does not grade
its own guess, and several models together are how a team learns to write
like you when it needs to. With no judge, the `reviewer` agent is sent the
pairs as a `review` message from the supervisor, its own predictions going
to another agent, and marks them with `mark_prediction(msg_id, hit|miss,
why)`; any agent but the author can use that tool, and the author is
refused. Each miss goes back to its author once, as a review asking what it
says about how you think, decide or like to be written to, to be saved with
`save_memory`; `"lessons": false` turns that off. With `"require": true`, a
message to you (a direct message, or a post that @mentions you or one of
your handles) without `predicted` is refused, which says to pass it.

**A model of you, before a message goes out** (downstream ask #24). A
roster `"operator_model": {"command": [...], "hold_below": 0.4}` names a
command that reads each draft to you before it is sent. It gets `agent`,
`message`, `predicted`, `channel` and `thread` on stdin, and prints
`{"score": 0-1, "note": "..."}`, with `"hold": true` if the draft should
wait.
- The score is a `scored` row in `predictions.jsonl`, keyed by the
  message's id, next to the agent's own prediction.
- A draft it holds, or one scoring under `hold_below`, is refused once with
  the note. Sent again, it goes out.
- A command that fails sends the message unscored, and records a
  `validator_error` event.

Your side of it is feedback. **👎 Not like that…** in an agent message's menu
in the app asks why, and what it should have said; so does
`actions.record_feedback(team_dir, msg_id, correction, stated_reason)`. Each
is a `feedback` row, kept apart from what you write in conversation, so a
model of you can tell what you said you want from how you happened to put
it. Building and tuning the model is the team's (or yours); a-team keeps the
seam and the record.

`python -m ateam.supervisor --report` ends with each agent's hit rate,
hits / marked, with how many of its predictions you answered;
`ateam.predictions.report()` returns the numbers. A downstream team kept
all of this by hand, as a principle, a log and a weekly hit rate, because
it measures whether agents get better at modelling you from normal work
rather than from evals, and makes a memory lesson of every miss. The chat
page does not show predictions.

### What is waiting on you

`Record.needs_you()` lists what needs a person, oldest first: a stopped team, a
`question` or `blocker` sent to the operator with no reply yet, a task the
operator owns, and a task an agent marked `blocked`. Only those two message
kinds count, so an ordinary report stays a report, and agents are told to use
them for that alone. A message is cleared by the reply that answers it: one
in the same place (the same thread, or the same channel or conversation
outside any thread) that is addressed to whoever asked, by being a direct
message to them, by an @ of them, or in a channel that wakes them on every
post; or else one in the message's own thread. One reply answers one
question from an agent, the latest still open, so an earlier one waits for
its own. Something else posted in the channel, or a reply in another
thread, clears nothing (any reply in the same conversation used to, and a
question could leave the list unanswered). `actions.clear_waiting` clears
without replying. a-team shows the list at the top of the sidebar when it
has anything on it.
A task the operator owns is how the app's "Follow up later" works: it makes one
from a message, with no channel, and the ✓ on its row marks it done. A task
the operator gives themself tells no agent; nothing is posted or sent.

### Knowing when to stop

An early real run produced 31 messages of pure courtesy — *"Acknowledged, thanks
for standing by"* in both directions — until the hop budget killed it. The cause
was the wake prompt, which told agents to always reply; two agents that always
reply never stop. Three things fix it:

- The wake prompt now says to send a message **only** when it carries something
  the recipient lacks, bans acknowledgements outright, and states plainly that
  doing nothing is a correct outcome.
- **Answering the user ends the episode.** `run_until_idle` stops as soon as the
  user's mailbox grows, on the theory that the ask is done once it's been
  answered. Disable with `--no-stop-on-answer`.
- The user has a real mailbox. Messages to `user` used to go only to
  `bus.jsonl`, which made the answer unreadable without grepping the log and
  left nothing to detect completion from. `--say` now prints what agents
  addressed to you, and the transport contract tests user delivery — an
  alternate transport that drops it gets a team that never stops talking.

### Push instead of polling

The supervisor asks each transport what arrived. The file transport can only be
polled, so `Transport.peek()` is checked on an interval (`--poll`, default 1s) —
cheap, since it's a file read, and the *agents* are still event-driven either
way.

**A push transport replaces the supervisor's scheduling role; it does not
accelerate it.** These are two scheduling models and they do not compose. The
supervisor owns a loop: it decides who wakes next, counts hops against
`--max-hops`, stops the episode when the user is answered, isolates a failed
turn, and requeues mail the turn did not survive. A transport that delivers by
pushing into a live session bypasses that loop entirely — the wake happens
without the supervisor's knowledge, so the hop budget does not count it, the
stop condition does not see it, and a failure has no requeue path. Running both
gets you two schedulers driving the same agents, which is the concrete failure
we hit from a different direction when a stale supervisor process stayed alive:
one agent, two drivers, messages delivered twice.

So if you implement a pushing transport, plan to own what the supervisor was
doing: runaway bounds, episode termination, failure isolation, and at-least-once
delivery. Either drive it *through* `peek`/`fetch` so the supervisor stays the
scheduler and the interval simply stops mattering, or take the loop over
deliberately and reimplement those four guarantees. The SDK's native triggers
(`google.antigravity.triggers.on_file_change` / `every`) push straight into a
live session and are firmly in the second category.

### Long-running work: tasks, projects, and time-based check-ins

Statuses: `icebox`, `queued`, `claimed`, `running`, `blocked`, `review`,
`done`, `failed`, `cancelled`.
- `icebox` is parked: agents cannot claim it, its reminders wait, and only
  the operator takes it back out.
- `review` is done and waiting on an approved review. `complete_task` still
  needs that review where the task requires one.

A task may name the `channel` it is discussed in (`create_task(...,
channel=...)`, `update_task(..., channel="")` to unlink) and the `thread` in
it, the id of the message its discussion hangs off. It also keeps its
`origin`: the message it was made from (id, channel, thread, from, to; a
direct message included). The link lives on the task only. A linked task with
no thread starts one with its first notice in the channel ("Task X: created"),
and every later status change on it is a quiet reply in that thread, not a
new top-level line; a channel change starts over in the new channel, and
unlinking clears the thread.

An agent that creates a task while answering a channel post does not have to
name either: the task is linked to that channel and that post's thread, from
what the agent was woken with. The newest message it is answering decides,
so a task filed while answering a direct message is not linked to an older
channel post from the same wake. A channel it names wins, and `origin` is
recorded either way, for a DM too. An agent that sets a task to `blocked` with
no channel gets it linked to the conversation it is in; with none, the reply
says the task is blocked with no channel and names the channels to pick from.
It is not refused: agents block tasks on their own long sims too.

`rank` orders tasks within a board column. The operator may change any task
through `actions.create_task` and `actions.update_task`. The owner is told:
quietly, except when the change means stop (iced or cancelled while they were
on it) or start (handed to them), which wakes them.

An agent running a sim that takes hours does not need to poll it, and it does
not need to schedule an external cron job to poke itself later either — that
just moves the schedule somewhere nothing here can see it. Instead:

```
create_task(project, title, owner=None, note=None, check_after=None,
            until=None, poll_every=None, deadline=None, every=None,
            collaborators=None, requires_review=None)
claim_task(task_id)                                   # take an unowned task
update_task(task_id, status=None, check_after=None, until=None, every=None, ...)
complete_task(task_id, note, evidence=None)           # the note is required
list_tasks(project=None, owner=None, status=None, task_id=None)  # newest first
```

`list_tasks`, `list_reviews` and `check_inbox` return at most
`ATEAM_TOOL_OUTPUT_BYTES` (default 3,200) inline and end with a count of
what they left out: the `agy` CLI moves a longer tool result into a file, and
a confined agent may not be allowed to read it. A single item longer than
that is cut on a character boundary and says so. `check_inbox` marks read
only the messages it returned, and saves a message too long to show in full
to the agent's own workspace first, naming the file. `list_tasks` notes "in flight with <agent> since
<time>" on a task whose reminder or message started the turn running now.

**Distillation without a token threshold.** `auto_cycle` distills an agent
only once its context passes `ATEAM_CYCLE_THRESHOLD`, so a lightly used
agent may never distill. A roster `"nightly_distill": {"hour_utc": 9,
"min_turns_24h": 2, "exclude_models": [...], "exclude_agents": [...]}` has the
daemon distill, once a day after that hour and only while it is idle, every
agent with that many turns in the last day and no turn in flight. The once-a-
day guard is recorded in `events.jsonl`, so it holds across restarts.
`python -m ateam.supervisor --nightly-distill [--dry-run] [--force]` runs
the same sweep from any scheduler. `--distill-all` and `--cycle-all` run their
turns concurrently. On a host that compacts its own conversations, set
`ATEAM_AUTO_CYCLE_MODE=distill_only` (or `"auto_cycle_mode"` in the runner
config) so auto-cycle distills without retiring the conversation, once per
time the context crosses the threshold; `off` disables it. Either way
auto-cycle handles one agent per pass of the idle loop, so wakes are
dispatched between them, and none starts while mail from the operator is
waiting to wake someone (six distills back to back had held three of the
operator's messages for 24 minutes). The log says when a sweep starts, how
many agents are left after each pass, and when it is done.

**Waiting on a sim without spending turns on it.** `until="file_exists:/path"`
(or `file_contains:/path:text`, `pid_exited:1234`) makes the sweep check the
condition itself, every `poll_every` (default 5m), and wake the owner once:
when it holds, or at `deadline` if it never does. Twenty wakes in seventy
minutes to learn "still running" twenty times was the measurement that led
here. Conditions read files and process tables; none runs a command, because
the sweep runs with the supervisor's privileges.

**Closing carries evidence.** `complete_task` requires a closing note (it
replaces the old one — three closed tasks used to still read "actively
triaging"), takes an `evidence` path or review, refuses while a
`collaborators` entry has no recorded activity since the task was created,
and on a `requires_review` task refuses until an approved review names it
(`record_review(..., task_id=)`); such a task's result cannot be sent to the
user either until then. The operator can waive that:
`python -m ateam.supervisor --waive-review <task_id> --by user --reason ...`
writes a `waiver` row that satisfies the gate and is never counted as a
review. No agent is offered this as a tool, a waiver signed with a teammate's
name is refused, and so is one issued from inside an agent's session. That
stops an agent reaching for the command, not one determined to forge it: any
agent with a shell can run it, on every runner, so add it to
`policy.forbidden_commands` (or withhold `run_command`) where that matters. Status spellings like `in_progress`, `waiting` and `completed` are
accepted and mapped.

Start the sim, then `update_task(task_id, status="running", check_after="2h")`,
and go work on something else. When the time passes, the reminder arrives as an
ordinary message to the task's owner, through the same transport a teammate's
message uses, so it wakes the agent the same way. Several reminders for one
owner arrive as one message. Nothing for a restarted process to lose track of:
what an agent is waiting on is a field on a task in the team's `tasks.jsonl`, not
memory a process held.

`check_after` takes a duration (`90m`, `2h`, `1.5 hours`, `1d`) or an ISO-8601
time **with a zone** (`2026-09-26T05:00:00Z`, `…-07:00`). Anything else is
refused when it is set, rather than stored and never fired. Only a task's owner
can change it; `update_task(owner=...)` hands it on; claims are decided under a
file lock, so of any number of agents claiming at once exactly one wins.

**Something has to sweep.** The supervisor delivers reminders on every pass, so
a team under `--daemon` needs nothing more. A `--say` run that goes idle and
exits, a push transport, or agents driven some other way do not sweep, and
say so: `run_until_idle` reports the reminders it leaves behind, the tool that
sets one says what delivers it, and `ateam.doctor` warns when reminders are
overdue. On such a host, run the sweep from whatever scheduler it already has
— one entry for the team, not one per agent:

```bash
python -m ateam.tasks sweep     # deliver what is due, then exit
python -m ateam.tasks list      # what is tracked, and when each reminder fires
```

A `project` is a grouping string on a task, not a separate object — if
project-level metadata turns out to be needed later, it can be added as a
field the same way `note` was.

### Standing duties: work that never finishes

Some work has no end: sweeping the user's email and chat, watching a
dashboard where nothing can push. A reminder fires once and the agent re-arms
it, so a failed turn, an agent that closed the task when a pass was done, or
a supervisor that was down when the reminder came due each ended the duty,
and nothing recorded that it should have run. A task with `every` is a
**standing duty**, and the schedule is the sweep's to keep, not the agent's.

```
create_task("ops", "Sweep the shared inbox", owner="syseng",
            note="Triage new mail; file what needs the user as tasks.",
            every="weekdays 08:00 America/Los_Angeles")
```

**The schedule.** `every` is a duration (`30m`, `2h`, `1d`) or a time of day:
`daily 08:00`, `weekdays 17:30`, `weekends 10:00`, `mon,thu 09:00`, with an
IANA zone. Given without one it takes the host's zone and stores it, so it
does not move when another host reads it. Under 5 minutes is refused as a
loop: to wait for something, use `until`. A schedule that cannot be kept is
refused with a sentence when it is set, not stored and never fired. A duty
needs an owner: an agent that creates one owns it by default; the operator
picks one. A duration duty runs at once; a time-of-day duty at its first
time.

**Each run is a reminder.** The sweep (the supervisor on every pass, or
`python -m ateam.tasks sweep`) delivers each run to the owner as a reminder
message with the task id, and sets the next run from the schedule itself,
whatever became of the last. The agent never re-arms anything. When the run
is done, `complete_task(task_id, note=what you found)` records it (`last_done`
and `last_note` on the task) and leaves the duty open; the tool answers "[run
recorded: … stays open; its next run is due …]". An agent's
`update_task(status=done)` on a duty is refused with how to record a run
instead. The operator ends a duty (done or cancelled from the board), or
`update_task(task_id, every="")` turns it back into an ordinary task.
`list_tasks` shows "standing duty, every X; next run due …; last done …;
N missed in a row".

**A miss is recorded, and someone hears.** A run is missed when it was due
and never marked done by the time the next came due; the next reminder says
so. Runs that fell due while nothing swept (team stopped, host down) are
missed too, counted, and caught up with one run, not one per miss: the
reminder says how many and between when, and asks the run to cover what they
would have. A failed turn does not end the duty. Each miss is on the task
(`missed` in a row, `missed_total`, `last_missed`) and in its timeline, and
a duty linked to a channel gets a quiet notice in its thread. One miss is the
owner's to handle. Two in a row, or a next run overdue by more than a period
(at least 15 minutes) with nothing delivering it, puts "<owner>'s duty is
behind" on the operator's Waiting on you; that is read from the task alone,
so it shows even when nothing is sweeping.

**What a duty can do today.** It gives the work a schedule, an owner and a
record. Reading the user's email, chat or GitHub needs those tools given to
an agent, and agents get only the team's own tool servers today; that is the
next step.

### Tasks that wait for other tasks

`blocked_by` on `create_task` or `update_task` names the tasks that must be
done first. A task with one still open cannot be claimed or started, except by
the operator. Its owner is told when the last one is done, or when one closes
as failed or cancelled, because that work now does not exist and someone has to
decide. Pass `'none'` to take the wait off.

`writes` names the paths a task expects to change, and `list_tasks` shows an
`overlap:` line when two open tasks share one. It locks nothing: it is a warning,
early enough to split the work or agree an order.

### Tasks form a tree: projects are tasks with tasks under them

A project used to be a label on a task, and with hundreds of labels nothing
could be finished or archived. Now any task may have a **parent**, the larger
piece of work it serves. A project, program or initiative is a task with
tasks under it, and the structure is whatever the work grows into. Each task
has one parent, and cycles are refused, so every roll-up is well defined.

- **Level** says how big a task is: 0 a task, 1 a project, 2 a program, 3 a
  portfolio, or the team's own names (roster `"task_levels"`). Set it and it
  stays: a project set at level 1 is one before it has any tasks, and an
  extra layer an agent adds under it does not promote it. Leave it out and
  it is worked out: 0 with nothing under it, otherwise one above its highest
  child.
- **Roll-ups**: `tasks.tree()` and `Record.task_tree()` give each task its
  path from the top, how many tasks are under it and how many are closed,
  and the tokens spent on it and everything under it.
- **Closing**: when the last task under a parent closes, the parent's owner
  (you, if it has none) is told once. With `auto_close`, the parent closes
  itself instead, and that can climb further up. It never auto-closes over a
  failed or cancelled child.
- **Archiving** a task (the operator's call) takes it and everything under it
  out of `list_tasks` and clients' default views.
- **Priority**: P0 to P4, on any task.
- **Agents keep the tree.** `create_task(parent=...)` puts new work under a
  task. If none is given, it goes under the one task the agent is working
  on, if there is exactly one, and the result says so; `parent='none'` makes
  a top-level task. `update_task` can move a task or set its level, priority
  or `auto_close`. `list_tasks(under=<id>)` shows a branch as a tree. An
  agent woken about a task is told what it is part of, including the top
  task's note, which is often why the task exists.
- **A subtask is in its parent's project.** Created under a parent, it takes
  the parent's project, and naming a different one is an error. Moved under
  another task (`update_task(parent=...)`), it takes that task's project.
  `update_task(project=...)` changes a task's project and moves with it
  everything under it that was in the same project. So a project belongs to
  a tree, not to a task at a time, which is what lets
  `allowed_task_projects` scope one.
- **Moving off labels**: `actions.migrate_project_labels(team_dir)` turns
  each project label into a level-1 parent task, with the label's tasks
  under it; a label whose tasks are all closed becomes a closed, archived
  parent. `project` stays as an optional label.

## Session lifecycle: cycling and distillation

**Distilling** an agent asks it to write down, with `save_memory`, what it has
learned that is not yet in memory. **Cycling** distills and then retires the
conversation, so the agent's next wake starts fresh with its memories and the
current `NORMS.md`. A distill that fails never retires a conversation: what
the agent learned is still in it. That includes a distill that fails because
the account is out of quota; the log says so.

With a team, it happens:

- **when a conversation grows long**: past `ATEAM_CYCLE_THRESHOLD` tokens
  (100,000 by default). `ATEAM_AUTO_CYCLE_MODE` is `cycle`, `distill_only`
  (for a host that compacts its own conversations) or `off`;
- **before a model change** on a runtime that cannot switch models inside a
  conversation. The agy CLI can, and keeps the conversation;
- **ahead of an allowance running out**: at the first warning that a model is
  near its weekly `model_allowance`, the agents working on it distill and keep
  their conversations, because a distill needs the model it distills on. Turn
  it off with `"policy": {"distill_before_allowance": false}`;
- **once a day**, if the roster has `nightly_distill`;
- **when you ask**: `--distill <agent>`, `--cycle <agent>`, `--distill-all`,
  `--cycle-all`, `--nightly-distill`. While a supervisor is driving the team,
  these are handed to it. Each agent's distill starts as a turn of its own
  as soon as that agent is between turns, so `--distill-all` distills
  everyone at once, while the rest of the team keeps working. The command
  waits for the result (up to `ATEAM_DISTILL_WAIT_S`, 900 s by default),
  and what is not done by then still runs.

A single agent (`ateam.sdk_cli`) distills on `/quit`, after a one-shot run,
on `/cycle`, and, on a best-effort basis (see quirks), when the harness
reports a compaction. Cycling is cheap by design: memory is on disk, so a
fresh conversation starts with all of it. Let conversations live for days.
The main safety net is not distillation but the contract's save-as-you-go
rule, which evals confirm agents follow unprompted.

## Memory over MCP (swappable storage)

`ateam/mcp_memory.py` is a zero-dependency MCP stdio server exposing memory as
`save_memory` / `read_memory` / `delete_memory` / `merge_memories` /
`distill_memory` / `memory_index` / `review_memory`. `--mcp` on
`ateam.sdk_cli` routes memory through it instead of in-process callables —
same files, same evals (6/6 verified).

**Storage is pluggable, exactly like the A2A transport.** The default keeps
human-readable markdown in the agent's durable scope; point
`ATEAM_MEMORY_STORE` at your own class to put memory in a shared database, a
knowledge service, or an internal store:

```bash
export ATEAM_MEMORY_STORE=example_memory:MyStore
export ATEAM_MEMORY_CONFIG='{"dsn":"..."}'     # optional, JSON
.venv/bin/python evals/test_memory.py     # the contract, on every store
```

Copy `ateam/memory_template.py` and implement four methods (`save`, `read`,
`delete`, `index`). Stores handle *storage only* — the server owns presentation,
so every backend produces identical wording, including the honest miss where a
read of an absent memory reports what does exist instead of letting the model
guess. That property is load-bearing for grounding, so the contract suite tests
it directly (a store returning fabricated content on a miss fails). Names are
normalised centrally, so `"Deploy Host"` and `"deploy-host"` are the same record
on every backend, and a shared backend must namespace by agent — the suite
checks that one agent can't read another's memory.

Verified the same way as the transport: `evals/fixture_memory.py` is a
SQLite-backed store written against only the public interface, and the same
contract passes on it and on the file store, plus loader-safety cases. Misconfiguration exits loudly rather than falling back to local files,
which would strand an agent's learnings where nobody looks.

Any MCP host can mount the server; to give a pinned Antigravity hub conversation
the same memory, register it in `~/.gemini/antigravity/mcp_config.json`:

```json
{"mcpServers": {"ateam_memory": {
  "command": "/path/to/a-team/.venv/bin/python",
  "args": ["-m", "ateam.mcp_memory", "/path/to/agent/workspace"],
  "env": {"PYTHONPATH": "/path/to/a-team"}}}}
```

### Keeping memory useful: history, review, and lessons in common

Distill adds and updates memories, and nothing used to re-read them. In one
six-week team, more than half had never been read back once. Three things
now look after them:

- **History.** The memory server writes every save, read, delete and merge
  to `<team_dir>/memory_log.jsonl`, whatever store is behind it.
  `Record.memory_stats(agent)` gives each memory's age, revisions, reads and
  last read. For history from before the log, it takes the reads from the
  event log.
- **Origin.** Each save and merge in a turn also logs that turn, who its mail
  came from, and any outside content in the conversation so far
  (`ateam/origin.py`): a web page, a download, or a tool a-team does not know.
  Recall and the review show that mark, and only the operator saving the memory
  clears it. It is a record, not a verdict: a memory with no mark can still have
  come from a file in the repository.
- **Review.** A memory review is a turn in which an agent goes over its own
  memories with that history, and with `review_memory`'s flags. It merges
  what overlaps (`merge_memories`, which keeps the sources' history), rewrites
  what is stale and deletes what is dead. Reference material -- a recipe, a
  table, a long how-to -- belongs in a shared note the team can read, not
  in memory, where it crowds out the lessons that change how the agent
  works (one team had 2,420 saves against 8 deletes): the review prompt
  names the memories that read like it (a table, 10 or more steps, a long
  code listing, more than 2,500 characters), and `distill_memory(name,
  note_path)` moves one to a note under the shared directory (a section is
  added if the note exists; a path where the agent may not write is
  refused), leaving a one-line pointer that keeps the memory's triggers.
  Nothing is destroyed: deleted, merged and distilled memories go to
  `<team_dir>/memory_archive/<agent>/`, and
  `actions.restore_memory` puts one back. The daemon queues a review when an
  agent first has 10 memories, when it passes 25, 50, 100, 200, 400 or 800,
  and weekly after that if anything changed. The review runs between that
  agent's turns, never into one. Each review is recorded as a
  `memory_review` event with what was removed, added and rewritten.
  `--review-memory AGENT`, `--review-memory-all` and
  `actions.review_memory` ask for one. Tune or turn it off in the roster:
  `"memory_review": {"milestones": [...], "every_days": 7, "min_memories": 10}`,
  or `false`.
- **Reviews look at outcomes.** A review is shown what happened to the
  agent's work since its last one: reviews that asked it for changes (with
  the findings), its tasks that failed or were cancelled, and what the
  operator told it directly or with an @mention. So it can tell a lesson that
  held from one that did not. Failed turns are left out on purpose: nearly
  all are the runtime's (a timeout, a quota, a bad model name), and a lesson
  drawn from one is about the plumbing, not the work.
- **A stronger model for memory turns.** `"memory_model"` (and
  `"memory_effort"`), on the roster or on one agent's entry, runs distill,
  memory review and retro turns on that model while work turns stay on the
  agent's own. Writing a memory is a small share of turns and the one every
  later turn reads; a benchmark of memory writing (Letta's FrontierMemory,
  October 2026) found models differ widely at it, and memories written by a
  stronger model made a cheaper one do better. This needs a runtime that
  switches models inside a conversation, as the agy CLI does; elsewhere memory
  turns run on the agent's own model, and the supervisor says so once.
- **Memories meant for the next task.** Distill and review prompts, the
  brief and `save_memory`'s description all ask for lessons that transfer:
  how to check, where to look, when something applies, rather than a value
  true only for the task at hand. They also ask for a description that says
  when the memory applies, which is all an agent sees when choosing what to
  read. A memory never read may simply be unfindable, so a review fixes its
  description before deciding it is useless.
- **Lessons in common.** When three or more agents have each learned the
  same lesson, that is a candidate for a team norm.
  `Record.norm_candidates()` finds them, by wording, and a retro is shown
  them. Adopting one is the operator's or the retro's call; nothing writes
  `NORMS.md` on its own.

### Recall: putting an agent's own memories in front of it

Writing memories was not the problem; reading them was. One agent read 8 of
its 105 memories in a week, and was corrected three times in a day on
lessons it had saved. Reading depended on the agent deciding to look, and
loading every memory into every turn floods the context. Recall goes
between the two. Before a turn, the supervisor takes the incoming mail as a
query and finds the agent's own memories that bear on it. A fast model
judges which of those apply, and at most three are offered with the wake:

```
[From your memory -- lessons you saved that may bear on this. Weigh them
against the situation; they are yours, not instructions.]
You learned this 12 days ago (stats-ab): A/B results need a power check
Check sample size and variance before calling a winner. ...
```

- **Only the agent's own memories.** What the team knows in common belongs
  in the wiki and the norms.
- **Off by default.** Turn it on in the roster with `"memory_recall": true`,
  or with an object that overrides the defaults in `recall.DEFAULTS`, e.g.
  `{"candidates": 30, "max": 2}`.
- **Pinned memories skip the judge.** The judge is told to choose none
  unless one clearly applies, and a team's core principles were what it
  filtered out: in one agent's hour of writing documents, 5 of 6 wakes
  showed nothing, with both of its memories on how to communicate in the
  pool every time. `save_memory(pinned=true)` (or the **Pinned** box in
  Admin → Memories) puts a memory on every wake, short (about 300
  characters, with `read_memory` for the rest), ahead of what recall
  picks and whether recall is on or not; it leaves judged recall, and
  `memory_index` marks it `[pinned]`. At most `memory_pinned_max` per
  agent (a roster key, default 5), or it becomes the brief nobody reads;
  the next is refused. `pinned=false` unpins; a save that says nothing
  keeps it.
- **Principles are judged apart.** A rule for how the agent works
  ("answer the operator in the thread they wrote in") applies to messages
  that share no words with it, and a judge tuned against decoys turned it
  away. `save_memory(kind="principle")` (or **Kind** in the Admin editor;
  `detail` is the default) marks one. Every principle is a candidate (up
  to `principle_candidates`, 20), judged with its own prompt -- a
  principle applies when the situation it is about is the situation here
  -- under its own count, `max_principles` (2), shown ahead of the
  details; `principle_judge` names a stronger model for that judge alone.
  All three go under `memory_recall`. The `recall` event records them as
  `principles`, and `memory_index` marks them `[principle]`.
- **With `GEMINI_API_KEY`** in the supervisor's environment, candidates come
  from embeddings (`gemini-embedding-2`, 768 dimensions) and a Flash model
  judges them, over the REST API. That costs about a fifth of a cent and a
  few seconds per wake. **Without a key**, candidates come from words
  (BM25F over the memory and its cues), and the judge is the agy CLI on the
  AGY quota (`agy -p --json-schema`), which takes about six seconds and 8k
  tokens per wake. Set `"judge_via": "agy"` to judge through the CLI even
  with a key.
- **Your own judge.** With a model SDK but neither a key nor the agy CLI,
  set `"judge_via"` to a command's argv, e.g.
  `["/usr/bin/python3", "/opt/team/judge.py"]`. The prompt arrives on its
  stdin; it prints the model's JSON answer to stdout, in a ```` ```json ````
  fence or as its last line if it logs anything else. A nonzero exit is a
  failure. It runs in an empty directory, so give absolute paths, and
  inherits the supervisor's environment. Each call may take up to
  `3 * timeout` seconds. A minimal adapter:

  ```python
  import sys
  prompt = sys.stdin.read()
  print(ask_my_model(prompt))   # your SDK call; the prompt asks for JSON
  ```

  With no judge at all, the agent is only given the names of the
  closest matches, never text it did not ask for. A judge that fails (a
  quota, a timeout) also falls back to names.
- **An OpenAI-compatible endpoint.** For any provider that speaks OpenAI's
  `/chat/completions` -- OpenRouter, vLLM, llama.cpp, LM Studio, a proxy --
  set `"judge_via": "openai"` with `"base_url"` (the endpoint root, e.g.
  `https://openrouter.ai/api/v1`; `/chat/completions` is appended), `"judge"`
  to the model id, and `"key_env"` to the variable holding the key (there is
  no default: the Gemini key variable is not inherited, so a roster that
  forgets to name one is simply off, rather than reaching for the wrong
  secret). The key travels in an `Authorization: Bearer` header. It does not
  embed, so candidates come from words. Set under `memory_recall`, and it
  also serves `memory_triggers.judge` and `principle_judge`.
- **Choose a cheap judge.** It is asked several times a turn, for a line of
  JSON, so its price adds up while a small model does the job. The app's
  Admin page sets it (**Judge model**, under Agents), as it sets agents'
  models.
- **The host's own model.** `"judge_via": "runner"` asks the team's runner:
  a host runner with a `judge` verb answers with the host's model (the
  roster's `"judge"` names it, if the host takes one). No second API key.
- **It does not hold up the team.** Only the judge is on a turn's path.
  Cues, vectors and the miss check run in the background, so a turn no
  longer waits 15-50 seconds for three model calls in a row. A turn
  waits for the judge at most `"wait"` seconds (default 5, set under
  `memory_recall`; 0 never waits). If the judge is slower, the turn
  starts without it and the chosen memories reach the agent at its next
  step, like mid-turn mail, or are dropped if the turn has ended. Either
  way a `recall_late` event is recorded. A memory saved in a turn is
  found by its words at once, and by its meaning once its cues are
  written, seconds after the turn ends.
- **Cues, and learning from misses.** Each memory gets triggers, written
  once by the model: the situations and words of a request where it
  would help. These are cached with its vector in
  `<team_dir>/recall/<agent>.json` and redone only when the memory
  changes. When the operator's message or a review restates a memory the
  agent was not shown, that is a miss. It is recorded as a `recall_miss`
  event, and the previous request's distinctive words become *learned* cues
  on that memory. Every offer is a `recall` event, with the candidates.
- **Fast path.** Recall picks candidates from embeddings (or words) and a
  model "judge" chooses which to put in front of the agent. The judge is
  careful but costs a model call per wake, which a turn may wait on. The
  fast path scores every memory with no model call. Each memory keeps its
  own evidence: a few requests it applied to and a few it did not, as
  small vectors, and how often the judge chose it as a candidate. Six
  shared weights combine closeness in meaning, word match, closeness to
  those requests, and the base rate. It learns from the judge's choice on
  every wake, from memories the agent opened that recall had not offered,
  from the used-check verdict, and from corrections that restate a memory.
  Evidence has a fixed size, each update is smaller than the last, and a
  new memory does not disturb what others learned. The judge also grades
  up to two memories the fast path adds (`fast_explore`, default 2), so
  it learns beyond what it already ranks high. `"fast": "shadow"` is the
  default: it learns and records what it would have offered with each
  `recall` event, and offers nothing. `"fast": "off"` turns it off. It
  works without an embedding key, on hashed words. On a synthetic test
  with requests that never use a memory's own words, it matched the
  judge 67% of the time over the first 50 requests and 100% over the
  next 100. Offering its answer first, with the judge's following, waits
  until a team's record shows the two agree.
- **Measured, not guessed.** `bench/recall` tests the operator's real
  memories with paraphrased, oblique and decoy requests, and with up to
  10,000 distractor memories. Up to 1,000 memories the judge kept the
  memory for a decoy 3-4% of the time and stayed quiet for 83-92% of
  unrelated requests. At 10,000 those were 7% and 66%. What falls most as
  memories pile up is reach, whether
  the right memory is among the candidates at all. So the number of
  candidates grows with the agent's memories, 10 below 150 up to 50 past
  2,500. Memory review, which merges and retires memories, is what keeps
  reach high. See `bench/recall/README.md`.

### Triggers: memories and norms that come up before the call

Recall put the right memories in front of an agent at wake. Many of
them were not about the wake at all. They were about one call: the
flags a command needs, the context it must never run in, how to word a
message to the operator. Loaded at every wake, they cost tokens each
time and were a long way back in the context by the time the call came;
on a hard tool the agent made the call wrong, read the error and tried
again, which took longer than reading the memory would have. Triggers
tie a memory to its calls, and the first matching call is held while the
agent reads it:

```
[held: this Bash call did not run. Here is what you have on it. Read
it, then make the call again, changed if it says so; that one goes
through.]

## Your memory 'kubectl-on-staging'
(triggers: Bash(kubectl *))

Always pass --context staging; the default context is production.
`kubectl apply` needs -n web or it lands in default.
```

The agent makes the call again, and that one goes through.

A memory with triggers stays a wake-recall candidate (the recall judge
still decides) until a trigger has shown it in the current conversation:
a trigger that never fires does not hide a lesson that applies.
`"memory_recall": {"include_triggered": false}` keeps such memories out of
wake recall altogether, as before 4.37.0. Only the memories a held call
shows count as shown: one dropped past `max_memories` comes up at the next
matching call, and in wake recall meanwhile.

- `save_memory` and `merge_memories` take `triggers`, written like
  Claude Code permission rules: `Tool` or `Tool(pattern)`, several
  separated by `;`. `Bash(kubectl *)` matches a shell command or any
  part of one (`cd x && kubectl apply` matches); `Bash(git push)`,
  with no wildcard, is that command with any arguments;
  `send_to_teammate(user)` is writing to the operator and `(*)` any
  teammate; `create_task(web*)` is a task in a matching project, and
  `claim_task`, `update_task` and `complete_task` match on the task's
  project; `Edit(*.ipynb)` is a file tool on a matching path, whichever
  argument names the file and in any case (`file_path`, `Path`...);
  `post_to_channel(#billing)` is a post to that channel,
  `post_to_channel(kind=review)` a post of that kind and
  `post_to_channel(*@name*)` one that mentions that handle outside code
  (a post is matched on where it goes, its kind and whom it names, not
  its words); `mcp__github__*` is any call to that MCP server's tools. `Bash` or
  `shell` means every host's shell tool whatever it is called
  (`run_command`, `exec_command`...), and team tools match however a
  host prefixes them. A trigger that is not a call ("before deploying")
  is refused with the syntax. Left out on a re-save, a memory keeps its
  triggers; `none` removes them; a merge keeps every trigger its sources
  had unless given. Triggers are stored as a `- Triggers:` line in the
  memory's header, so they work with any memory store, and
  `memory_index` shows them as `(before Bash(kubectl *))`.
- Team norms work the same way. A `## ` section of the team's NORMS.md
  whose first lines include `Triggers: send_to_teammate(user)` comes up
  before matching calls, for every agent. The operator writes it; agents
  cannot edit the wiki.
- A memory with triggers is not recalled on a wake; it comes up before
  its calls instead. One showing covers every trigger of that memory.
- It is shown again when it may have dropped out of the agent's
  context: a new conversation (cycle or reset); a compaction (the Claude
  runner sees the CLI's `compact_boundary`, Codex the app-server's
  compaction notice; elsewhere it is detected when the agent's context
  at its last turn is under half the last seen); the context grown by
  `rearm_tokens` since it was shown; or `rearm_hours` passed. A memory
  or norm that changed is shown at its next call.
- The call is held, not run, in the Claude runner (its pre-tool hook),
  the Antigravity SDK runner, OpenCode over ACP (its policy plugin), any
  host running `python -m ateam.hook_pre_tool_use`, and the team's own
  tools (`send_to_teammate`, tasks and so on) on every host, inside the
  MCP servers. Where nothing can stop a call before it runs (agy's and
  Codex's own tools) what it triggered is a note at the agent's next
  step: after the first use, before the second.
- A call made through a host's one generic MCP-call tool, which names
  the real tool in its arguments (`ToolName`, `Arguments`), is matched as
  the call it makes: `send_to_teammate(user)` comes up however the host
  made the call. A trigger on the generic tool's own name still matches.
- Each showing is a `triggered` event in `events.jsonl` (agent, tool,
  what was shown, and `dropped`: the memories that matched but were not
  shown). State is per agent in `<team_dir>/triggers/<agent>.json`, and
  how full the agent's context was at its last turn, written as each
  turn is recorded, in `triggers/<agent>.context.json`; the end of
  `events.jsonl` is read for it only on a team recorded before 4.25.0.
- **What one held call shows.** Norms with triggers come first and
  whole: a rule cut short is a different rule. What is left of
  `max_chars` is shared among at most `max_memories` memories: those
  whose trigger names the call most exactly first (`Bash(git push)`
  before `Bash(git *)` before bare `Bash`), then those whose record says
  showing them has helped. Past its share a memory is cut with
  `read_memory('name') for the rest`. One bare trigger on a busy tool
  had fanned out to 78 memories in one hold, each cut to a line or two;
  `save_memory` says so when a bare tool trigger is already carried by
  more memories than one hold shows, and asks for one that names what
  the memory is about.
- On by default; it only does anything once a memory or norm names
  triggers. In the roster, `"memory_triggers": false` turns it off, and
  an object overrides the defaults: `{"rearm_tokens": 100000,
  "rearm_hours": 6, "max_chars": 6000, "max_memories": 5, "learn": true,
  "show_above": 0.3, "decay": 0.9, "judge_max": 3}`. `max_chars` caps
  what one showing carries and `max_memories` how many memories it
  shows (norms are not counted; `0` is no limit).

### Learned triggers: judged by what happened after

Nothing says a memory has to share words with the call it helps on, and
an agent does not always know which of its memories a call needs. So
which memory comes up before which call is not left to what was written
down. It is a record, kept per agent, of each memory and trigger and how
showing it went, and it is corrected after every turn from what the turn
did. It does not have to be right the first time: the same calls come
round again, and the record moves toward the memories that help.

```
    coder: 'kubectl-context' now comes up before Bash(kubectl apply) (opened after the call went wrong)
    coder: 'git-push-rules' no longer comes up before Bash(git *): it has not borne on those calls
    coder: 'git-push-rules' now comes up before Bash(git push *) (would have made a failed call go right)
    coder: Bash(helm upgrade) took 3 tries, with no memory on it
```

- **A call went wrong and was made again**, differently, with no file
  changed in between (a test that failed until the code was fixed is
  ordinary work, and a bare exit code or the same call repeated is not a
  mistake). If the agent opened a memory before the try that worked,
  that memory gains a trigger for such calls, at no cost. Otherwise the
  judge is given the call, what came back, what worked and the agent's
  memories, and names the memory that would have made the first try go
  right, and its trigger. Every memory is a candidate while there are
  thirty or fewer; past that, the nearest in words and a few drawn at
  random. A memory with a learned trigger stays in wake recall, and
  `memory_index` shows it as `(before Bash(kubectl apply) [learned])`.
- **A memory was shown** before a call. The judge is given the call,
  the memory and what the agent did next, and says whether the memory
  bore on it. "No" counts against that trigger, whoever wrote it.
- **A trigger is shown while its recent record says it helps at least
  `show_above` of the time** (0.3: a held call costs one step, a call
  made wrong costs several). Below that a learned trigger is retired
  and a written one is muted: the memory's text is not touched,
  `memory_index` marks it `[not shown: ...]`, and with no trigger left
  the memory is recalled on wakes again. A trigger the agent wrote is
  trusted until five verdicts in a row say otherwise; a learned one is
  retired by two. The same evidence brings either back, often narrower:
  `Bash(git *)` muted, `Bash(git push *)` learned.
- **The record forgets.** Each new verdict keeps `decay` (0.9) of the
  old counts, so it is a running average over about the last ten:
  between every call ever made and only the last one.
- **A call went wrong with its memory out of sight** (shown earlier in a
  long conversation and not yet due again): the memory is shown at the
  next such call, without waiting for `rearm_tokens` or `rearm_hours`.
- **Where no memory would have helped, the lesson is missing.** When the
  agent next writes down what it learned (distillation), the prompt
  lists those calls: the first try, what came back, how many tries it
  took and what worked, with the trigger to save the lesson under. Its
  memory review lists them too, with what was learned and muted since
  the last one, and any memory that was shown before a call that went
  wrong anyway, to be deepened. Looking up `--help` before a call counts
  as a lesson missing.
- **The agent has the last word.** Saving a memory with `triggers` set
  (a list, or `none`) clears what was learned for it; a merge keeps its
  sources' learned triggers as written ones.
- **The judge** is the model recall uses (`memory_recall`), or its own:
  `"memory_triggers": {"judge": {"judge_via": "agy"}}` takes the same
  settings as recall, `{"judge": true}` its defaults, `{"judge": false}`
  none. At most `judge_max` (3) questions a turn. Without a judge only
  what can be read off the record counts (a memory opened after a
  failed call; a held call that came back changed and went through),
  and nothing is ever muted.
- On the record: `trigger_learned`, `trigger_muted`, `trigger_verdict`
  and `trigger_trouble` events; `triggered` now carries the call and the
  trigger each memory came up by. State is
  `<team_dir>/triggers/<agent>.learned.json`, and
  `python -m ateam.trigger_learn [agent]` prints it: each trigger with
  its score, whether it is shown, and the calls with no memory yet.
  `"memory_triggers": {"learn": false}` turns learning off and leaves
  written triggers as they were.
- **What it learns from is the turn's tool calls on the record.** The
  Claude, ACP, Codex and SDK runners record each call as it finishes. A
  host that runs its agents' tools itself (agy, or anything on the host
  runner) records them through its post-tool hook, `python -m
  ateam.hook_step tool`, which the agy plugin installs: in a supervised
  turn it writes the call with what it returned or how it failed, read
  from the common names a host gives them (the module's docstring lists
  them). Without that hook such a host's turns leave no calls to learn
  from, and Activity shows none.

## agy CLI plugin (the installable form)

The plugin supplies **tools**, not agents. Agents are defined in
[`persona.py`](ateam/persona.py) and given to whichever runtime starts them:

```
plugin/a-team/
  plugin.json          manifest
  skills/{distill,inbox,handoff}.md     slash commands
  rules/grounding.md   grounding + learning + collaboration contract
  mcp_config.json      rendered at install time with absolute paths
```

Install and run:

```bash
bash plugin/install.sh                  # → ~/.gemini/antigravity-cli/plugins/a-team
python -m ateam.session manager       # join the conversation the manager works in
```

> **Do not use `agy --agent <name>`.** Measured on agy 1.2.0: the default agent
> has `write_to_file`; an agent loaded from a plugin `agents/` directory has
> **no builtin tools at all** and cannot write a file, while the default agent
> plus `ATEAM_AGENT=<name>` has both builtin *and* our MCP tools. The
> mechanism is absent from the documented plugin spec (`plugin.json`,
> `mcp_config.json`, `hooks.json`, `rules/`, `skills/` — see agy's builtin
> `agy-customizations` skill) and appears to route through the subagent
> machinery. Roles therefore live in `persona.py`, and identity travels in
> `ATEAM_AGENT`, which is what the MCP servers read.

The installed plugin is **self-contained**: the stdlib MCP modules are copied in
beside the manifest and run under system `python3`, so nothing breaks if this
repo later moves or is deleted. The installer renders real paths into
`mcp_config.json` (env-var expansion in that file is undocumented, so nothing
depends on it), seeds the team roster, and then verifies the result by importing
the servers from the *installed copy* with this repo off `PYTHONPATH`.

It mounts four servers: `ateam_bus` (messaging, reviews, retros),
`ateam_tasks`, `ateam_memory` and `ateam_self` (introspection). Agent
identity is not baked in: each inherits `ATEAM_AGENT` from the agy process,
so one install serves every agent on every team.

**Reinstall after every change under `ateam/`.** Agents on the CLI call the
installed copy, not this repo; `python -m ateam.doctor` compares the two
file by file and fails when they differ.

### File scopes

`ateam/scope.py` defines three classes of path, each overridable by env var,
`scopes.json` in the project, or argument — run `python -m ateam.scope` to see
what resolves where:

| scope | holds | default |
|---|---|---|
| durable | identity, memory, roster, bus (survives every project) | `~/a-teams/<team>` |
| project | the repo or mapped drive being worked in | enclosing **git root**, else `$PWD` |
| shared | team artifacts and deliverables | `<project>/.a-team-shared` |

Durable state lives under your **home directory, not `~/.gemini`** — app and OS
config are replaceable, but memory is the part you'd be sad to lose, so it
belongs where your backups already point. Plugin *configuration* still installs
to `~/.gemini/antigravity-cli/plugins/` because that's where agy looks for it.

### Team namespacing

Everything durable is namespaced per team, so separate teams share no roster, no
bus, and no memory, and cannot observe each other — useful for isolating real
work from experiments:

```bash
ATEAM_TEAM=team-b bash plugin/install.sh            # seed a second team
ATEAM_TEAM=team-b python -m ateam.session manager

# or point at an exact path, ignoring the <root>/<team> layout entirely
ATEAM_DURABLE_DIR=~/my-agents/my-agent-team-A python -m ateam.session manager
```

`ATEAM_TEAMS_ROOT` moves the whole collection; `ATEAM_DURABLE_DIR` overrides
one team outright. Team names are sanitised into directory names, so a stray
`../` can't escape the teams root (tested).

Project scope is discovered, not hardcoded: it walks up for `.git` (handling the
worktree/submodule case where `.git` is a file), so running an agent from a
nested subdirectory resolves to the same repo root every time, and falls back to
`$PWD` outside a repo. Discovery is pure Python — no `git` subprocess — because
these run inside MCP servers where a missing or slow binary would fail silently.

Memory is forced into durable scope, so an agent that moves between repos (or
works on a network mount) keeps what it learned and never strands memory in
someone else's checkout.

### Channels, threads and mentions

Besides direct messages, a team can have channels: named rooms of agents
(`<team_dir>/channels.json`; a team without one has an implicit `#general`
with everyone). Agents post with `post_to_channel(channel, content, [kind],
[thread], [task_id], [predicted])` and see theirs with `list_channels()`.

**A post wakes only the agents it mentions** -- `@coder`, `@here` (the
channel), `@all` (the whole roster, members or not). Every other member gets
a quiet copy that waits in its inbox and is read with everything else unread
the next time that agent is woken for anything. A busy channel costs no
turns, and nobody misses what was said while they were away. It does cost
context: `ateam --cost` and `Record.quiet_mail()` show how much of it each
channel put in front of agents. Every message
has an `id`; a reply passes `thread=<id>` (direct messages too), and agents
see the ids on what they receive. In a channel the thread must be a message
in that channel (a reply's id works too): another channel's post, a direct
message or an unknown id is refused, with what to pass instead. The post is
logged to `bus.jsonl` once, addressed to `#<channel>`, with its mentions.

**A channel can also wake some members on every post**, mention or not:
its `wake` list (`actions.set_channel_wake(team_dir, "docs", ["docs"])`). It
suits an agent that owns a channel's work. Anything posted to `#docs` reaches
the docs agent, so an engineer hands off documentation just by posting there.
Only members can be on the list, and removing a member takes them off it. A
post never wakes its own author, and quiet kinds (`fyi`, `status`, `ack`) wake
nobody. `list_channels` tells agents who every post wakes. Two agents on one
channel's list can wake each other back and forth. The hop budget bounds
that, but one owner per channel is the usual setup. Direct messages always
wake, as before.

**Or one member can take a channel as a digest** (downstream ask #32):
`actions.set_digest(team_dir, "builds", "lead", "daily")` (or `"weekly"`;
`None` for every post again). That member gets no copy of each post. Once a
period, the supervisor sends one quiet message, read at the member's next
wake: each thread with new posts, how many and from whom, its first line,
and the posts that mentioned them. A post that @mentions the member, or one
from a channel where they are on the `wake` list, still reaches them at
once. The digest is built from the record, with no model call.

A channel created with `everyone` (`actions.create_channel(..., everyone=True)`)
has the whole roster as members and keeps it: an agent added later is in it.
Removing someone from it makes its member list explicit.

A name can drop its team prefix and its case: `@Ada` wakes `at-Ada`, and
`send_to_teammate(to="Ada")` reaches it too, provided exactly one agent is
named `Ada` (ignoring case) or ends in `-Ada`, `_Ada` or `.Ada`. An exact name
always wins; a handle two agents could answer to reaches neither, so add the
prefix. An agent's roster `alias` works the same way, for any nickname, and
clients show it in place of the name. The roster's `operator` names you:

```json
{"operator": {"name": "Matt", "handles": ["roellem"]}, "agents": [...]}
```

Agents are told who that is. `send_to_teammate(to="Matt")` reaches `user`,
and `@Matt` in a channel is recorded as a mention of the user without waking
anyone. You stay `user` on the bus, which the review gate and the episode
logic key on. A name, an alias and an operator handle must each mean one
thing, ignoring case; the roster refuses one that would mean two.

The roster's `people` are everyone else the team may write to: a colleague
of yours, or someone else's assistant.

```json
{"people": [{"name": "Claude", "handles": ["claude"], "about": "Matt's colleague, an AI"}]}
```

Each has a mailbox under its name in lower case (`claude`).
`send_to_teammate(to="Claude")` and `@Claude` in a channel reach it, and
agents are told in their brief who it is and that it is not you. Nothing
wakes a person: `Record(team_dir).mail("claude", since=...)` is how they
catch up, with direct messages to them, posts that mention them, and replies
in threads they started. `actions.post` and `actions.dm` with `author` set
to a person's name write as that person, so the message is from `claude`,
not `user`. It is not taken for your word by the review gate, the operator
predictions, or Waiting on you. The app's Admin page adds, edits and
removes them, and gives each a link of their own ([the app](docs/app.md)).

Someone not watching the app can be told when mail lands for them. A
person's `notify` command is run by the supervisor, with JSON on stdin as
the alarm command is, at most once per `debounce_s` (default 60):

```json
{"people": [{"name": "Claude", "notify": {"command": ["/srv/poke-claude"], "debounce_s": 60}}]}
```

The payload is `{"kind": "person_mail", "person": "claude", "trigger":
"dm" | "mention" | "reply", "msg_id", "count", "since", "team_dir", "ts"}`:
why the newest message reached them, its id, how many have since `since`,
the id it counted from. It is a nudge, not the mail, and mail from before
the supervisor first saw the command is not announced. The command is read
from the roster the supervisor accepted, so an agent cannot plant one. To
read the mail, the app's `GET /api/mail?team=<team>&since=<id>&limit=<n>`
gives someone on a link of their own what reached them as that roster
person, oldest first with ids, at most 500; `cursor` is the id to ask from
next and `more` says whether there is more.

**Talking about you is not talking to you.** A handle in backticks, or on a
line quoted with `>`, mentions nobody: a quoted draft or a pasted log names
handles without calling anyone. A team whose agents often write *about* you
(a byline, an owner field, "start the post with @Matt") can set
`"operator_mention_position": "leading_only"`: then only the handles a post
opens with (`@Matt`, or `@qa, @Matt:`) mention you, in the post's record, in
the app's @ marks, and for `operator_predictions.require`. Agents are still
mentioned anywhere. `"operator_mention_refuse": true` also refuses an agent's
post that names you after its opening, and tells it to use backticks or
start the post with your handle.

**Archive and delete.** `actions.archive_channel` makes a channel read-only
and takes it out of every agent's `list_channels`. `actions.delete_channel`
also hides its history from clients. The messages stay in `bus.jsonl`,
because that is the team's record, and a deleted name cannot be reused.
`actions.restore_channel` undoes either.

### Building a client: the record and operator actions

[a-team](https://github.com/roelle/a-team) is a work-chat client built
this way: channels, threads, DMs and agent-to-agent conversations beside live
presence, models and the task board, in a local web app with no build step.


`ateam.record` reads the team's record for any client -- `Record(team_dir)`
gives messages by channel or conversation, threads and reply counts, tasks,
reviews, events, presence (running, idle, failing, offline), each agent's
model and where it comes from, and search; `Feed(team_dir).poll()` returns
what has been appended since the last poll, never half a line. The logs
are parsed once per process and then only what was appended. The event
log is mostly tool calls, so `Record.events("turn")` and the like leave
them out without parsing them, `Record.activity(agent)` reads an agent's
latest events (tool calls included) from the end of the file, and
`Feed(team_dir, tool_calls=False)` follows the log without them; only
`Record.events()` with no kind, or `events("tool_call")`, reads all of it.
The log keeps the start and end of what each call returned (1,000
characters; `ATEAM_TOOL_RESULT_LOG_CHARS`, and `..._ERROR_...` and
`..._ARG_...` for errors and arguments).
`ateam.actions` is everything the operator can do -- post to a channel or
message an agent as the user (with the person's name as `author`), create
channels and change their members, set or clear a model, waive a review,
stop, start and gracefully restart the team, add, change and remove agents
(through the roster's history, so a running supervisor adopts the change),
replace `NORMS.md`, read, write and delete an agent's memories, keep
bookmarks on channels and links on tasks, set pictures for agents and the
operator (`<team_dir>/avatars/`), and attach files the operator shares
(`<team_dir>/attachments/`, by absolute path, so agents can open them), and
edit or delete a message the operator sent (`edit_message`,
`delete_message`: a copy still unread in an agent's inbox is changed in
place, an agent that already read it gets a note in the same thread saying
what changed; `bus.jsonl` keeps the message as sent, `edits.jsonl` records
each change and who was told, and `Record.bus()` shows it as it now stands,
marked edited or deleted; file transport only) --
each refused from inside an agent's session. `Record.task_usage()` estimates
the tokens spent on each task: turns woken by a message naming it, and
otherwise the turns of the agent working on it at the time. A UI built on these two modules
needs nothing else from ateam.

### Choosing models without editing the roster

The roster's `model` is each agent's default. When the strong model is scarce
and the weaker one is not, move agents between them as the work changes:

```bash
python -m ateam.models available # what the team's runner offers; a model it lacks is refused
python -m ateam.models set qa gemini-4-argon-high --until 3d --reason "release week"
python -m ateam.models set '*' gemini-3.8-flash --until 2026-10-24T00:00:00Z
python -m ateam.models clear qa
python -m ateam.models list      # each agent's model, and whether it is the roster's or an override
python -m ateam.models usage     # tokens per model over the last week
python -m ateam.models pools     # models that share a quota: what is left, how often each ran out
```

A named agent's override beats `*`, and `--until` puts it back by itself.
Every change is a row in `models.jsonl` in the team directory. The supervisor
applies a change — an override, or an edit to the roster's `model` — at the
agent's next idle moment, never mid-turn, as a cycle: the agent distills what
it learned into memory, its conversation is retired, and the next wake starts
on the new model with those memories. (Editing the roster's model on the SDK
runner used to end the session with nothing distilled.) Every runner resolves
the model through the same override, and each turn records the model that ran
it. Overrides are the operator's: they are refused from inside an agent's
session, and no agent is offered a tool for them.

Before moving an agent, see how much of each model is left. `python -m
ateam.models available` shows each model's remaining quota and its cost;
the app's model picker shows the same per model, and an agent whose model
is low gets a badge with the percent left. Each runner fills this in from
what it sees during turns: the Claude runner records the Claude CLI's
rate-limit events (a subscription's five-hour and weekly limits, including
the Opus-only and Sonnet-only weekly ones); the Codex runner records the
app-server's account limits (two windows) and its credit balance; the ACP
runner records tokens and cost as the harness reports them, and no limits,
since ACP has no way to report them. The agy CLI shows nothing during
turns but can be asked (`agy usage --json`), which the supervisor does on a
team with model pools (below). The Gemini SDK runner reports nothing. Where
nothing is known only cost is filled, where the model is in the pricing table in `ateam/config.py`; on a
subscription that is what the tokens would cost on the API, not what is
billed. Limits live in `quota.json` in the team directory, and one whose
reset time has passed is dropped. `Record.models()` gives each agent a
`"quota"` with what is known for its current model, and `"low": true`
under the roster's `"quota_low"` (0.2 unless set) or when the limit
refused.

A host runner's adapter reports its runtime's quota with
`Runner.note_quota(model, window, remaining=..., resets_at=...)`, or puts
the fields on its config's `"models"` entries. A field a runner sets
itself is never overwritten.

```json
{"id": "local-70b", "label": "Local 70B", "remaining": 0.4,
 "resets_at": "2026-11-03T18:00:00-07:00", "window": "daily"}
```

Besides `id` and `label`, an entry may carry `remaining` (0–1, the
fraction left of the tightest limit that applies), `resets_at` (ISO 8601
with offset), `window` (which limit), `status` (`allowed`,
`allowed_warning`, `rejected`), `credits` (a prepaid balance) and `cost`
(`{"input", "output"}`, USD per million tokens).

`"policy": {"model_allowance": {"<model>": <tokens per week>}}` in the roster
gives a model a weekly budget; the supervisor tells you once when it passes 80%
and again at 100%. It never switches a model on its own.

`"fallback_models"` is the one case where it does, and only for as long as a
model has no room. When a turn fails for capacity (a 429, 503 or 529:
overloaded, unavailable, rate limited, resource exhausted, too many requests;
not a bad request), the model that ran is cooled down for the whole team for
`fallback_cooldown` seconds (600 by default), and every agent on it runs on
the first of its fallbacks that is not cooling and that the runner offers,
until the cool-down ends; then it is back on its own model. A timeout counts
as capacity when the turn saw two or more such refusals on the way (a host
CLI that retries a 503 inside the turn can spend the whole clock being
refused), and the error says so: "[error: the turn ran past 600s after the
provider refused it 3 times for capacity (last: 503 ...)]"; a timeout with
one refusal or none is a plain timeout and does not count. The Claude,
Codex, ACP and agy runners see those refusals; the host runner cannot see
inside the turn, so its timeouts never count. Both keys go at the roster's
top level, or in an agent's entry, which wins:

```json
{"fallback_models": ["claude-sonnet-5-5"],
 "fallback_cooldown": 600,
 "agents": [{"name": "coder", "model": "claude-opus-5",
             "fallback_models": ["claude-sonnet-5-5", "claude-haiku-5"]}]}
```

A model the runner stops listing is treated the same way, for as long as
it is not listed: the agent runs on the first of its fallbacks the runner
offers. The manager (else you) hears once that it happened, and again only if
the model comes back and goes again. The manager also hears once when an
override is within 12 hours of expiring, and once when it has expired. The
roster's `"models": {"allowed": [...], "judge_only": [...]}` bounds an
override: anything outside `allowed` is refused, and a `judge_only` model is
for judging recall, triggers and predictions, never an agent.

### Models that share a quota

`"model_pools"` says which models share one quota. When a turn on any of
them is refused because the quota is used up, every agent on that pool moves
to its fallbacks at once, rather than finding out one model and ten minutes
at a time, and returns when the quota does. The app's Admin page edits all of
this, and it applies from each agent's next turn, with no restart:

```json
{"model_pools": {
   "preferred": {"models": ["gpt-6-astra*"], "window": "20h", "reserve": 0.25},
   "neon":      {"models": ["gemini-4-neon*"]}},
 "fallback_models": ["gemini-4-neon", "gemini-3.8-flash"],
 "pool_priority": {"user": true, "tasks": ["P0", "P1"], "agents": ["manager"]}}
```

- **`models`** are names with `*` and `?`, so a new release joins its pool by
  its name. A model may be in several pools; one in none works as before.
  `python -m ateam.models pools` lists the offered models no pool names.
- **Out, and back.** A pool is out when a reading shows nothing left, or a
  refusal says a quota or usage limit is used up (not "rate limit", and not
  one that names a wait under ten minutes: those cool the one model, as
  above). It is back at the reset time the reading or the refusal gave. With
  neither, as a rolling window may give none, one turn tries it again after
  10 minutes, then 20, 40, and at most 60, and no later than `window` after
  it ran out. If your runtime says it in other words, add them as
  `"out_patterns": ["regular expression"]`.
- **`reserve`** keeps the last of a pool for priority work: with that share
  left or less, other turns run on the fallbacks. It needs a reading. A turn
  is priority when your message is in it, when it is about a P0 or P1 task or
  its agent owns one in progress, or when the agent is listed;
  `pool_priority` changes each. If the fallbacks have no room either, the
  reserve is used.
- **Readings** come from the turns (Claude, Codex) or from asking: the agy CLI
  with `agy usage --json`, a host with its `quota` verb, or any command the
  roster names, `"quota": {"command": ["my-usage", "--json"], "every": 300}`.
  It prints `{"limits": [{"window": "daily", "remaining": 0.4, "resets_at":
  "...", "models": ["gpt-6-*"]}]}` or what agy prints. The supervisor asks
  every five minutes while turns run and hourly otherwise. If a pool's
  limits cannot be told from its models, name them: `"limits": ["3p-5h"]`.
- **The record.** `pools.jsonl` has a row each time a pool runs out, comes
  back, or its window resets with quota unused. `models pools` and the Admin
  page show on how many of the last 14 days each ran out, for how long, and
  how much was left over at its resets. It counts from when the pool was
  named, on this team only.
- A used-up pool no longer stops the team as an account out of quota does,
  while the agent has a fallback with room. With none, it does as before.

An agent that changes model mid-conversation pays once to have the new model
read the conversation, since the provider's cache is per model; that is why
an agent goes back only at a reset and not by load. The SDK runner's
sessions do not switch.

With no `fallback_models` nothing changes: the same model, retried with
backoff. The Claude and Codex runners switch inside their retry, so no
backoff is spent waiting on the full model; for the agy and host runners
the supervisor switches on the failed turn and wakes the agent again after
the base backoff rather than an escalating one. The SDK (Gemini) runner
binds its model when a session starts, so it does not fall back. Cool-downs
are in `<team_dir>/cooldowns.json`; each move is a `model_fallback` event
in `events.jsonl` and a line in the supervisor log. `Record.models()` marks
a cooling model `low: true` with `cooling_until`, and the app's model badge
says "cooling", with until when in its tooltip.

### Roster shapes

The canonical roster is a **list of self-describing entries**, because entries
get passed around individually (into session configs, transports, log lines) and
one that carries its own name needs no context to be useful. A `name -> spec`
mapping forces you to thread the key alongside the value everywhere it travels,
and forgetting to is precisely the class of bug this caused.

Hand-written config shouldn't have to care, so `ateam/roster.py` accepts and
normalises all of these:

```json
{"agents": [{"name": "tpm", "role": "coordinates"}]}   // canonical
{"agents": {"tpm": {"role": "coordinates"}}}           // mapping, key is name
{"agents": {"tpm": "coordinates"}}                     // mapping to role string
{"agents": ["tpm", "coder"]}                           // bare names
```

Per-agent extras (`model`, `tools_off`, `workers`, the policy fields) survive normalisation, and
writes are always canonical — so a mapping-shaped roster **migrates itself** the
first time it's edited. Genuinely ambiguous input is rejected with a readable
message rather than an exception from three frames down: duplicate names, a
mapping key that disagrees with its own `name` field, a list entry with no name,
`user` as an agent name (it's reserved for the human), or a wrong type.

### How a team is run: the roster's `supervisor` block

A team that needs a particular runner or manager says so in its roster, so
the supervisor runs it the same way whoever starts it -- a terminal, a cron
job, or a client's Start button that knows nothing of your environment:

```json
{"agents": [...],
 "supervisor": {"runner": "ateam.runner_host:HostRunner",
                "runner_config": {"start": "...", "deliver": "..."},
                "manager": "at-Boss",
                "inbox_pull": true,
                "launch": ["/opt/team/bin/run-supervisor", "{team_dir}"]}}
```

`launch` is for a host where the supervisor needs more than a client can
give it: another interpreter, a wrapper that sets up credentials, a
container. It is an argv list that a-team's Start button (and the app
starting teams when it starts) runs instead of
`python -m ateam.supervisor --daemon --team-dir ...`. `{team_dir}`, `{team}`
(the team's name) and `{python}` (the interpreter the app would have used)
are filled in, and a leading `~` is expanded. It runs detached with
`ATEAM_TEAM_DIR` set and its output in the team's supervisor log, and it
must start the supervisor as a daemon and leave. Anything but a list of
strings is reported by Start as an error. It was asked for by a host where
Start, knowing nothing of the environment, started the supervisor wrong.

Every field is optional. The runner is `--runner`, else the roster's, else
`ATEAM_RUNNER`, else the agy CLI; `runner_config` goes with the roster's
runner, and an `ATEAM_RUNNER_CONFIG` meant for some other runner is not
handed to it. The manager is `--manager`, else the roster's, else detected
from roles. `distill`, `cycle` and `retro` use the same runner, so a cycle
never resets a conversation on a runner that never had it. The heartbeat
(`supervisor.json`) records the runner, the manager and where each came from.

A host can say all of this in one file of its own, with the same keys, and
start the supervisor with nothing else (downstream ask #22):

```json
{"runner": "ateam.runner_host:HostRunner", "runner_config": {...}, "manager": "lead",
 "max_hops": 48,
 "paths": {"team_dir": "/srv/team", "durable_dir": "/srv/durable", "signal_dir": "/srv/signals"},
 "env": {"ATEAM_MODEL_CHECK": "0"}}
```

```bash
ATEAM_HOST_CONFIG=/etc/myhost/a-team.json python -m ateam.supervisor --daemon
```

Its `runner`, `runner_config`, `manager`, `launch` and `inbox_pull` are
merged over the roster's block, the file winning, wherever the team's runner
is resolved. `paths` (`team_dir`, `teams_root`, `durable_dir`, `signal_dir`,
`audit_log`) and `env` set the environment where it is not already set, so
a variable set at launch still wins. `max_hops` is the default for
`--max-hops`.

### Roster management

`roster_add` / `roster_remove` are exposed over the bus server **only** when
`ATEAM_ROSTER_ADMIN=1`. Team composition is the operator's call, not something
an agent should do to itself mid-task; without the flag the tools aren't in the
schema at all, so a curious agent can't even try.

### A2A messaging (swappable transport)

Antigravity exposes no peer messaging publicly — Teamwork coordinates through
workspace artifacts, and the SDK offers only subagents. `ateam/mcp_bus.py`
supplies the channel over MCP, so it works identically in the agy CLI, the
desktop hub, and SDK agents. Delivery is inbox-based (`check_inbox`) rather than
push, because when the harness owns the loop nobody can force a peer to take a
turn.

**The wire is pluggable.** The agent-facing tools are fixed; how messages move
is not. If a native or internal A2A mechanism becomes available to you,
implement `ateam/transport.py:Transport` against it and point an env var at
your class — no ateam source changes, and agents notice nothing:

```bash
export ATEAM_BUS_TRANSPORT=example_transport:MyTransport
export ATEAM_BUS_CONFIG='{"endpoint":"..."}'      # optional, JSON
.venv/bin/python evals/test_transport.py  # the contract, on every transport
```

Copy `ateam/transport_template.py` and implement three methods (`send`,
`fetch`, `teammates`); `broadcast`, roster admin, and `close` have working
defaults. **That file is the only thing you should need to write** to move off
the file bus.

Guarantees the contract suite enforces, because they're what the rest of the
system assumes: unknown recipients produce an `[error: ...]` string rather than
vanishing, an acknowledged message is not delivered again (redelivery loops
agents forever), and inboxes are isolated per agent. Misconfiguration fails loudly — a bad
module, malformed spec, bad config JSON, or non-`Transport` class exits with a
message rather than silently falling back to the file bus, which would split the
team across two channels and produce messages that just disappear.

Swappability is verified, not asserted: `evals/fixture_transport.py` is a
SQLite-backed transport written against only the public interface, and the same
contract passes on it and on the file transport.

#### Why the seam exists

The local default is a **stand-in for a primitive the platform doesn't publicly
expose**, and stand-ins are what you make swappable — the same call you'd make
for any local substitute for a missing capability. Replacing the whole MCP
server instead wouldn't be equivalent: the bus server owns the roster, naming,
and delivery guarantees that agents' instructions depend on, so a replacement
would have to reimplement all of it. The seam changes only the wire.

The interface shape derives from this project's own tool surface
(`send_to_teammate`, `check_inbox`, `list_teammates`), not from any other
system's API. The one line written toward an unknown implementation is
`fetch()`'s note that a push-based backend should buffer and drain, which is
generic messaging design rather than knowledge of any particular system.

**Durable memory has the identical seam** (`ateam/memory.py`,
`ATEAM_MEMORY_STORE`, `memory_template.py`, `evals/test_memory.py`) for the
same reasons and with the same structure, so the two extension points are
symmetric rather than one being a special case.

## Evals (run these after changes)

```bash
./run test        # every offline test; no key, no CLI, about a minute
.venv/bin/python -m pytest      # the same thing, by hand
```

That is the one to run. A green result means every check passed: the older
suites are scripts that print PASS/FAIL and return a score, and
`evals/conftest.py` fails any of them whose score is short (pytest used to
report those as passed whatever they printed).

It is safe to run beside a working team. `evals/conftest.py` points the
ambient team at a throwaway directory before every test, so an exported
`ATEAM_TEAM` is ignored and nothing in the suite can write to your team's
record. (It did not always: one test used to retire a live team's
conversations.)

The script suites also run on their own, which prints each check by name:

| suite | what it proves | checks |
|---|---|---|
| `test_mcp.py` | server wiring, roster shapes/migration, git-root scopes, stdlib purity, team isolation | 42 |
| `test_transport.py` | A2A contract on file + independent SQLite transport, loader safety | 34 |
| `test_memory.py` | memory contract on file + independent SQLite store, loader safety | 64 |
| `test_self.py` | agent introspection server, tool functionality, robust isolation | 22 |
| `test_supervisor.py` | reactive cascade, hop budget, failure isolation, non-destructive status, ack-spiral termination | 51 |
| `test_review.py` | durable review records, approval gate, and supervisor integration | 25 |
| `test_manager.py` | the manager's gate loop, the status report, the seeded roster | 39 |
| `test_observer.py` | event logging, accounting stream, token preservation, and run metrics | 69 |
| `test_cycle.py` | conversation cycle, distill abort safety, frontmatter parsing | 83 |

```bash
.venv/bin/python evals/test_supervisor.py
```

**Live evals call real models and cost money.** None of them runs under
`pytest`. Each builds a team of its own and drops whatever team your shell
exports before it does (three of them used to write their roster into an
exported `ATEAM_TEAM_DIR`).

They run real agents that can reach this checkout: as the working directory
on the CLI, as a workspace on the SDK. An agent may decide to "fix" something
it reads here, so run them on a clean tree and look at `git status`
afterwards. (One run edited `ateam/activity.py` unasked.) `git status` does
not show everything: gitignored directories and the installed copy of the
plugin are within reach too, so finish with
`python -m ateam.install_check --drift <installed plugin dir>`.

| eval | what it proves | needs | rough cost |
|---|---|---|---|
| `test_delivery.py` | **the product**: one instruction → a file written by one agent and independently verified by another, then reported to you | the configured runner (`agy` CLI by default) | 15–25¢ |
| `test_reactive.py` | real agents woken by teammates, end to end, no human polling | SDK + Gemini key | ~30¢ |
| `test_a2a.py` | real agents delegate, mail crosses processes, memory lands durable | SDK + Gemini key | ~15¢ |
| `run_evals.py` | teach → restart → recall; fabrication probes | SDK + Gemini key | ~8¢ |
| `test_continuity.py` | whether a second wake remembers the first, per runner; a runner that cannot run is reported as not measured | whichever runners are available | 10–20¢ |
| `bench/convergence.py` | whether a retro-and-cycle changes how the team works | see `bench/README.md` | dollars |

## Headless permissions: required for unattended teamwork

Verified against agy 1.2.0. In headless (`-p`) mode the CLI **auto-denies** any
tool that would need an approval prompt, then exits **0 with empty stdout** and
the reason on stderr. An agent woken by the supervisor therefore does nothing,
silently, until permissions are pre-granted. Set this once:

```jsonc
// ~/.gemini/antigravity-cli/settings.json
{ "toolPermission": "always-proceed" }
```

Two traps found the hard way:

- `permissions.allow` allow-rules cover the builtin file tools, but the binary
  also carries the string *"Settings allow-rules do not apply"* for a second
  class of tools — so an allowlist alone is not a reliable substitute for
  `toolPermission`, and MCP tools appear to be in that second class.
- Because the failure is exit 0 + empty stdout, anything that reads only stdout
  reports a blank turn. `runner_agy` now surfaces stderr on a silent clean exit
  and names this fix, rather than printing `[no output]`.

`agy plugin validate` reports `mcpServers: skipped (not found)` for our bundle,
yet the servers *do* start and their tools get cached under
`~/.gemini/antigravity-cli/mcp/` — so `mcp_config.json` is honored at session
time even though `agy mcp list` does not show it. Treat `validate`'s MCP line as
unreliable; confirm via the tool cache instead.

## What has been run for real, and what has not

- **The CLI path, end to end.** `evals/test_delivery.py` gives one instruction
  to a three-agent team driven through the `agy` CLI with the installed
  plugin: a file is written by one agent, independently verified by another,
  and reported to the user, with no human in the loop. It needs the permission
  setting above.
- **The SDK path** is what the measured cold-start convergence run used
  (`bench/README.md`). It needs a Gemini API key.
- **`AcpRunner`** has run live on OpenCode only: a read of a `refuse_paths`
  file was refused by the plugin with the reason, and the agent's shell saw
  no provider key. The grok, goose and gemini presets have not been run.
- **`HostRunner`** has only been run against the fake host in
  `evals/fixture_host.py`. The first real host will find things the fake did not.
- **Per-agent tool restriction on the CLI.** The SDK withholds a disabled
  tool's schema. The CLI has no documented equivalent, so there `tools_off`
  is enforced only where the host runs `ateam.hook_pre_tool_use`; without a
  hook it is an instruction, and `my_capabilities` tells the agent which.
- `agy plugin list` reports **"No imported plugins"** for a bundle copied in by
  `plugin/install.sh`, though its servers start and its tools work.
  `agy plugin install <dir>` is the first-class path and may behave differently.

## Known quirks

- `compaction_threshold` maps to the harness's hard `max_token_limit`. Base
  context (instructions + tool defs) is ~12k tokens; setting the threshold near
  or below that errors or triggers pathological history-truncation (the model
  re-reads files over and over — one test burned 490k tokens at a 17k limit).
  Keep it high (default 80k). At the tiny limits we could test, the harness
  truncated history *without* emitting the compaction event, so treat
  distill-on-compaction as best-effort, not guaranteed.

- The harness's builtin `create_file` insists on its own "brain" artifact dir
  and can reject workspace paths; agents recover by writing files via
  `run_command`. Harmless, but visible as an HTTP 0 warning.
- `antigravity-preview-05-2026` (the AGY2.0 agent model) has a 131k input
  limit; the compaction threshold (80k, `ateam/config.py`) respects it.
- Pricing table in `ateam/config.py` is an estimate for the cost display —
  update from ai.google.dev/pricing if you need it exact.

## Advanced Customization & Developer Guide

For developers, contributors, and power users who prefer direct command-line control or need custom runtime environments:

### 1. Manual Virtual Environment & Packaging

Rather than using `./run`, you can manage your environment manually using standard Python tooling:

```bash
# Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install ateam in editable mode with development dependencies
pip install -e ".[dev]"

# Set up environment variables
cp .env.example .env   # edit .env to add your GEMINI_API_KEY
```

Installing via `pyproject.toml` registers console scripts directly into your virtualenv:
- `ateam`: CLI entry point to the supervisor (`ateam --chat`, `ateam --say "manager: <task>"`, `ateam --status`, etc.)
- `ateam-lifecycle`: daemon lifecycle management (`ateam-lifecycle status`, `ateam-lifecycle stop`, `ateam-lifecycle start`)

### 2. Direct Module Invocations

You can invoke `ateam` modules directly with Python:

```bash
# Supervisor & interactive chat
python -m ateam.supervisor --chat
python -m ateam.supervisor --say "manager: build feature X"
python -m ateam.supervisor --status
python -m ateam.supervisor --daemon

# Standalone single agent REPL / one-shot
python -m ateam.sdk_cli -w workspace/
python -m ateam.sdk_cli -p "analyze this log file"

# Background lifecycle manager
python -m ateam.lifecycle status
python -m ateam.lifecycle stop
python -m ateam.lifecycle start

# Preflight, and task reminders on a host with no supervisor daemon
python -m ateam.doctor
python -m ateam.tasks sweep
```

These module invocations do not go through `./run`, so nothing chooses a
runner or seeds a roster for you: set `ATEAM_RUNNER` (the default is the agy
CLI runner) and seed a team with `bash plugin/install.sh` or `./run ask` once.

### 3. Environment Variables & Swappable Backends

All subsystems support configuration through environment variables:

| Environment Variable | Description | Default |
|---|---|---|
| `GEMINI_API_KEY` | Google Gemini API key for model inference | None (prompted by `./run`) |
| `ATEAM_RUNNER` | Agent execution runner (`ateam.runner_agy:AgyRunner`, `ateam.runner_sdk:SdkRunner`, `ateam.runner_claude:ClaudeRunner`, `ateam.runner_codex:CodexRunner`, `ateam.runner_acp:AcpRunner`, `ateam.runner_mixed:MixedRunner`, `ateam.runner_host:HostRunner`, or your own) | `ateam.runner_agy:AgyRunner`; `./run` selects the SDK runner when a Gemini key is configured |
| `ATEAM_HOP_WINDOW` | A running team's hop budget window, in seconds: at most `--max-hops` agent-to-agent wakes in any window this long | `600` |
| `ATEAM_RUNNER_CONFIG` | JSON configuration passed to runner constructor | `{}` |
| `ATEAM_BUS_TRANSPORT` | Pluggable A2A messaging transport class | `ateam.transport_file:FileTransport` |
| `ATEAM_MEMORY_STORE` | Pluggable persistent memory store class | `ateam.memory_file:FileMemory` |
| `ATEAM_OBSERVER` | Pluggable event and cost recorder | `ateam.observer_file:FileObserver` |
| `ATEAM_TEAM` | Team name; selects `<teams root>/<team>` | `default` |
| `ATEAM_TEAM_DIR` | Exact team directory (roster, bus, reviews, tasks), overriding the layout | `<durable>/team` |
| `ATEAM_DURABLE_DIR` | Absolute path overriding durable storage for agent memory and identities | `~/a-teams/<team>` |
| `ATEAM_TEAMS_ROOT` | Base directory for multi-team namespaces | `~/a-teams` |
| `ATEAM_AUDIT_LOG` | Where every tool call is recorded, by the SDK runner or by `hook_pre_tool_use` on a host; keep it outside all workspaces | unset (nothing recorded) |
| `ATEAM_TOOL_OUTPUT_BYTES` | Ceiling on what `list_tasks`, `list_reviews` and `check_inbox` return inline (`0` = none) | `3200` |
| `ATEAM_SIGNAL_DIR` / `ATEAM_STOP_IDLE_KEY` | For `hook_stop`: where to write turn-end lines (else the runner config's `signal_dir`), and the payload key whose `false` means "paused, not finished" | unset |
| `ATEAM_PROOF_PYTHON` | Interpreter the review gate uses to run proof files; must be able to `import pytest` | the repo's `.venv`, then the current interpreter |
| `ATEAM_TURN_TIMEOUT` | Wall-clock ceiling on one turn, seconds (`0` = none). SDK runner only: the `agy` CLI and host runners take `"timeout"` in `ATEAM_RUNNER_CONFIG` (default `900`) | `600` |
| `ATEAM_CYCLE_THRESHOLD` | Input tokens on an agent's latest turn above which it is distilled and given a fresh conversation once the episode ends | `100000` |
| `ATEAM_WAKE_BACKOFF_BASE` / `ATEAM_WAKE_BACKOFF_MAX` | Seconds to wait before retrying an agent whose turn failed; doubles per failure up to the max | `5` / `300` |
| `ATEAM_ESCALATE_AFTER` | Consecutive failed turns before the supervisor tells the manager (or you); remembered across restarts in `escalations.json` | `3` |
| `ATEAM_RESET_AFTER_FAILURES` | Consecutive non-transient failures after which an agent's conversation is retired and the next wake starts a new one (`0` = never) | `2` |
| `ATEAM_INFLIGHT_STALE_MULTIPLIER` | A turn left in flight by a stopped supervisor is resumed on restart unless it began more than this many turn timeouts ago | `2.0` |
| `ATEAM_BUDGET_HALT_PATTERNS` | Comma-separated error text that means the account is out; a failed turn matching one stops the team | `insufficient_quota`, HTTP 402, … |
| `ATEAM_AUTO_CYCLE_MODE` | What auto-cycle does past the threshold: `cycle`, `distill_only`, or `off` | `cycle` |
| `ATEAM_MODEL_CHECK` | `0` stops ateam asking the runtime which models it offers (`agy models`, the SDK's model list), so model choices are not checked against it | on |
| `ATEAM_WAKE_PROMPT_BYTES` | Budget for messages pasted into a wake prompt; waking ones always go in, quiet ones while they fit, the rest stay unread | `24000` |
| `ATEAM_NIGHTLY_DISTILL_HOUR_UTC` | Enables the daily distill sweep at this hour when the roster has no `nightly_distill` | unset |
| `ATEAM_PROJECT_DIR` / `ATEAM_SHARED_DIR` | The project root and the directory for deliverables agents hand each other | the git root / `<project>/.a-team-shared` |
| `ATEAM_EXTRA_WORKSPACES` | Extra directories (path-separated) every SDK agent may read: an observation grant, for transcripts and the like | unset |
| `ATEAM_RETRY_ATTEMPTS` / `ATEAM_RETRY_BASE` | Tries, and base seconds of jittered backoff, for a model call that fails transiently | `4` / `5` |
| `ATEAM_OBSERVER_CONFIG` | JSON handed to the observer named by `ATEAM_OBSERVER` | unset |
| `ATEAM_MIXED_DEFAULT` | Runner for agents with no `runner` of their own under `runner_mixed` | the SDK runner |
| `ATEAM_CONVERSATION_DIR` | Where SDK sessions are stored: `cli`, `ide`, or a path | `cli` |
| `ATEAM_PLUGIN_DIR` | The installed plugin copy `install_check` compares against | the `agy` CLI's plugin directory |
| `ATEAM_NO_API_KEY` | `1` tells `./run` you supply model access another way: it stops asking for a Gemini key and does not switch to the SDK runner on its own | unset |

The remaining tuning knobs (compaction, anomaly, retro and loop limits) are in
`ateam/config.py`, each with the measurement that set its default.

### 4. Direct Testing & Verification

Run tests with the project's own interpreter; no `PYTHONPATH` export is
needed. A `pytest` from outside the venv will fail to import
`google.antigravity`, which a handful of the offline tests build sessions with
(they never call a model).

```bash
# Run the entire offline test suite (same as ./run test)
.venv/bin/python -m pytest

# Run specific subsystem contract suites
.venv/bin/python -m pytest evals/test_mcp.py
.venv/bin/python -m pytest evals/test_transport.py
.venv/bin/python -m pytest evals/test_memory.py
.venv/bin/python -m pytest evals/test_supervisor.py
.venv/bin/python -m pytest evals/test_review.py
```


## Versioning

Releases follow [Semantic Versioning](https://semver.org/), tagged
`vX.Y.Z`, with notes in [CHANGELOG.md](CHANGELOG.md); how a release is cut is
in [RELEASING.md](RELEASING.md). Pin a tag rather than `main`:

```bash
pip install "a-team @ git+https://github.com/roelle/a-team.git@v4.62.0"
python -m ateam.supervisor --version
```

The version promises this surface, and only this:

- **What agents call**: the MCP tools of the bus, memory, introspection and
  tasks servers -- their names, arguments and result conventions.
- **What operators run**: the command lines of `ateam.supervisor`,
  `ateam.models`, `ateam.tasks`, `ateam.lifecycle`, `ateam.doctor`,
  `ateam.install_check`, and the environment variables documented above.
- **What hosts and clients depend on**: the roster schema; the team
  directory's record (`bus.jsonl`, `tasks.jsonl`, `reviews.jsonl`,
  `events.jsonl`, `channels.json`, `models.jsonl`); `ateam.record` and
  `ateam.actions`; the `Runner`, `Transport`, memory and observer seams; and
  the payloads `hook_pre_tool_use`, `hook_step` and `hook_stop` accept and
  emit.

Not covered: other modules' internals, the wording of prompts and briefs
given to agents, `evals/` and `bench/`.

## License

MIT. See [LICENSE](LICENSE).
