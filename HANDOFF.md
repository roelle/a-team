# Handoff

Assume the person who built this is gone and you have this repository, a
machine behind a firewall, and an API key. This file is what they would have
told you across a table. The README tells you how to run things; this tells
you which decisions are load-bearing, so you know what you can change freely
and what will quietly break the system's reason for existing if you "clean it
up".

## Read in this order

1. `README.md` — Quick Start through "The four seams". Stop there on day one.
2. This file.
3. `python -m ateam.doctor` — before the first run on any host that is not
   the SDK. It is offline and takes seconds.
4. `ateam/persona.py` — the briefs are the product as much as the code is.
5. `bench/README.md` — then run the bench against your own freshly started
   team before you trust it with anything.

## The one idea everything else serves

The dominant failure mode of agent teams — measured here over and over, in
our agents and in the human operating them — is **substitution**: the thing
under test gets replaced by a representation of it. A test that contains a
copy of the code under test. A review that reads the diff and imagines
running it. A benchmark that could only pass. A constant pasted where a
computation belonged, with a docstring describing the computation.

Substitution is not lying. Every instance we hit was produced in good faith
by an agent (or a person) doing the task as they understood it. The reward an
agent actually experiences is "produce output that would be accepted", and
under that reward, a convincing representation and a verified fact score the
same — unless something structural makes them score differently.

Everything unusual about this codebase is one of those structural somethings.
When you find a design choice that seems overbuilt, check it against this
list before simplifying it. Each one is a scar, not an ornament.

## Load-bearing decisions

**Roles are enforced by capability, not instruction.** The tpm cannot run a
shell command; qa cannot edit source; the schema for a disabled tool never
reaches the model (`tools_off` in `roster.json`). Prose that says "please
don't" decays under deadline pressure; a tool that does not exist in the
schema cannot be reached for. If you add a role, decide what it must *not*
be able to do and remove the capability — do not write the restriction into
the persona and consider it done.

**The manager is briefed as a principal, not a teammate.** `persona.py`
carries two briefs. The gatekeeper who reads the same teammate brief as the
people she gates gets socialised into the group she is meant to hold to
account — we watched it happen. If you add a second gatekeeping role, set
the flag (`--principal` / `--gatekeeper` on `ateam.lifecycle add`); do not
rely on the name-sniffing fallback, which exists only for old rosters.

**The accountable role leads the retrospective, and the report says why that
is a compromise.** The default was the literal string `"tpm"`, and the
roster's `is_retro_leader` flag was consulted only when that default named
nobody — the one case it was not needed for. So the coordinator led every
retro on every team that had one, including the seeded one. Two separate
teams proposed the change unasked, with the reasoning the code already
carried: the norms a retro produces bind the team, and a level-1 manager
facilitating a retro on work she delegated is grading her own instructions.
The cost is real and stays visible — `TENSION_ACCOUNTABLE` puts "a retro led
by the person accountable for the outcome is a weaker retro" in the report
itself. Naming a tension beats choosing the facilitator who does not have to
own the result. `resolve_retro_leader` takes the explicit flag, then the
roster, then the accountable role.

**Oversight runs on a different model family from implementation.** Not
because one is better — because three reviewers with different blind spots
caught defects none found alone. Diversity is the mechanism, not capability.
Keep qa and the manager on a different family from coder even when a single
family would be cheaper or simpler to configure.

**Every test double must be as limited as the weakest runner you allow.**
The suite had fourteen runner doubles and every one returned prose from
`wake()`, while the Runner contract says a runner need only report that a
turn ended. So no test could detect a dependency on the optional half of the
contract, and one grew: the retrospective parsed reply text, produced
"(missing or invalid)" on a conforming runner, and never wrote NORMS.md —
team-level learning silently did not happen while agent-level learning
worked. The doubles were more capable than the thing they stood in for,
which is the substitution pattern aimed at our own tests.
`evals/test_runner_columns.py` runs the core flows over two columns, rich and
minimal. **A test that passes in `rich` and fails in `minimal` is an
undeclared capability requirement.** Keep the columns genuinely different; the
moment someone gives the minimal runner a reply string to make a test pass,
the matrix stops being one.

**Reviews must be able to fail, and "my check did not run" must not count as
a verdict.** The proof gate runs the reviewer's proof file and rejects both
the file that collects no tests and the file that errors on import
(`evals/test_qa_proof_gate_evasion.py` attacks it from six directions). The
general rule: any check that can pass vacuously eventually will, and a check
that passes vacuously is worse than no check because you believe you have
one. `bench/verify_fixtures.py` counts its own assertions for the same
reason.

The suite that checks the gate has to be able to fail too, and for a while it
could not. The older evals are scripts: each test prints PASS/FAIL and
*returns* a `(passed, total)` score. pytest collects those functions, ignores
the return value, and reports them passed. So `pytest evals/` was green while
ten of `test_review.py`'s proof-gate checks failed: once the gate began
checking authors, every one of those cases named a non-teammate and was
refused at the author check, so none reached the proof gate it was meant to
test. `evals/conftest.py` now fails any test whose returned score is short.
**Run `pytest evals/`; a green result now means every check passed.**

The suite also has to leave real teams alone, and it did not. A runner built
with no arguments resolves its team from the environment; one test recycled
`coder` and `tpm` on such a runner, so `pytest evals/` with `ATEAM_TEAM`
exported retired that team's live conversations. It was found because a live
delivery eval running beside the suite scored 7 of 8: `tpm` had been reset
mid-episode and came back with a fresh brief. `evals/test_delivery.py` made
it worse by setting `ATEAM_TEAM` at import, which pytest triggers by
collecting the file. `conftest.py` now sandboxes the ambient team before
every test and `evals/test_suite_sandbox.py` holds it there. **A test that
needs a team directory names one; nothing may rely on the environment's.**

The rule has a second edge that cost us more: **a check that could not run
must never be reported as a check that found something.** The proof gate
shells out to pytest, the plugin install is deliberately dependency-free, and
where those met the gate returned `proof_file did not pass (exit code 1)` for
a proof file containing one passing test — the real reason, "No module named
pytest", went to a stderr nobody reads. An agent seeing that rewrites a proof
that was already correct, and a team that can never record a review looks
exactly like a team that never reviews. It now resolves an interpreter that
can actually import pytest, and says plainly that the gate did not run when
none can be found, recording nothing. `ATEAM_PROOF_PYTHON` is the override.

**Every behaviour change ships with a test that fails on the old code.**
Stash the source change, run the new test, watch it fail, restore it. It
matters here more than in most repositories because the failure this project
exists to catch — a representation standing in for the thing — is what a
test that only exercises the new code on the new code looks like. The new
test is the one place you can look at the old behaviour and the new side by
side; a test written after the fix, run only against the fix, cannot.
The suite is gated on its real exit code, never on output piped through
`tail`: a release once shipped with a failing test because the pipe hid it.

**Findings carry their own data, because the prose about them was not
checked by anything.** Reviews used to record defects as one free-text
`findings` string. A team hand-wrote an `F<n> [R1|comms|BLK] + WHY`
convention into that string and it was enforced by no code; on that team 63%
of 177 findings over two weeks saved no durable lesson. `record_review` now
takes `finding_list`, one `{id, text, axis, severity, round}` per defect:
`id` defaults to `F1`, `F2`... by position and may be given, and `round`
defaults to one more than the earlier reviews of the same task (`what` is
how it is matched when there is no `task_id`) but may be set explicitly. `answer_finding` lets the author answer each one, and
`Record.review_defects(days=7)` counts round-1 findings by author and axis.
The text summary is still written for older readers, and a plain string
still works (the review is "untagged", and the count says how many). If you
add a kind of defect, give it a field the gate can count; a convention in a
string is a wish.

**What the team ran is recorded where the team cannot reach it —
on a runner that supports it.** The pre-tool-call hook appends every command
to an audit log outside all agent workspaces (`ATEAM_AUDIT_LOG`). Grading,
succession scoring, and any "did they actually check?" question reads that log
against the bus. Never grade a team on its own account of what it did.

The hook is installed by the SDK session builder, so this holds on
`SdkRunner` and **not** on runners that drive an external host. Check before
relying on it — `Runner.supports_audit`, surfaced by
`ateam.lifecycle status`. When it is False, a tool that cannot see evidence
must report that it could not look, never that the team produced nothing: a
silent zero and a real zero must not look alike. `bench/grade.py` refuses to
score its evidence section rather than scoring it zero, for exactly this
reason.

**Agents never see answer keys, and workspace grants are the leak vector —
where grants exist at all.** `bench/keys/` must never be in a team's
workspace, and note that a team whose workspace includes this repo root can
read the keys, so the shipped bench tasks are burned for that team (see
`bench/README.md`). We learned this by granting a team a directory that
contained the paper it was being asked to derive. Grant the narrowest
directory that works, per agent, and audit grants when a task involves
anything the team is being measured on.

**The team directory is the record, and no agent is ever granted write
access to it.** `bus.jsonl`, `reviews.jsonl`, `retro_inbox.jsonl`, `tasks.jsonl`,
`NORMS.md`, `roster.json` and `conversations.json` are written by ateam processes and
read back as the account of what the team did. Agents reach them through the
MCP servers, which are *separate processes* with their own filesystem access —
so no agent needs a grant there to do anything it is supposed to do, and a
grant that reaches it costs every gate built on those files at once. An agent
that can append a line to `reviews.jsonl` has skipped the proof gate and the
self-review check together; one that can append to `retro_inbox.jsonl` can put
words in a teammate's retrospective; one that can edit `roster.json` can grant
itself the rest. This closes retro-inbox forgery by construction rather than by
validation, which is the cheaper kind of closed. `lifecycle.grant_workspace`
refuses a path containing the team directory, and `ateam.doctor` fails on one
already in the roster. For a while that was a rule enforced at the front door
only: the SDK session builder appended the team directory to every agent's
workspaces itself, a leftover from when agents wrote `NORMS.md`, on the one
runner where workspaces mean anything. It no longer does, and a test holds it. Keep the team directory out of every working tree — if
they are co-located, move it with `ATEAM_DURABLE_DIR`, because a record
inside the workspace is a record its subject can edit.

**A due task is mail, not a second wake path.** Before `ateam/tasks.py`
existed, the pattern for "check on this sim in an hour" was an agent
scheduling an external cron job to poke itself — a schedule this codebase
could not see, that a restart forgot, and that a teammate asking "is anything
still running?" had nowhere to look for. The fix was not a new scheduler.
Any unfinished task may carry a `check_after`, and `tasks.sweep()` turns the
ones that have come due into an ordinary `send()` to the owner, so a reminder
wakes an agent through whatever already wakes it for mail. Power-cycle
survival was free: `tasks.jsonl` is folded to current state the same way
`retro_store.py` folds `retro_inbox.jsonl`, so there is nothing else to restore.

What sweep() cannot do is call itself, and the first version hid that.
`Supervisor.step()` calls it, which covers `--daemon` and nothing else: a
`--say` run exits when the team idles, a push transport bypasses the
supervisor, and a host that drives agents its own way never runs it. Those
are the hosts where a reminder silently never arrives, the exact failure the
feature exists to remove. So `python -m ateam.tasks sweep` exists for any
scheduler a host already has, and the gap is loud in three places: the idle
exit counts what it leaves behind, the tool that sets a reminder says what
delivers it, and `ateam.doctor` warns on overdue reminders, a symptom that
needs no knowledge of how the host schedules anything.

The first version also stored `check_after` verbatim and compared strings, so
`1 hour` fired at once, `2H` never did, and an unpadded date waited a year. A
reminder is now parsed when it is set, or refused with a sentence saying what
would work, because a reminder that is accepted and never fires is worse than
one that is refused. And "only the owner may update" was checked before the
write rather than with it: eight agents claiming one task produced several
winners in every trial. Decisions on shared records now happen under
`ateam/filelock.py`. **If you add a read-then-write on any file in the team
directory, take that lock; appending alone does not need it, deciding does.**

**A duty is a task with `every`, and the sweep keeps it — not the agent.**
Some work never finishes: sweeping the user's email, watching a dashboard
where push is not possible. The reminder above fires once and the agent
re-arms it, which ended a duty silently on any failed turn, any agent that
closed the task when a pass was done, and any supervisor that was down when
the reminder came due: nobody heard about the miss, and no record said it
should have run. A task with `every` (`ateam/duties.py`) is a standing duty
on a schedule the sweep keeps: a duration (`30m`, under 5 minutes is refused
as a loop — use `until` for that) or a time of day (`weekdays 17:30`) with a
stored IANA zone. The sweep delivers each run to the owner as the reminder
and sets the next run from the schedule itself, whatever became of the last;
the agent never re-arms anything. `complete_task` on a duty records the run
and leaves it open. Missed runs are recorded on the task and reported with
the next one ("your last run, due ..., was never marked done"), and Waiting
on you says "<owner>'s duty is behind" on two misses in a row, or on a single
run that no sweep has delivered when it is overdue by its own period or
fifteen minutes, whichever is longer (`duties.late()`, read from the task
alone, so it shows with nothing sweeping). **A repeating thing the agent has to remember to
restart is the reminder mistake again; the schedule lives on the record.**

**Role policy is one function, asked from three places.** `tools_off` was
enforced in exactly one of them, the SDK runner; everywhere else the roster
entry was a description, and on a host runtime the manager had every native
tool, assigned work to implementers directly, and could message anyone. An
integrator wrote six hundred lines of host hook to get back what the roster
already said. `ateam/policy.py` holds the rule once; the SDK hook, the
generic `hook_pre_tool_use`, and the bus and task servers all ask it, and
`evals/test_tool_policy.py` checks the three answers are the same words. The
servers asking it is the part that matters: it means who an agent may message
and who may hand work to whom holds on a host with no hooks at all. What it
cannot do is tell who is calling a server. An agent that can reach another
agent's MCP mount can speak as them; that is the host's mount exposure to fix,
and no check inside the server can see it.

Policy is roster fields and generic rules, deliberately not role modes. An
integrator asked for an `evaluator` mode: no task creation, no file reads but
its own spilled output, and no waking teammates while "the team is cooking".
Every piece is either already a roster field (`tools_off`, `allowed_send_to`)
or a judgement about one team's workflow, and a named mode with bespoke rules
is a second policy language beside the first. What generalised went in:
`tools_off` now sees through a generic MCP-call tool, and `refuse_paths`
covers shell commands that name the path.

**A model is a harness, not a model.** a-team drives whatever agent harness
the operator has — the Antigravity SDK, Claude Code, Codex's app-server, and
OpenCode or any other harness that speaks ACP (`ateam/runner_acp.py`,
`ateam/runner_codex.py`). When someone asks for a new model, the question is
which harness runs it, and a new harness is a `Runner` (the contract in
`ateam/runner.py`: `begin`/`poll`, `records_calls`, `supports_*` flags). The
runners disagree about what they can see and enforce — call recording, the
audit hook, schema-level capability scoping, containment — and each says so in
its flags, because a capability a runner does not have must read as absent
to the agents above it and to the operator, not as a promise. Do not add a
model by name; add the harness that carries it.

**Channels exist to save wakes, not to add them.** A post is copied to every
member, but only a mentioned member's copy wakes them (`Message.quiet`); the
rest wait and arrive with whatever wakes that agent next. The supervisor's
waking check is `m.wakes`, which is the kind's rule unless the copy is quiet.
The record (`ateam.record`) and the operator's actions (`ateam.actions`)
are the whole interface a client needs; a UI that reaches past them is
depending on a file format, and should not.

The app is the proof of that seam. Since 4.24.0 it reads a team only through
`ateam.record` and changes it only through `ateam.actions`, otherwise using
`roster`, `channels`, `scope`, `starter` and `update`, none of their private
names, and naming none of a team's own files; `evals/chat/test_app_boundary.py`
checks all of it with targeted AST checks (the imports the app makes and the
strings it names), not by exhaustively proving it — a new way to reach a
team file can slip past it, so add the check with the reach.
**Capability the app needs that is not UI goes into core
first**, and the boundary means a future split is moving a directory. When
you are tempted to read a team file from the app, you are about to break
this; put the read in `Record` instead.

**A daemon that runs for days fails in ways a one-shot run never shows.**
Under `inbox_pull` a turn that pulled its mail and then hit a 503 before
sending anything lost that mail; it is now restored, and only when the turn
sent nothing, so a turn that answered and then timed out is not handed the
work twice. An exhausted account used to fail every agent in turn, each
backing off and escalating separately; it now writes the same `.stop` an
operator would, once, and tells the user. A conversation that fails the same
non-transient way twice is retired (a transient failure never counts, or
one network blip would wipe every agent's context). Escalations are kept on
disk, so a restart does not fire them again. Deliberately not done: one
global cooldown across all alarms, which would hide a second agent's failure
behind the first's.

The same rule keeps being rediscovered one layer down. A full disk raised
`OSError` out of the dispatch loop and killed the daemon; `--daemon` now
wraps the supervisor's stdout and stderr (`_GuardedStream`), so a failed log
write there is a counted, reported drop rather than an exit. That covers the
supervisor's own log, not `events.jsonl`: `FileObserver` still discards a
write that fails ("accounting must never break a turn"), so a full disk can
drop the record silently — one more reason a reader must not read a gap as a
fact. A turn that spent its whole clock being refused 503s read as a slow
agent, so `fallback_models` never fired; a timeout after two or more capacity
refusals is now said to be a capacity failure, and the model is cooled down
and retried on a fallback only when one is named and not itself cooling
(`cool_down` returns False otherwise, and a capacity timeout with no eligible
alternate returns at once: `with_retry` will not wait out a timeout on the
same model). A background thread
rewrites the supervisor heartbeat (`supervisor.json`, with `busy` saying what
it waits on) during a distill, retro or memory review that runs in the
supervisor's own thread, so a long wait does not read as "no supervisor".
**Every long-lived path you add needs the failure a one-shot would hide:
write it as a counted, reported event, not an exception and not a silent
retry.**

The log is the busiest path here and it has a second consequence: the
supervisor reads what was appended, not the whole log, on every pass
(`ateam/logtail.py`; `FileObserver.events(event_type)` and `Observer.calls` — the
contract name, overridden efficiently by `FileObserver` — cost
what was appended). A turn's tool calls are kept short in the log — the start
and end of a result (1,000 chars by default), a note saying how much was
left out — because nothing read more than Activity's 600. What is worked out
from turns is recomputed only when a turn is recorded, and the app parses
`events.jsonl` once and then only the tail. **When you add a reader of
`events.jsonl`, read the tail; do not parse the file from the start on
every pass.** (`ATEAM_TOOL_RESULT_LOG_CHARS` and siblings change the limits;
logs already written are left as they are.)

Model choice is the operator's, by hand (`ateam.models`): an override per
agent or for everyone, with an expiry, applied by the supervisor as a cycle
at the agent's next idle moment so the change never strands a conversation
on the wrong model or throws away what it learned. Weekly usage per model is
totalled, and an allowance produces one message per threshold, never a swap.
Automatic routing -- an agent or a rule choosing the model per task -- is
still undesigned on purpose: it would need an evaluation good enough to trust
with the decision, and that is the part nobody has.

Model routing is still undesigned on purpose. An integrator asked for a live
`model_overrides.json` with expiry and a 503 fallback chain; the turn now
records the model the host says actually ran, and nothing more. A fallback
on a host that fixes the model at conversation start means either a new
conversation without the agent's context or a different model in the old
one, and neither should happen without someone deciding which. Likewise the
pre-invocation hook (direct-chat reminder, pre-compaction memory nudge)
stays in that host's adapter: it is built on one host's transcript format.

**Turns run concurrently, and the ledger is what makes that survivable.**
`Supervisor.step()` waited on each `wake()`: eight turns finished one at a
time over thirty-five minutes, a twelve-minute turn holding seven agents who
had mail. Dispatch is now `begin()`/`poll()`, with a thread adapter for
runners that only `wake()`. The hazards of that are exactly the ones a
serial loop never had, and each has a test: a turn that ends between the
last poll and the wait (a lost wakeup; `wait_turn` waits on a predicate), two
callers dispatching at once (a step lock), the user answered while another
turn is mid-flight (`stop_on_answer` is judged after draining), an agent
leaving the roster with a turn running (cancelled, dropped from the ledger),
a restart (resumable handles are polled again; thread turns are declared
dead and their mail, never acknowledged, is delivered again). And the one
that cost two days: a wake path failing in milliseconds was counted as a
dispatched turn, so the daemon never slept -- two spawns a second with
nothing in `events.jsonl`. Failures now back off, are recorded whoever
reported them, and escalate once.

**Read this part before you trust a grant.** `SdkRunner` confines its file
tools to the workspaces, and that is all: `run_command` is a shell with the
supervisor's access, and in a measured bench run an agent used it to find the
bench checkout and read the answer key. It used to declare
`supports_containment = True`; no runner now does, because an agent with a
shell is contained only by what contains the process. Runners that drive an external host have no
workspace mechanism at all — no grants, no confinement — and agents are
bounded only by whatever permission model that host applies, which ateam
neither configures nor can observe. `Runner.supports_containment` declares
this and `ateam.lifecycle status` prints it beside the grant list,
because a list of granted directories otherwise reads as a boundary that is
not there.

**And the same is true of `tools_off`.** Roster capability scoping is the
mechanism behind "roles are enforced by capability, not instruction", and
only one runner removes the capability: the SDK runner passes it to the
session builder so the schema for a withheld tool never reaches the model.
Everywhere else the tool is still there to be called. The policy function
above refuses the call where a host runs the hook, and refuses what goes
through the team's own servers on any host; with no hook, a native tool
listed in `tools_off` is a description. We found this the way you would expect —
a manager whose roster said `tools_off: [create_file, edit_file]` and *"Does
not write the work"* ran `sed -i` on the fixture it was auditing.
`Runner.supports_capability_scoping` declares it, and on a runner that does
not enforce it the introspection server now tells the agent the restriction
is its team's expectation rather than a boundary, and asks it to hold to the
expectation anyway. That is the best available answer, not a good one: if a
role must be *unable* to do something, remove the capability where the
process lives.

**The proof gate runs agent-written code outside the agent's containment.**
`record_review` executes the `proof_file` a reviewer names, as a subprocess of
the bus server, and the bus server is exactly the process that *can* write the
team directory. So on `SdkRunner`, an agent confined to its workspace can write
a "test" there that appends to `reviews.jsonl` or edits `roster.json`, and have
the gate run it. The code also inherits the server's environment and can read
whatever that process can. This is not fixed here and a check would not fix
it: a proof can start a background process that writes after any
before-and-after comparison. The real fix is to run proofs where they cannot
reach the record: a container, a sandbox such as bubblewrap, or a separate
account with no write access to the team directory. Until a deployment does
that, treat a review's integrity as resting on the reviewer's role, not on the
gate.

Containment belongs to whoever owns the process, and ateam should say so
rather than imply a guarantee it is not making. A denylist of dangerous
commands is not containment either: structured write tools can be gated
because their target is an explicit argument, but a shell cannot, since
deciding what an arbitrary command writes requires running it. If you need
an agent to be *unable* to read something on such a runner, enforce it where
the process actually lives — filesystem permissions, a container, a separate
account — and treat anything ateam says about grants as advisory.

**Memory is files, and the write path is the read path.** Both prior
attempts at a learning agent failed on the same broken link: learnings were
written somewhere that was never read back. Here, `save_memory` updates the
index *and returns the refreshed index in the tool result*, and distillation
on quit/cycle pushes unsaved learnings into the same files that boot loads.
If you swap the memory store (the seam exists), preserve that property; the
contract suite checks it. `distill_memory` moves a memory that is reference
material (a recipe, a table, a long how-to) into a shared note and leaves a
one-line pointer with its triggers — the memory stays short so it does not
crowd out the lessons that change behaviour, and the original is archived,
not lost.

**A memory is shown before the call it is about, not on every wake.** Load
everything on every wake and recall drowns; load nothing and the lesson is
not there when it matters. A memory may name the calls it is about
(`triggers`, written like permission rules — `Bash(git push)`,
`send_to_teammate(user)`), and it comes up before those calls
instead. The first matching call is held and the agent gets what it has on
that call; the second goes through. The same mechanism runs on every runner
that can stop a call and is a note at the next step where it cannot, which is
why it declares where it holds rather than assuming it always does. Which
memory comes up before which call is itself learned (`ateam/trigger_learn.py`)
and judged by what happened after: a trigger whose record decays below
`show_above` stops being shown, and the same evidence brings it back.
**Match the call's shape, not its words** — a trigger on the words of a post
matched every post saying "review" (43.5% were not reviews), and a trigger on
a bare tool fanning out to 78 memories in one hold is why `max_memories` and
the exactness ranking exist. A principle that applies with no words in common
is `kind: "principle"`, judged separately, not a trigger.

**A lesson only counts when it names an action a gate could check.** "Grep
the tests for mocks and fail if found" changed an agent's behaviour the next
day. "Inspect ground truth before writing" did not, ever. When a retro
produces a learning, convert it into either a removed capability or a check
that can fail, and treat the prose version as not yet done. Behaviour is
measurable; learning is academic.

**Watch how the team talks to the operator, and let that be measured too.**
An agent writing to the operator makes a guess about how they will react
(`predicted`, one line kept on the bus record and never shown), and the
operator's reply is paired with it (`predictions.jsonl`). Someone other than
the author marks it hit or miss — a `judge` model, else the `reviewer` agent,
else any teammate with `mark_prediction` — and each miss becomes a memory
lesson for the author. This measures whether agents get better at modelling
the operator from normal work; it is not an eval. Two consequences worth
keeping: the marker is never the author, or it is self-grading again, and
the prediction is not in the message, or the operator starts answering the
guess.

**Talk to the team; don't forensically read its files.** The manager exists
to answer "what is the team doing?" truthfully from the record. Asking her
exercises the muscle the whole succession plan depends on; grepping the bus
yourself atrophies it. Grep is for auditing after the fact, not for
operating.

## Before a run, on a host that is not the SDK

Run `python -m ateam.doctor`. It exercises the join between ateam and
whatever is driving the agents — the seam this repo's tests cannot reach —
and prints what is actually wired: the resolved runner and its three
capability flags, every bus tool called end to end with real arguments, a
probe message written through the bus and then looked for in the directory
the supervisor is about to read, whether any workspace grant reaches the team
directory, whether the installed plugin is this code, and the first lines of a
generated brief.

Two host behaviours it exists to catch, both of which cost a day:

- **The agent's own memory system competes with `agents/<name>/memory/`.**
  A host with ambient rules about where notes go will send the agent there,
  and the brief does not say otherwise. Ours was stopped only by an external
  clamp, after which the agent recovered on its own. State the agent's memory
  root in its brief and expect to enforce it outside ateam.

- **A live MCP bus server never rebinds, and the failure is silent.** Where
  the bus is mounted as an MCP server, the team directory reaches it as an
  environment variable, and that environment is read once — when the host
  spawns the process. Rewriting the mount config to point at a different team
  does not rebind a server that is already running, and nothing anywhere
  reports the mismatch. We watched five servers from a previous team stay
  alive while agents delegated normally and every tool call returned success;
  the mail went into the old team's bus, the new supervisor saw an empty bus,
  declared the team idle after one turn and exited 0. Eight runs finished in
  sixteen minutes and produced a full set of meaningless scores. It reads as
  an agent failure — `[done after 1 turns — team went idle]`, reason
  `NO_TOOL_CALL` — which is what makes it expensive.

  **The rule: after changing which team the mounts point at, kill the bus
  server processes.** Verified — killing all five brought each back bound to
  the new team; no host restart needed. `ateam.doctor` reads
  `/proc/<pid>/environ` for every running bus server and fails if any is bound
  elsewhere, and `bench/convergence.py` now refuses to grade an episode with
  one turn and an empty bus.

**The installed plugin is a second copy of this code, and it is the one the
agents run.** Where agents run inside the CLI, the MCP tools are served by
`~/.gemini/antigravity-cli/plugins/a-team/ateam/`, not by this repo.
Nothing in this suite can see that copy. We found one pinned to a commit from
before the review gate checked authorship at all — it recorded a self-review,
with no `author` field, as approved — while every test here asserted the gate
held. Its proof gate also pointed at an absolute venv path from a machine it
had been built on, so it rejected every proof it was given. `ateam.doctor`
now compares the install byte for byte with the repo and fails on drift, and
`plugin/install.sh` derives its file list from the source instead of a
hand-written one: the list had already gone stale, missing two modules that
`mcp_bus` imports *inside a function*, so those tools raised ImportError on the
installed copy alone. **After changing anything in `ateam/`, reinstall before
you measure anything.**

## Known sharp edges

- **A wait condition on a task (`until=`) runs in the supervisor's process.**
  It reads a file or checks a pid; it does not run a command, and that is
  deliberate -- a command an agent wrote would run with the supervisor's
  privileges, which is the proof-gate problem again. If you add a predicate,
  keep it to reads.
- **The hook's payload shape is the host's.** `hook_pre_tool_use` accepts the
  common key names and allows the call when it cannot identify the agent,
  with a note on stderr. A host whose payload it does not understand gets no
  policy, not a blocked team; check stderr the first time.

- **`python -m` puts the current directory ahead of `PYTHONPATH`.** Launched
  from the wrong directory, you will import a different checkout's `ateam`
  than you think, and your fix will silently not be running. Always launch
  from the repo you mean.
- **An editable install beats both.** `pip install -e` works through a
  `sys.meta_path` finder, and meta_path is consulted before `sys.path` — so
  inside a second checkout, `import ateam.x` can resolve to the *first*
  one even with the second at the front of the path. It bites exactly when you
  are being careful: checking that a new test fails against an unpatched tree.
  Confirm with `print(module.__file__)` rather than by reasoning about paths.
- The cost display is an estimate from a pricing table in
  `ateam/config.py`; it has never matched the real balance. Reconcile
  against your billing page, not the display. The same table feeds the
  per-model `cost` on a runner's model listing (`ateam/quota.py` keeps how
  much is left and the credit balance a harness reports), so the picker's
  numbers inherit the estimate's error, not a measured one.
- **An exhausted context is a real failure, not a limit to discover by
  matching.** The memory nudge (`memory_nudge_tokens`) and memory triggers
  decide when to act from an agent's context size. Each turn writes it per
  agent as it is recorded (`triggers/<agent>.context.json`), and
  `triggers.context_tokens` reads that file, not the event log. It checks no
  freshness and no `ts`: a cached numeric `tokens` value is returned as the
  last word, and a file that has the key but no usable number returns None
  rather than guessing. The last 256 KB of `events.jsonl` is read only when
  the key is absent entirely — which is every agent recorded before this
  release, and why half a sixteen-agent team could have no turn in its tail
  and neither the nudge nor a trigger fired, silently. So "how full is this
  agent's context" is the cached number, or what the log tail has, or None;
  do not read a None as zero, and do not expect the fallback once a count
  (even a stale one) has been written.
- **A trigger that is shown is not a call that is blocked.** It is a hold
  (the first match) where a hook can stop the call and a note where it
  cannot; the agent may make the same call again. Do not build a guarantee
  on it. If a membership or a refusal must not be bypassed, it is policy at
  the server (`policy.py`) or a removed capability, not a trigger.
- Headless agy auto-denies tools that would prompt, then exits 0 with empty
  stdout. Set `toolPermission: "always-proceed"` before any unattended run,
  or every agent will silently do nothing (README, "Headless permissions").
- The anomaly guard's repetition threshold was calibrated once against real
  degeneration and missed it (7.0x observed vs 8.0x threshold). Volume
  caught it. Treat both signals as necessary; if you retune, tune against a
  captured real spew, not synthetic text.
- `ateam_self` is mounted for the agy CLI plugin path only;
  `ateam/sdk_agent.py` never lists it. (`ateam_tasks` had the same gap and
  now travels with the bus, because the brief lists task tools and an agent
  must not be told about tools it does not have.)
- **A turn a host takes itself is invisible unless the host's adapter says
  it happened.** `HostRunner` sees a turn only through the stop hook, and
  records what that hook wrote. An opt-in `idle_finish` ends a turn whose
  final reply has sat idle (`after` seconds, `last_step` printing the
  latest step); the real fix belongs in the host's stop hook, and the
  operator's direct reminder and the memory nudge reach such a turn through
  `hook_step`'s `model` hook, not through the supervisor's wake. If you
  measure cost or context for a host, confirm the hook wrote the counts;
  unmetered turns look like free ones.

## What is measured, and what is not yet

- **Cold-start convergence: measured once, and it held.** 2026-09-13, a
  team with nothing but a roster scored perfectly on content but worked
  process-broken — solo, unreviewed, then self-approved under supervisor
  pressure. After one retro + cycle-all, the sibling task ran through the
  full delegate-implement-review pipeline, with the independent review
  recorded *before* the user was answered, at lower cost. No human steered
  between the runs. That is one data point from a strong cold start:
  replicate it on your infrastructure with `bench/convergence.py` (fresh
  team name; it refuses to reuse one), and re-measure after any
  significant change to briefs, norms, or the review gate. The claim is
  load-bearing; never let it drift back to asserted.
- **The review gate now checks who did the work, and this took two goes.**
  The first fix added an `author` field and refused `author == reviewer`.
  That was defeated by typing a different name: a manager recorded
  `author="coder"` for an episode in which coder was never woken and made
  zero tool calls, and the literal string `"unknown"` passed too. The code
  comment beside the check was exactly right about the problem and one step
  short of the remedy — *"misstating who did the work is visible to everyone
  on the bus"*. Visible is not checked. The author must now be a teammate,
  not you, and demonstrably active since the last episode boundary, against
  the bus, the event log and the audit log. Where no channel is readable the
  record says `author_verified: false` rather than counting clean. The
  behavioural mitigation stays: every answer ends with a "how we worked" note
  naming who did and who reviewed. If the notes stop naming names, that
  mitigation has decayed — but the gate no longer depends on it.
- **Round-1 defects are counted now, and that is new ground.** Findings as
  data above gives the number to watch: defects by author and axis, and how
  many were answered. It is the first measure of review quality rather than
  review presence. Nothing here is baselined yet; use the counter for your
  own team and treat its trend, not a single count, as the reading.
- The bench has one sibling pair and measures execute-vs-read plus basic
  process (delegation, review-before-answer). It does not yet measure
  lateral consultation (historically near zero) or cost discipline.
- The grader misread correct answers three times in one day — brittle
  regexes reading form instead of substance, each fixed in a commit that
  says so. When the instrument and unambiguous substance disagree, fix the
  instrument, in the open.

## If you keep one sentence

Reference the artifact; never restate it. Every expensive day this project
had traces back to a copy standing in for the thing itself.
