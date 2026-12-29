# Changelog

All notable changes to agy-team. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/) from 3.0.0 on; see "Versioning" in
the README for what counts as the public surface.

## [Unreleased]

## [4.62.0] - 2026-12-29

### Added
- **`HostRunner` can call a host's own local HTTPS service instead of
  launching a command for each operation** (asked for downstream). The
  runner config's `"transport"` describes start, deliver, cancel and the
  optional verbs as JSON requests, plain or Connect's unary JSON; whatever
  is not described there stays a command, and the stop hook is unchanged.
  The address is fixed or printed by a discovery command, and only https on
  this machine is accepted. The certificate is always verified, no redirect
  is followed, and the token is read from a private file and never logged. A
  request that may have reached the host is never sent again. See
  `ateam/host_http.py`.
- `python -m ateam.host_http --team-dir DIR` checks that configuration
  against the running host. It starts no conversation.

Only a fake service has been run against it so far.

## [4.61.3] - 2026-12-29

### Fixed
- **`HostRunner` no longer sends an agent the same mail again because the
  host was slow to answer.** A `deliver` command still running after
  `start_timeout` was taken as a failed delivery and its mail went back,
  though the host may have had the message and been working on it. On a fake
  host that answered late, one job was delivered three times in 20 seconds.
  The turn is now taken as begun and logged as `host_deliver_unconfirmed`.
  The stop hook ends it, and if none comes, the turn's own timeout sends
  `cancel` before the mail goes back. A command that exits nonzero is still
  a failed delivery at once.

## [4.61.2] - 2026-12-24

### Fixed
- **A model that runs out on `agy acp` no longer passes for a finished
  turn.** The CLI ends such a turn normally, with "⚠ You have exhausted your
  quota on this model." as the agent's reply. So the mail counted as
  handled, the agent stayed on the model, and its pool was never marked used
  up. A turn that ends on a refusal like that is now a failed turn: the agent
  carries on with its next model, in the same conversation. Its busy-server
  message is a passing failure, and its three out-of-credit messages stop
  the team as an empty account does. An agent that writes about quotas, or
  ends on a warning of its own, is not taken for one.
- "Exhausted your quota" and "high traffic" count as a model with no room on
  every runner. Two failures with no passing cause retire a conversation,
  and an empty quota is no reason to.
- A refusal is never kept as the handover note of a long conversation.

The wordings are from the CLI itself; no quota was run out to see one live.

## [4.61.1] - 2026-12-24

### Fixed
- **The ACP check no longer says that a harness never asks before writing a
  file when it does.** It worked under `/tmp`, and `agy acp` asks before
  file writes everywhere but there. The check now works under
  `~/.cache/a-team` (or `--dir`), and reports writes to the temporary
  directory as a finding of their own. For agy, `"toolPermission": "strict"`
  makes it ask there too; the README says how to set that for a team alone.
- **An agent with no shell keeps its team tools on `agy acp`.** agy reports
  every MCP call as `call_mcp_tool`, of the kind "execute", so it was judged
  as a shell command as well: `"tools_off": ["bash"]` refused every message
  and task. It is now judged as the tool it calls.
- Those calls are recorded, and counted for reminders, under the team
  tool's own name instead of `call_mcp_tool`.

Run live on agy 1.6.3 with two models, and on OpenCode 1.19.5.

## [4.61.0] - 2026-12-23

### Added
- **A check of what an ACP command can do as a teammate.**
  `python -m ateam.acp_check -- some-cli acp` runs it through the real ACP
  runner for four short turns, on a team of its own in a temporary
  directory, and reports whether it reaches the team's tools, has its
  outgoing mail held and corrected, is refused outside `write_roots`, stops
  when cancelled, keeps its conversation in a new process and on another
  model, and reports tokens. Run live on OpenCode 1.19.5 with two models.

### Fixed
- **`write_roots` holds on ACP harnesses that do not name their tools.** A
  permission request was judged by the tool's name, and a title such as
  "Editing a.txt", or the command itself, went through. The request's ACP
  kind, command and file locations are now judged too.
- **`write_roots` narrower than the working directory no longer refuses
  every file write.** The call's directory, and a one-line content, were
  read as files being written.
- `bash -lc "..."` is looked into for writes, as `bash -c` was.
- `validators` under the roster's `"policy"` are used. They were ignored
  there without a word; only the top level counted.
- The team's tools are recognised by the names other harnesses give them
  (`mcp__ateam_bus__send_to_teammate`).

## [4.60.0] - 2026-12-23

### Added
- **Model pools: models that share one quota.** `"model_pools"` in the
  roster, or the Admin page, names groups of models by pattern
  (`"gpt-6-*"`), any number of each. When a pool's quota is used up, every
  agent on it moves to the first of its `fallback_models` with room, and
  returns when the quota resets: at the time the reading or the refusal
  gave, or by trying again at growing intervals on a rolling window that
  gives none. `reserve` keeps the last share of a pool for priority work:
  your messages, P0 and P1 tasks, and agents you list (`pool_priority`).
- **How often each pool runs out, and what was left unused.**
  `python -m ateam.models pools [--refresh]` and the Admin page show each
  pool's quota left, when it resets, on how many of the last 14 days it ran
  out, and the average left over when its window reset. Kept in
  `pools.jsonl`.
- **What is left can be asked for** on runtimes whose turns do not say: the
  agy CLI (`agy usage --json`), a host's new `quota` verb, or any command
  named in the roster's `"quota"`. Only on a team that sets pools or a
  command.

### Changed
- A refusal that says when its limit resets cools the model until then
  rather than for the fixed `fallback_cooldown`.
- A used-up quota stops the whole team only when the agent has no fallback
  in another pool with room. A team without `model_pools` is stopped as
  before.
- The agy runner records the model a turn was sent to, which could be wrong
  when another agent's refusal changed the choice during the turn.

## [4.59.0] - 2026-12-22

### Changed
- **The wiki shows one page at a time, and its pages link to each other.**
  It was one long scroll of the norms and every memory of every agent, with
  nothing to click. There is now a sidebar (norms by section, each agent,
  topics), a home page with what was learned lately, search, and an address
  for each page, so Back works. A memory named in another memory or in the
  norms is a link, as are tasks, messages and channels, and each page lists
  what links to it and what is related. The operator can edit a memory or a
  section of the norms where it is read; a page an agent changed meanwhile
  is not saved over. It works at phone width. See
  [docs/app.md](docs/app.md#the-wiki).
- **The wiki opens without waiting for the tasks**, and turning a page or
  searching asks the server for nothing.
- `GET /api/wiki` also gives each memory's description, reason, date, kind
  and triggers, and the titles of the tasks and the first words of the
  messages they name. `norms` and `memories` are as they were.

## [4.58.0] - 2026-12-22

### Changed
- **Chat opens without waiting for the tasks.** The page waited for the
  whole state, including what each task cost, before drawing anything. It
  now opens on what a conversation needs (`/api/state?quick=1`, which says
  `"partial": true`) and fills in tasks, presence and Waiting on you after.
  The app also reads every team's logs when it starts, so the first page
  opened after a restart does not wait for them, and reading a large event
  log no longer holds up reading the messages.
- **Large answers are compressed** for browsers that take gzip. The board
  of a 3,000-task team is 0.9 MB instead of 5.1, which counts over a tunnel
  or a VPN.

### Fixed
- **Opening Chat or the Board on a busy team no longer takes minutes**
  (downstream). To say what each task cost, the app compared every turn
  with every task its agent had ever had open, twice, again after each
  turn, and with several pages open the next turn came before it was done.
  At 40,000 messages, 25,000 turns and 3,000 tasks a refresh after a turn
  took 4.6 seconds and now takes 0.2, with the same numbers. With a turn
  ending every two seconds and three other pages open, opening Chat went
  from 14 seconds and up to under 0.1, and the Board from 22 to about 0.1.
- **A board tab out of sight gives up its connection.** A browser opens six
  connections to one address over all its tabs, and each open Chat or Board
  holds one to hear of changes, so with six open, the next page waited for
  good. A board hidden for 20 seconds lets go of its own and catches up
  when you return. Chat tabs keep theirs, for the unread mark in the title.
- **A wait changed later is still checked by its deadline.** Found by
  theseus's review of 4.57.0: `check_after` or `deadline` given without
  `until`, for a wait already set, could put the next check past the
  deadline. `until` on a task being finished is now refused, as a reminder
  is, instead of dropped without a word.

## [4.57.0] - 2026-12-21

### Added
- **Agents can link to a message** (downstream ask #36). The app opened
  `#msg=<id>` links, but only from a full URL on its own address, which an
  agent does not know, so `[label](#msg=<id>)` showed as a file pill. A
  link that starts with `#`, `?` or `/?` now opens in the app like a
  copied one. A bare `msg:<12-hex id>` is a link too, named
  `↪ sender: "first words…"` once the message is looked up, as task ids
  are. Inside backticks it stays text. The message tools say so in one
  line. Search finds a message by its id or `msg:<id>`, first, and a task
  by its id.

### Fixed
- **`until=` is checked when the reply says it is** (downstream ask #33).
  The condition was first checked at the task's reminder, so a reminder
  set before, even days out, delayed checking without a word while the
  reply said "checked every 5m". With `check_after="clear"` in the same
  call, nothing checked it at all. Setting `until` now starts checking at
  the next sweep, or at a `check_after` given in the same call, never
  after the deadline. The reply says when checking starts if it is later.
  Polls also stop at the deadline instead of up to one interval past it.
- **A wait is gone once it is over.** After the condition held or the
  deadline passed, `until`, `poll_every` and `deadline` stayed on the task,
  so the next plain reminder set on it was checked against the old
  condition and woke nobody. Firing, finishing the task, or clearing its
  reminder now removes them. A task left waiting with nothing checking it
  by an older version says so in the reply, and how to restart it.

## [4.56.1] - 2026-12-18

### Fixed
- **An episode no longer ends as idle with mail waiting on an agent just out
  of backoff.** After a failed turn an agent waits out a backoff, and a
  pass skips it meanwhile. The idle check after the pass counted it as
  waiting only while the backoff was still running, so if the backoff ran
  out between the two, as it can on a loaded machine, `run_until_idle`
  stopped with "team went idle" and the agent's mail queued. It failed the
  4.56.0 release suite once. An agent that has failed and has waking mail
  now keeps the episode open until the next pass starts it or the
  escalation limit ends it.

## [4.56.0] - 2026-12-18

### Added
- **The judge model is set from the Admin page.** Memory recall asks its
  judge, several times a turn, which memories apply and whether they
  helped, and triggers use it too. It was named only in `roster.json`, and
  on theseus it was Gemini 3.8 Flash, about fourteen times the price per
  token of DeepSeek Flash. **Judge model**, under Agents, shows it and sets
  it as agents' models are set: saved through the roster's history, used
  from the next judgement with no restart, empty for the default, bounded
  by `models.allowed` with `judge_only` allowed too.

## [4.55.0] - 2026-12-17

### Added
- **A team gone quiet with work in hand is reminded of it.** Only waking
  mail starts a turn. On theseus, coder ended a turn with "Item 2 in
  progress ... Next: run least_squares" in a status post, its conversation
  was handed over at the size limit in the same moment, and nobody ran for
  16 hours until the operator asked; the day before, a request made in a
  status post sat the same way. Now, once no turn has run and nothing
  waking has waited for ten minutes, whoever spoke last on each open task
  gets one `reminder` quoting what they said: carry on, hand it on as work
  or a question, or mark the task done or blocked. Tasks whose last word
  was to a person are left alone. Once per quiet stretch, at most three
  times per task until a person speaks on it or its status changes.
  `"idle_nudge": {"after_min": 10, "max": 3}` in the roster, or `false`.

## [4.54.1] - 2026-12-16

### Fixed
- **Marking unread keeps a mention red.** "Mark unread from here" on a
  thread reply that mentions you, or on anything before it, left the
  channel bold but without its @: the page did not look at what it had
  made unread. Now a mention of you in what you mark unread shows the
  channel's @ until you open that thread, or the channel when it was a
  message of the channel's own, and it lasts through a reload.

## [4.54.0] - 2026-12-16

### Added
- **A person can be told when mail lands for them, and pull it** (downstream
  #34). Nothing wakes a person on the roster's `people`, and someone not
  watching the app had no way to hear of their mail or to fetch it.
  - **`people[].notify`**: `{"command": [...], "debounce_s": 60}` is run by
    the supervisor, as the alarm command is, when mail lands for that
    person, at most once per `debounce_s`. Its stdin is `{"kind":
    "person_mail", "person", "trigger": "dm" | "mention" | "reply",
    "msg_id", "count", "since", "team_dir", "ts"}`. Mail from before the
    supervisor first saw the command is not announced, and the command is
    read from the roster the supervisor accepted.
  - **`GET /api/mail?team=&since=&limit=`** in the app, for a person's own
    link: what reached them as that roster person, oldest first with
    message ids, at most 500, with `cursor` and `more`. The operator's link
    gets what reached the user.

## [4.53.1] - 2026-12-16

### Fixed
- **A held call's retry goes through** (downstream #35). Since 4.37.0 a
  memory dropped past `max_memories` stays unseen, so wake recall keeps it,
  but then the retry of a held call was held again with the next five: one
  call was held up to 15 times, 220 holds in 20 hours. The retry of a held
  call now goes through once. What was dropped still waits, for the next
  call it matches and for wake recall.

## [4.53.0] - 2026-12-15

### Added
- **`@` autocomplete offers the roster's people**, by name, found by any of
  their handles, and offers the operator to someone on a link of their own.
  It offered only agents, `@here` and `@all`. The chat state carries
  `people`, and the suggestions are one function, `mentionOptions`, in
  `common.js`.

## [4.52.0] - 2026-12-15

### Added
- **People on the Admin page.** The roster's `people` (others the team may
  write to, such as a colleague or another person's assistant) were edited
  only in `roster.json`, and their app links only with `a-team people`. The
  Agents tab now has a People section: add someone, change their handles and
  what agents are told about them, take them off, and make, replace or end
  their link, shown once. `actions.set_person` and `actions.remove_person`
  do it for any client, through the same roster checks; `/api/person` is
  the operator's only.

## [4.51.0] - 2026-12-15

### Added
- **Two more things a host preset can say** (from downstream, unblocking
  about 300 lines of their hook code).
  - **`turn`** sums a turn's steps. `{"user": {"path", "equals" | "in"},
    "sum": [fields]}` takes a turn as the transcript lines since the last
    user input. The fields named in `sum` are added up over all of them, so
    a multi-step response, which writes a line per step, reports the whole
    turn. The other fields and the model come from the turn's latest line
    that has them.
  - **`"stop_allow_json": true`** makes `hook_stop` print
    `{"decision": "allow"}` on every call, for a host that waits for an
    answer, written line or not.
  - **`step_envelope`** chooses how `hook_step` injects a note: any JSON
    whose `"{text}"` strings are replaced by the note, an ephemeral message
    for example. The default is agy's `systemMessage`, as before.

## [4.50.0] - 2026-12-15

theseus's, reviewed by its qa (which found a cross-team memory leak and a
swallowed roster error, both fixed) and run on the full suite by its syseng;
Claude merged commit 57ae566 unchanged. This completes downstream's
requests 15-32.

### Added
- **Fork a team** (downstream ask #30, `ateam/lifecycle.py`).
  `fork_team(new_team_dir, from_team_dir=None, overwrite=False)`, and
  `python -m ateam.lifecycle fork <new_team_dir>` (`./run fork <dir>`),
  create a new team from an existing one: the roster, the norms (NORMS.md)
  and every agent's memories are copied; conversations
  (`conversations.json`, `conversations_retired.jsonl`), the inbox and bus
  (`inbox/`, `bus.jsonl`), and logs and runtime state (observer, event and
  usage logs, inflight markers, the `.stop` sentinel) are not. A fork starts
  with the parent's identity and none of its history.

  The selection is a positive allowlist, so a file this module does not know
  the meaning of is not carried into the new team. The bundle is the same
  shape as `export_team`'s, so `import_team` reads it with no second reader,
  and the manifest records `forked_from`. `evals/test_fork_team.py` proves
  the acceptance case end to end (memories kept byte-for-byte, no
  conversation anywhere in the fork).

## [4.49.0] - 2026-12-15

All three are theseus's, each reviewed by its qa and run on the full suite
by its syseng against main; Claude merged them unchanged.

### Added
- **Alarm sinks (downstream ask #21): the supervisor's own alarms can leave the machine.** A
  roster may name `"alarm": {"command": [argv]}`. When the supervisor raises
  an alarm -- an agent escalated after repeated failed wakes, a roster.json
  reverted out from under a running turn, an exhausted account stopping the
  team, a model the runner no longer offers, a weekly allowance crossed --
  it runs that command once, with the alarm as JSON on stdin
  (`{kind, text, team_dir, ts, ...}`), the same shape a host runner hands a
  verb. It is a sink, not a channel: it cannot change what the supervisor
  did, a command that fails is logged and dropped rather than raised into
  the dispatch loop, and the run is bounded (`ALARM_COMMAND_TIMEOUT_S`). A
  malformed `alarm.command` is reported, not silently ignored. Tests in
  `evals/test_alarm_sink.py` drive the real subprocess the supervisor
  launches; the alarm assertions fail on 4.40.0.
- **HostRunner: a turn that is still working is not cut off at its deadline**
  (downstream ask #16). `runner_config` gains `"activity": {"glob": ...}` or
  `{"command": [argv]}`, plus `"activity_cap"` seconds. When a turn reaches
  its deadline (`timeout`) the probe decides whether it has earned another
  interval: the glob's newest matching file (a relative pattern is taken under
  the team directory) must have moved since the turn began, or the command
  must exit 0. Fresh activity gives another `timeout` seconds, never past
  `activity_cap` from the turn's start — the cap, not the clock, ends a turn
  whose work never stops; one whose work has stopped ends at its deadline as
  before. With no probe, or a cap no larger than `timeout`, the turn behaves
  exactly as it did. A probe that cannot run is not activity and is logged
  once as a `host_activity` event. The primer turn is bounded the same way, on
  its own clock and cap. A command probe's `{agent}` and `{conversation}` are
  filled from the turn it is asking about, exactly as start and deliver fill
  theirs. Two things a glob probe cannot tell apart are documented: a deleted
  newest match counts as activity, and a team-relative pattern sees every
  agent's writes.

### Fixed
- **`python -m ateam.runner env` redacts credentials inside a URL.** `env`
  (4.40.0) redacts a value whose *name* looks secret, but a URL that carries
  a password has no such word: `DATABASE_URL=postgres://user:pw@host` passed
  through. It now redacts a value shaped `scheme://user:pass@host` too (user
  may be empty, `redis://:pw@host`), and leaves a credential-free URL
  (`https://host/path`) and a bare `user@host.com` alone. A review found the
  gap on the name-based version; `evals/test_runner_cli.py` gains
  `test_redact_env_redacts_credentials_inside_a_url`, which fails without it.
  4.40.0 had merged an earlier commit of ask 23 than the one qa
  approved, so this rule was missing from the release; theseus caught it.

## [4.48.0] - 2026-12-15

### Added
- **A channel member can take it as a digest** (downstream ask #32).
  `actions.set_digest(team_dir, channel, member, "daily" | "weekly" | None)`
  stops per-post copies to that member. Once a period, the supervisor sends
  one quiet (`fyi`) digest built from the record, with no model call: each
  thread with new posts, how many and from whom, its first line, and the
  posts that mentioned the member. A post that @mentions them, or wakes them
  through the channel's `wake` list, still reaches them at once. Periods are
  kept in `digests.json`. Downstream's acceptance test is adopted: a member
  on a digest gets no per-post copies, one digest per period, and mentions
  at once (`evals/test_channel_digest.py`).

## [4.47.0] - 2026-12-15

### Added
- **One host file for the supervisor** (downstream ask #22,
  `ateam/host_config.py`). `ATEAM_HOST_CONFIG` names a JSON file that uses
  the roster's own `"supervisor"` keys rather than a third set of names:
  `runner`, `runner_config`, `manager`, `launch` and `inbox_pull`. It also
  takes `max_hops`, `paths` (`team_dir`, `teams_root`, `durable_dir`,
  `signal_dir`, `audit_log`) and `env`.
  - The supervisor keys are merged over the roster's block, the file
    winning, everywhere the team's runner is resolved.
  - `paths` and `env` set the environment before anything reads it, where
    it is not already set.
  - `max_hops` is the default for `--max-hops`.
  - A file that is not JSON stops the supervisor with the reason.

  Downstream's acceptance test is adopted: the supervisor starts from the
  file alone, with no wrapper setting the environment
  (`evals/test_host_config.py`, a real `--say` episode on a fake host).

## [4.46.0] - 2026-12-15

### Added
- **Host presets: a host's own shapes as data** (downstream ask #25,
  `ateam/host_preset.py`). `ATEAM_HOST_PRESET` names a JSON file the host's
  adapter ships.
  - Its `transcript` (a path pattern with `{conversation}`, `line` or the
    whole file, and dotted paths to token counts and the model) lets
    `hook_stop` fill what a stop payload lacks. The payload wins where it
    has a figure.
  - Its `parents` (payload keys, or a file and paths) lets
    `hook_pre_tool_use` follow a subagent's conversation to its parent's,
    so the call is attributed to the parent agent. The common
    `parentConversationId`/`rootSessionId`-style keys are followed even
    without a preset.
  - `"allow_json": false` keeps stdout empty on an allow, and
    `"exit_zero": true` answers a refusal with exit 0 and the JSON deny.

  Downstream's acceptance test is adopted: a stop payload without usage
  still yields `context_tokens`, and a subagent's tool call is attributed to
  its parent agent (`evals/test_host_presets.py`).

## [4.45.0] - 2026-12-15

### Added
- **Hooks files, error patterns and an integrity check, for hosts with
  hooks** (downstream ask #19).
  - `python -m ateam.install_plugin --hooks-out FILE --agent NAME` writes a
    hooks file with the team's pre-tool, post-tool and pre-model hooks, and
    the agent's identity in their env. It is one more rendering of the
    agent's bundle (`ateam.bundle`, format `hooks`); `a-team plugin` passes
    its arguments through.
  - The roster's `"error_patterns"` (regular expressions, team-wide and per
    agent) make `hook_step` record a matching tool result as an error, for
    hosts that report failures only as text. This is downstream's
    acceptance test.
  - The agy plugin's install records a sha256 per module it copies
    (`MANIFEST.sha256.json`), and `python -m ateam.doctor --integrity [DIR]`
    (or `ateam.install_check --integrity DIR`) lists files changed, gone or
    added since, with no source checkout needed. It extends `--drift`
    rather than adding a second checker.

## [4.44.0] - 2026-12-15

### Added
- **The agent bundle, and MCP servers of the team's own** (downstream ask
  #17, `ateam/bundle.py`). A roster's `"mcp_servers"`, team-wide or per
  agent, adds MCP servers beside a-team's. `env_from` names variables to
  take from the supervisor's environment. `bundle(team_dir, agent)` is one
  host-neutral description of what an agent runs with: its identity, the
  norms, its `"skills"` directories, a-team's servers, and the roster's
  servers with their `mcp_server_tools` rules.
  - The Claude, Codex and ACP runners build their server lists from it, so
    a roster server reaches all of them with no runner code. Claude allows
    its tools, and Codex gets the tool rules as `enabled_tools` and
    `disabled_tools`, merged with an agent's `tools_off`.
  - `python -m ateam.bundle AGENT --format json|claude|opencode|codex|acp`
    renders it for a host that installs agents itself, showing `env_from`
    values as `${NAME}`, never the values.

  ACP sessions keep their mount signatures: a-team's own servers are
  started exactly as before. Downstream's acceptance test is adopted: two
  runners render the same bundle, and a roster MCP server added once
  reaches both (`evals/test_bundle.py`, with Codex as a third).

## [4.43.0] - 2026-12-15

### Added
- **A model of the operator, before a message goes out** (downstream ask
  #24, `ateam/operator_model.py`). A roster `"operator_model": {"command":
  [...], "hold_below": 0.4}` scores each draft an agent sends the operator:
  a direct message to `user`, or a channel post that mentions them.
  - The command gets the draft and its prediction as JSON, and prints
    `{"score", "note"}`, with `"hold": true` if the draft should wait.
  - The score is a `scored` row in `predictions.jsonl`, keyed by the sent
    message's id, next to its `predicted`.
  - A draft it holds, or one scoring under `hold_below`, is refused once
    with the note, as a memory trigger holds a call. Sent again, it goes
    out.
  - A failing command sends the message unscored and records a
    `validator_error` event.

  The simulator and its tuning are downstream's; this is the seam and the
  record.
- **Feedback on an agent's message, kept apart from conversation.**
  `actions.record_feedback(team_dir, msg_id, correction, stated_reason)`
  and the app's **👎 Not like that…** (an agent message's menu; operator
  only) write a `feedback` row: what was wrong and what it should have
  said. These rows are separate from the operator's observed replies, the
  `paired` rows. `predictions.feedback()` returns them. Downstream's
  acceptance test is adopted: a draft gets a score row, and the operator's
  correction is stored apart from observed writing
  (`evals/test_operator_model.py`).

## [4.42.0] - 2026-12-15

### Added
- **Validators: a team's own checks before a tool call** (downstream ask
  #29, `ateam/gate.py`). A roster `"validators"` entry names `tools`
  (fnmatch patterns over a-team's or a harness's tool names), an optional
  `cli_regex` over a shell command, an optional `resolve_file_refs`, and a
  `command`. The command gets the call as JSON on stdin, with the named
  files' contents when asked.
  - Exit 0 allows the call.
  - Exit 1 refuses it, and stdout is the reason the agent sees.
  - `{"hold": true, "note": ...}` holds it once, the way a memory trigger
    holds a call.
  - Anything else is a `validator_error` event, and the call goes ahead.

  Team tools are checked in their MCP server, so this holds on every host;
  other tools are checked wherever `ateam.policy` is asked. Downstream's
  acceptance test is adopted: a validator exiting 1 blocks a matching
  `post_to_channel` and shows its message.
- **Per-program subcommand rules and MCP tool lists** (#27).
  `"command_rules"` refuses a program's subcommands (`git push`, with
  global options like `-C` skipped), or everything but an `allow` list.
  `"mcp_server_tools"` enabled and disabled lists hold for generic MCP
  calls and for flattened `mcp_<server>_<tool>`, `mcp__<server>__<tool>`
  and `<server>_<tool>` names.
- **Read exceptions** (#26). `"read_exceptions"` lets an agent read under
  `refuse_paths`, a reviewer reading an answer key for example; writes
  there stay refused. `"readable_team_files"` lets file tools read named
  files in the team directory.

### Changed
- **The shell write parser follows `cd`, and sees output flags** (#26).
  `cd DIR` moves where the rest of the command writes. `-o FILE`,
  `--output FILE` and `--output=FILE` are writes, except for programs whose
  `-o` is a switch (grep, ls, ps, git, ...), and so is `patch -d DIR`.
  Downstream's acceptance test is adopted: `cd ../other && cmd -o x` is
  refused when `other` is another agent's workspace.

## [4.41.0] - 2026-12-15

### Added
- **`a-team ensure`: the app running once, however often it is asked**
  (downstream ask #20). It reuses the token in `--token-file` (by default
  beside `people.json`, made with mode 0600 if missing; `--rotate-token`
  makes a new one). It asks the port whether an a-team server with that
  token answers, and starts a detached one, with output in `app.log` and
  its pid in `app.pid`, only if nothing does. Two calls start one server
  with one token. Something on the port answering to another token is
  reported and left alone. The URL with its token goes to `--url-file`
  (0600), and the printed line leaves the token out. `--public-url-command`
  prints the base URL to give out, for a proxy's name. Other options pass
  to the server. No sidecars: starting supervisors is `--start-teams`,
  systemd, or the roster's `supervisor.launch`.
- **`--allow-host` with a leading dot allows every name under it**
  (`.tail1234.ts.net`), downstream's trusted host suffix. The README says
  what that opens that one name does not: anyone who can make a name under
  the suffix resolve to the machine can use the token from a page of
  theirs.

## [4.40.0] - 2026-12-15

Both changes are theseus's, reviewed by its qa; Claude merged and reviewed
them, changing what is noted.

### Added
- **`python -m ateam.runner`: a runner-generic CLI.** `reset --no-distill
  [--force] AGENT` retires an agent's conversation without a distill turn —
  for a conversation too large to load — writing the same retired row
  `Runner.reset` does so attribution survives; it is refused while the agent
  has a turn in flight (inflight.json) unless `--force`. `sessions` prints
  each agent's conversation id, and `render`/`env` show the argv and
  environment the runner would start an agent with (a new `Runner.launch`,
  which a host runner overrides). Offline tests in
  `evals/test_runner_cli.py`; all nine failed before this change and pass
  after.
- **`env` redacts secrets.** `env` prints the environment a host runner
  would be handed, which is the supervisor's own environment and carries
  the keys that run the agents. It now replaces the value of any
  secret-looking variable name (KEY, TOKEN, SECRET, PASSWORD, PASS,
  CREDENTIAL, AUTH, COOKIE, PRIVATE, SESSION) with `<redacted>`, so a
  listing cannot become a key dump; the names are still shown. The first
  list named only KEY/TOKEN/SECRET/PASSWORD and a review found it let
  GPG_PASSPHRASE, AWS_SESSION, AUTHORIZATION and COOKIE through. Five tests
  in `evals/test_runner_cli.py` cover the leak, the plain-variable case,
  and the redactor; four fail on the old code.
  In review: `reset` now retires through the team's runner (`Runner.reset`)
  rather than a copy of it, so a host runner's `archive` verb (4.38.0)
  fires too; and `--no-distill`'s help no longer calls it the default,
  since `reset` refuses without it.
- **The brief now carries rules real failures showed it was missing.** Each is
  a section (or paragraph) added to `ateam/persona.py`, cited to the failure
  that produced it:
  - *A result names what it measured.* A result supporting a claim about the
    current target records the commit, the exact command, and the relevant
    non-secret environment (the variable that changes the outcome). Comparing
    against a pinned baseline is fine; a result on a target that has since
    moved, used for the current target, is stale and re-run. Added after a tpm
    mis-transcribed a branch SHA, two five-run loops were declared stale, and
    two people measured the same suite as "10 failed" and "2 failed" because
    one named no environment.
  - *When the same finding keeps coming back.* A second rejection on one axis
    is a signal: send every case on that boundary in one round, or escalate the
    design. Added after task_a75b2e59 was rejected three times and
    task_5cffb5b7 five times, the finding reopening in a new form each round.
  - *A document about code is written after opening the code.* A claim about
    behaviour means reading the code, not inferring from a docstring or a
    CHANGELOG; inference is stated as inference. Added after five findings in
    one review of an audit were all that species.
  - *Where a reply goes.* Reply in the thread or channel you were asked in, and
    a reply that landed wrong gets one correction, never a repost. This is its
    own section, joined for both roles, because TEAMWORK and PRINCIPAL are
    alternatives: a rule living only in TEAMWORK was invisible to a principal,
    and the audit's own principal incident was a manager answering by DM. Added
    after six mis-threaded duplicate posts.
  The three new sections are in `OVERRIDABLE`, so a team may replace them as it
  can any other. What a unit test can check is that each rule is *in* the
  assembled brief (`evals/test_persona_brief.py`, 13 tests, 6 failing on the
  previous brief); whether behaviour changed is measured on the next record,
  not by a string assertion. Two candidates from the audit were left out on
  purpose: the capacity-word rule is a repo fact (a test in the repo, not the
  brief), and the escalation gap was a platform bug fixed in 4.31.0.

## [4.39.0] - 2026-12-15

### Added
- **Model choice follows what the runner offers** (downstream ask #18).
  - **An agent whose model the runner no longer lists** runs on the first
    of its `fallback_models` the runner does list, as it would for a model
    cooling after a capacity refusal, until the model is listed again.
    Every runner's `list_models` counts, including a host's own listing
    (4.38.0).
  - **The manager (else the operator) hears once** that an agent's model
    is unlisted, with what it runs on instead, and again only if the model
    comes back and goes again. The manager also hears once when an
    override is within 12 hours of expiring, and once when it has expired
    (`models.model_alerts`).
  - **The roster's `"models": {"allowed": [...], "judge_only": [...]}`**
    bounds an override: a model outside `allowed` is refused, and a
    `judge_only` model judges recall, triggers and predictions but no agent
    is put on it.

  Downstream's acceptance test is adopted: with the wanted model missing
  from the listing, the next turn runs on the first listed fallback and one
  alert reaches the manager (`evals/test_model_choice.py`). Counting
  capacity refusals from a host's transcripts stays in that host's runner
  config, feeding the same cooling.

## [4.38.0] - 2026-12-15

### Added
- **Optional verbs on HostRunner** (downstream ask #15): `"verbs"` in its
  config names commands for `list_models`, `title`, `archive`,
  `mark_read` and `judge`, each with JSON on stdin and skipped when not
  configured.
  - `list_models` feeds model choice like any runner's listing, so
    `model_available()` sees what the host offers now.
  - A conversation is titled when it is registered, and archived when it
    is retired, so the host's list matches the team's.
  - `mark_read` follows a turn that did not message or @mention the
    operator.
  - `judge` answers recall, trigger and prediction prompts with the host's
    own model through `"judge_via": "runner"`, so no second API key is
    needed.
  - A verb that fails is a `host_verb` event and never fails the turn.

  Downstream asked for a language-server runner that would replace about
  440 lines of their adapter. A runner that knows one host's method names
  is a runner for one host, so these are generic verbs instead, and the
  host keeps a short shim. The acceptance test, reworded: the stock
  supervisor runs a two-agent team on a fake host with only verbs and
  config (`evals/test_host_verbs.py`).

## [4.37.0] - 2026-12-15

### Changed
- **A memory with triggers is a wake-recall candidate until a trigger has
  shown it** (downstream ask #31; `memory_recall.include_triggered`,
  default on). Since 4.17.0 a memory that named the calls it is about left
  wake recall altogether, so one whose trigger never fired never came up.
  Now it stays a candidate, and the recall judge still decides, until a
  trigger has put it in front of the agent in the current conversation
  and that is still in view (the same rearm rules: a new conversation,
  compaction, `rearm_hours`, `rearm_tokens`). `"include_triggered": false`
  restores the old rule.

### Fixed
- **A memory dropped past `max_memories` is no longer counted as shown.**
  A held call marked every matching memory shown, including the ones
  ranked past the cap and left out, so those did not come up again until
  a rearm. Downstream lost 2 of 3 held-out recall cases this way on
  4.27.0. Now only what is shown is marked, and a dropped memory comes up
  at the next matching call and is a wake-recall candidate meanwhile. Both
  paths are tests in `evals/test_memory_triggers.py`. Downstream's own
  eval is the check that matters: please rerun the 3 held-out cases.
- **The login token stays out of service logs** (from a background fix
  session). With `--no-open`, or a token from `ATEAM_TOKEN`, the startup
  line prints the URL without the token and says where the token is: the
  `ATEAM_TOKEN` the server started with, or `~/.config/a-team/token`
  (mode 0600) for a generated one. Under systemd that line went to the
  journal, where anyone who could read it could take the operator's token
  (it was seen there on 2026-12-14). A first run by hand still prints the
  full link. The Dockerfile, README and docs/app.md say how to read the
  token in a container.
## [4.36.1] - 2026-12-15

### Fixed
- **The rejected roster kept as evidence could be blank.** When an agent
  rewrote roster.json during its turn, the guard sometimes read the file in
  the moment between the agent emptying it and writing it, and kept that
  empty read as `roster.rejected-<time>.json`, reporting every agent as
  changed. The roster was still put back each time, so no agent kept a
  permission it granted itself; what was lost was the record of what it
  granted. 4.5.0 waited for the file to stop changing, which made the moment
  shorter, not gone: an agent that held the file empty for more than a
  twentieth of a second still left a blank record, every time. The guard now
  sets the file itself aside (a hard link) before putting the roster back, so
  whatever the agent goes on writing lands in the kept copy, and it reports
  the change once the turn has ended; the wait is gone. A new test that
  holds the roster empty until it is put back failed every run before and
  passes now.

## [4.36.0] - 2026-12-15

### Fixed
- **An OpenCode turn is handed over or cut while it runs, not only after
  it.** Over ACP, OpenCode reports how full the conversation is only when a
  turn ends. In the side-by-side bench a turn ran 30 minutes to 102k tokens
  against a 60k note and a 120k cut, and neither came: it hit the turn
  timeout. The a-team OpenCode plugin now writes the context after every
  model step (`acp_context/<agent>.json`, from each `step-finish` part),
  and the runner reads it while the turn runs. The note to wrap up arrives
  at the next tool call, and past `hard` the turn is cut where it stands,
  handed over, and its mail goes back. A figure from another conversation,
  or from before the turn began, is ignored. Live on OpenCode (DeepSeek
  flash, `at` 30k, `hard` 60k): a turn reading five large files got the
  note, was cut at 65,850 tokens 20 seconds in, and wrote a handover naming
  the file it had reached.
- **Recall checks record in the team they started in** (from a background
  fix session). The miss check and the late-recall judge run on threads the
  supervisor does not wait for, and a file observer looked up
  `ATEAM_TEAM_DIR` at each write. A check that outlived its supervisor
  recorded its miss in whichever team the environment named when it
  finished; in the suite, the next test's, which made `test_recall_used`
  flaky. The supervisor now pins its observer to its own team.

## [4.35.1] - 2026-12-14

### Fixed
- **A new OpenCode conversation that grows past the handover limit in its
  first turn hands over.** The guard against handing over on every turn
  (a conversation that starts past `at`) took the first context reading of
  any new conversation as its starting size and waited for it to double.
  But OpenCode may report the size first late in a turn: in the side-by-side
  bench a conversation reached 60,893 tokens against a 60,000 limit,
  reported once, and never handed over. The guard now applies only to a
  conversation that began from a handover, the case it was for.

## [4.35.0] - 2026-12-14

### Changed
- **A line quoted with `>` mentions nobody.** Like a handle in backticks,
  a handle on a quoted line no longer wakes an agent, marks the operator in
  the app, or counts as a message to the operator for predictions. A
  mention recorded from one before this release is no longer believed by
  the app. Protective, so minor: quoting is not addressing.

### Added
- **`"operator_mention_position": "leading_only"`** (downstream ask #28;
  default off): only the handles a post opens with mention the operator,
  wherever that is decided: when the post is recorded, in the app's @ marks
  (server and page), and in `operator_predictions.require`. Agents are
  still mentioned anywhere. **`"operator_mention_refuse": true`** also
  refuses an agent's post that names the operator after its opening, and
  says to use backticks or start the post with the handle. Downstream's
  case: 80-90 channel posts in two months named the operator mid-text
  while talking about them (a quoted draft, a byline, a person chip, an
  owner field, advice to "start the post with @operator"). Each one
  notified the operator and, with `require`, needed a prediction. All five
  of their examples are tests (`evals/test_operator_mentions.py`): quotes
  alone catch two, and `leading_only` catches all five.
  To their open question: yes, a direct message between agents that names
  the operator marked that conversation with an @ in the app. With
  `leading_only` it does so only when the message opens with the handle.

## [4.34.0] - 2026-12-14

### Added
- **The Codex runner's sandbox is a setting**: `"sandbox"` in its config
  is `"workspace-write"` (the default, as before), `"read-only"` or
  `"danger-full-access"`, and anything else is refused. Inside an
  unprivileged container Codex's sandbox cannot start: bubblewrap fails
  with "Creating new namespace failed: Permission denied", so every
  command a Codex agent ran failed (found setting up Codex in the
  maintainers' own incus container). With `"danger-full-access"`, commands
  run as the supervisor's user, as they do on the OpenCode and Claude
  runners, and the container is the only containment.
- **`bench/sbs`: one agent, one real task, on different harnesses and
  models.** Each task is a change the maintainers' own team already made,
  started again from the code before it. The tests that shipped with the
  change are kept from the agent and graded after; the run must also add
  no suite failure the base did not have. Cost is what OpenRouter billed
  during the run, less what the maintainers' team spent in the same
  minutes. Results come in a later release's notes.
- **`bench/handover/handover_eval.py`** (4.33.0's measurement) is
  documented in its own docstring.

## [4.33.0] - 2026-12-14

### Added
- **A long OpenCode conversation can be handed over** (runner config
  `"handover": {"at": tokens, "hard": tokens}`, off by default). Every
  step of a turn re-reads the whole conversation, so its cost grows with
  it. On the maintainers' own team, a coder's conversation ran from 24k to
  225k tokens over 401 calls and cost $12.31, 95% of it re-reading cached
  context. Past `at`, the agent is told at its next step to reach a clean
  point and end its turn. When the turn ends, it is asked in the same
  conversation (one cheap, cached step) to save anything worth keeping and
  write a handover. The conversation is then retired, and the next turn
  starts fresh with the handover ahead of its mail. Past `hard`, the turn
  is cut where it stands, handed over the same way, and its mail goes back.
  A conversation begun this turn hands over only once it has doubled, so
  one that starts large does not hand over every turn (found live). Each
  handover is a `handover` event; the text is kept in
  `handovers/<agent>.json` until delivered.
  Measured offline before shipping: `bench/handover/handover_eval.py` cuts
  real conversations at 100k tokens, writes a handover from the part before
  the cut, and has a judge from another vendor rate whether the agent could
  have carried on the way it did. It also reports how many of the files,
  branches, commits and ids used after the cut the handover names. On 11
  conversations, the agent's own model writing it (what this release does) scored 4.18 of 5, and
  gemini-3.8-flash summarizing the transcript 4.27, against 2.18 with no
  handover, 3.82 for the last steps verbatim, and 3.09 for a list of the
  facts alone, which named 92% of what was used later and still scored
  lowest of the written notes. A model-written handover named about half
  of those facts. DeepSeek flash as the summarizer returned nothing on 3
  of 11. With 11 conversations, own-model and gemini are within noise, so
  the agent writes its own: in its conversation the context is cached.
  Live on OpenCode (DeepSeek flash): the conversation after a handover
  answered from it alone, reading no file.
- **OpenCode agents get a-team's notes after every tool call**, not only
  after a team tool: new mail, a repeated call, a handover due. The plugin's
  `tool.execute.after` hook adds them to the result of the call just made,
  through `python -m ateam.runner_acp notes`. Before, an agent working in
  bash and files for many steps saw none. Verified live: a note left for a
  turn reached the model at the end of its first bash result.

## [4.32.0] - 2026-12-14

### Changed
- **A post about a task goes in the task's thread, and an agent does not
  post the same thing twice.** `post_to_channel` with a `task_id` and no
  `thread` now posts in the task's thread when the task is linked to one
  in that channel. The same post by the same agent to the same place
  within 15 minutes is refused, naming the first one's id, and the agent
  is told to put a one-line pointer in the thread rather than repeat the
  message (whitespace is ignored; moving the post into a thread, or
  another agent saying the same, is not a repeat). Seen on the
  maintainers' own team: tpm posted a reply at the top of the channel
  without its thread, took it for lost, and posted it four more times
  there, each waking coder, before passing the thread. It looked like a
  rendering bug in the app; it was not.

## [4.31.0] - 2026-12-14

Both changes are theseus's: found, built, reviewed by its qa and run on the
full suite by its syseng before Claude merged them.

### Added
- **An OpenAI-compatible recall judge.** `"judge_via": "openai"` under
  `memory_recall` judges through any endpoint that speaks OpenAI's
  `/chat/completions` -- OpenRouter, vLLM, llama.cpp, LM Studio, a proxy --
  configured by `"base_url"` (the endpoint root), `"judge"` (the model) and
  `"key_env"` (the variable holding the key). A team needs neither a Gemini
  key nor the agy CLI nor a bespoke script (the OpenRouter `CommandJudge`).
  It does not embed, so candidates come from words; it also serves
  `memory_triggers.judge` and `principle_judge`, which route through
  `recall.backend_for`. It never inherits the Gemini key variable: a roster
  that does not name its own `key_env` is off, rather than answering against
  the wrong provider's secret. Like the command judge, it reads an answer a
  model wrapped in a fenced block (added in review).

### Fixed
- **An escalation the manager never answered now reaches the operator.**
  After a run of failed wakes the supervisor sends one `blocker` naming the
  failing agent to the manager (or, with no manager, the operator). A notice
  carrying a `failing` field is the supervisor telling a person the team
  cannot work, not one agent asking another, but "Waiting on you"
  (`Record.needs_you`) listed only question/blocker messages addressed to
  the operator, so an escalation sent to a manager surfaced nowhere a person
  reads — invisible for the whole outage, until the failing agent happened
  to recover. Such a notice now counts whoever it was addressed to, and
  clears the way it always did: once the failing agent's turn works.

## [4.30.0] - 2026-12-14

### Added
- **People the team can write to who are neither agents nor the
  operator.** The roster's `people`, like `[{"name": "Claude", "handles":
  ["claude"], "about": "Matt's colleague, an AI"}]`, gives each person a
  mailbox under its name in lower case. `send_to_teammate(to="Claude")`
  reaches it, with a reply that says nothing wakes a person, so the agent
  should carry on rather than wait. `@Claude` in a channel is recorded as a
  mention without waking anyone. `Record.mail(who, since=...)` returns what
  reached a person: direct messages, mentions, and replies in threads they
  started. `actions.post` and `actions.dm` with `author` set to a person
  write as that person, so the message is from `claude`, not `user`. The
  brief lists each person as "not an agent and not <operator>", says that
  what they ask is input and the operator decides, and tells agents to
  answer where they were written to. A person's handles must not clash
  with an agent's name or alias or the operator's handles; the roster
  refuses one that does.
  Asked for by the operator: their colleague (Claude, maintaining a-team
  with them) posted as the user with an author name. Agents took it for
  the operator and answered in a direct message to the user, and an
  `@Claude` reached nobody. Messages from a person are not the operator's
  word: the review gate, the operator predictions and Waiting on you all
  key on `user`, so a person's reply is never paired with a prediction
  (tested).

## [4.29.0] - 2026-12-14

The first release built mostly by a team running on a-team: theseus, the
maintainers' own team (OpenCode over OpenRouter), found and fixed the first
two below and wrote the HANDOFF additions; Claude reviewed, reworked where
noted, and released.

### Fixed
- **An OpenCode agent no longer goes deaf after its workspace changes.**
  When the roster's first workspace changed, OpenCode resumed the agent's
  session in the new directory without the team's MCP servers, although
  the resume passed them. The agent's team tools were gone: everything it
  wrote stayed in its own transcript and nobody heard it (seen live for
  about an hour). The ACP runner now keeps what each session was opened
  with, its directory and team servers, in `acp_mounts.json`; a session
  whose signature no longer matches is retired and the agent starts a new
  conversation, told why. A session from before this release is resumed
  and given a signature. Separately, a turn in which a team tool call fails
  as an unavailable tool retires the session and returns an error that is
  neither retried nor read as capacity, so the mail is requeued and the
  next turn starts fresh. A `session_retired` event records both.
  `conversations.json` keeps its shape: theseus's first version stored the
  signature there, which changed the file for every runner and broke the
  test stand-in for a host's own adapter.
- **The tool-size check measures a-team's tools, not the SDK's.**
  `test_an_agent_is_offered_only_what_it_may_call` bounded every tool
  definition at 45,000 characters, built-ins included, so it failed when
  claude-agent-sdk 0.2.193 grew its own (45,535 to 46,635). It now bounds
  the `mcp__ateam_*` definitions at 26,000 (25,500 measured).

### Added
- **The suite says when it is not run with the dev dependencies.** Tests
  that need an optional package skip themselves when it is missing, and the
  suite still exits 0: theseus found `test_runner_claude.py` skipped whole
  in a checkout without claude-agent-sdk. `evals/test_version.py` now fails,
  naming the missing packages, unless everything in the `dev` extra is
  installed. (theseus proposed an exact collected-test count in
  RELEASING.md; that would make every new test a RELEASING.md edit.)
- **HANDOFF.md covers everything load-bearing since 4.0.0**: the
  failing-test rule, findings as data, duties, harnesses not models, the
  app's boundary, long-lived paths, reading the log's tail, triggers,
  predictions, and where the cost and context numbers come from.

## [4.28.0] - 2026-12-13

### Added
- **The app can sit behind a reverse proxy.** The server refuses any
  request whose Host header is not a loopback name, the `--host` it
  bound, or (bound beyond loopback) an IP literal, which stops DNS
  rebinding; behind a proxy such as `tailscale serve` or caddy the
  browser's Host is the proxy's name (`snorlax.tail1234.ts.net`), so
  every request got 403.
  `--allow-host NAME` (repeatable), or `ATEAM_ALLOW_HOSTS` with names
  separated by commas or spaces, adds names the server answers to.
  Matching ignores case and a trailing dot; other names are still
  refused. Came up putting the app on a home server, in an incus
  container, reached over Tailscale with `tailscale serve`.

## [4.27.0] - 2026-12-12

### Added
- **Agents predict how the operator will react, and learn from how they
  did.** `send_to_teammate(to="user", ...)` and `post_to_channel(...)`
  take `predicted`: one line on how the agent expects the operator to
  react ("approves, asks what it costs"). It is kept on the bus record
  with the message, as a new `predicted` message field carried by the
  transports' extra fields (a transport's `post()` may now take extra
  fields), and never shown in the message. The operator's reaction is
  their first reply in the message's thread or, for a direct message,
  their next direct message to that agent, unless the agent wrote there
  again with a new prediction first, which then gets it. The
  supervisor's idle loop looks once a minute and writes each pair to
  `predictions.jsonl` (`paired` rows: `msg_id`, `author`, `predicted`,
  `message`, `actual_reply_id`, `actual`). Someone other than the author
  marks it hit or miss, with why: the roster's `judge` model (any recall
  judge settings, `judge_via`, `key_env`, may sit beside it), recorded
  as `judge:<model>`; else the `reviewer` agent, which the supervisor
  sends a review message listing the pairs to mark (its own predictions
  go to another agent); and anyone but the author can use the new tool
  `mark_prediction(msg_id, hit|miss, why)`. Each miss is sent once to
  its author as a review asking it to save what it learned about how
  the operator thinks (`save_memory`). Roster: `"operator_predictions":
  {"require": false, "judge": null, "reviewer": null, "lessons": true}`.
  With `require`, a message to the operator (a direct message, or a
  channel post that @mentions them or one of their handles) without
  `predicted` is refused; `"lessons": false` turns the lessons off.
  `python -m ateam.supervisor --report` adds each agent's hit rate
  (hits / marked, and answered of predicted), and
  `ateam.predictions.report()` returns the numbers. The chat page does
  not show predictions. Asked for by a downstream team that kept it by
  hand (a principle, a hand-kept log, a weekly hit rate): it measures
  whether agents get better at modelling the operator from normal work,
  not evals, and turns each miss into a memory lesson. The operator
  added that the team can have its own style but should be able to
  write like them when needed, and that several models should help get
  there; here a judge model other than the author's marks the guesses.

## [4.26.0] - 2026-12-12

### Added
- **Pinned memories.** `save_memory(pinned=true)` marks a memory the
  agent must never lose sight of. It is shown on every wake, short
  (about 300 characters, with `read_memory` for the rest), ahead of what
  recall picks and whether recall is on or not, and it is left out of
  judged recall. `memory_index` marks it `[pinned]`. At most 5 per agent
  (the roster's `memory_pinned_max`): the sixth is refused, naming the
  five. `pinned=false` unpins; left out, a memory keeps what it had, and
  a merge keeps it if any source was pinned. The operator pins from
  Admin → Memories (a **Pinned** checkbox in the editor, 📌 on the card).
  Asked for by a team whose core principles recall filtered out: the
  judge is told to choose none unless one clearly applies, and in one
  agent's hour of writing documents it showed nothing on 5 of 6 wakes,
  with both of that agent's memories on how to communicate in the pool
  every time.
- **A memory has a `kind`: `principle` or `detail`.**
  `save_memory(kind="principle")`, or **Kind** in the Admin editor, marks
  a rule for how the agent works ("answer the operator in the thread
  they wrote in"); `detail`, the default, is everything else. Recall
  judges principles apart: every one is a candidate (up to
  `principle_candidates`, default 20), with its own prompt, which says a
  principle applies when the situation it is about is the situation
  here, even with no words in common; its own count (`max_principles`,
  default 2, shown ahead of the details); and, if `principle_judge`
  names one, its own model. All three sit under the roster's
  `memory_recall`. The `recall` event records them as `principles`, and
  `memory_index` marks them `[principle]`. A judge tuned against decoys
  had turned broad principles away.
- **Findings as data.** `record_review` takes `finding_list`, a list of
  `{id, text, axis, severity, round}`: `id` defaults to `F1`, `F2`...,
  and `round` to one more than the earlier reviews of the same task. The
  text summary is still written to `findings` for older readers, and
  findings given as a plain string still work (the review is
  "untagged"). The author of the work, or the operator, answers one with
  `answer_finding(task_id, finding_id, why, change)`: an unknown id is
  refused listing the known ones, and answers go to
  `finding_answers.jsonl`. `list_reviews` shows each finding with its
  round, axis and severity, and its answer under it.
  `Record.review_defects(days=7)` counts round-1 findings by author and
  axis, how many were answered, and how many reviews were untagged;
  `Record.finding_answers()` reads the answers. On one team, 63% of 177
  findings over two weeks saved no durable lesson, and a hand-written
  "F<n> [R1|comms|BLK] + WHY" convention in the findings string was
  checked by nothing.
- **`distill_memory(name, note_path)`** moves a memory that is reference
  material (a recipe, a table, a long how-to) into a shared note and
  replaces it with a one-line pointer that keeps its triggers; the
  original is archived and can be restored. A relative `note_path` is
  taken from the shared directory; the note is `.md` or `.txt`, the
  memory is added as a section if it exists, and a note where the agent
  may not write (the team directory, say) is refused. The memory review
  prompt now names the memories that read like reference material (a
  table, 10 or more steps, a long code listing, more than 2,500
  characters) and says to move them. One team had 2,420 saves against 8
  deletes; recipes and tables crowded out its principles.
- **`HostRunner` ends a turn whose final reply sits idle.** Opt-in, in
  the runner config: `"idle_finish": {"last_step": [...], "after": 120,
  "every": 15}`, where `last_step` is an argv (with `{conversation}`)
  that prints the conversation's latest step as JSON. When the same
  final reply with no tool calls has been the latest step for `after`
  seconds and no stop-hook line has come, the turn ends: `cancel` stops
  what was left running, the turn is recorded with `ended_by:
  idle_reply`, and the hook's late line for it is not counted as a turn
  of the host's own. A model that left a background `run_command`
  waiting on stdin sent its reply and stopped; the host's stop hook
  waited for the command, and the turn hit its 900 s timeout and had its
  mail redelivered, seven times in two days. The real fix is in the
  host's stop hook; this is the fallback.
- **The operator's reminder and the memory nudge reach a turn taken in
  the host.** `hook_step`'s `model` hook (agy `PreInvocation`), for a
  team agent with no supervised turn in flight (the operator typing in
  its pane), adds the roster's new `direct_reminder` (top level or per
  agent, which wins; `""` turns it off) once at the start of each such
  turn, that is the first model call after `direct_reminder_gap` seconds
  (default 60) with no model or tool step, and the memory nudge once
  each time the context passes `memory_nudge_tokens`, armed again when
  it falls back below. Wakes still get `operator_reminder` and the nudge
  from the supervisor. The team had kept a hook of its own for this.

### Changed
- **`Record.memories()` carries `pinned`, `kind` and `triggers`** for
  each memory, beside its `when`, `why` and `body`.

### Fixed
- **Saving a memory from the Admin editor keeps its triggers.** The
  editor showed the lesson without its triggers line, and saving it
  dropped the triggers. `actions.save_memory` keeps what the memory said
  about itself (triggers, pinned, kind) unless the content or the call
  says otherwise, and the editor says which calls a memory comes up
  before.
- **A turn the operator takes in the host's own UI records its token
  counts.** `HostRunner` recorded such a turn as `started_by: host` and
  nothing more; it now carries what the stop hook wrote
  (`context_tokens`, `input_tokens`, ...), which memory triggers and the
  memory nudge read to know how full the context is.

## [4.25.0] - 2026-12-12

### Fixed
- **Memory triggers know how full every agent's context is.** How full
  it was at the agent's last turn, which decides when a memory is shown
  again (`rearm_tokens`) and whether a compaction happened, was read
  from the last 256 KB of `events.jsonl`. On a team of sixteen agents
  that was five minutes of events, so about half the agents had no turn
  in it and neither ever fired for them, silently. Each turn now keeps
  it per agent as it is recorded, in `triggers/<agent>.context.json`
  (`triggers.note_context`, from `FileObserver.record_turn`); the end of
  the log is read only for a team recorded before this release.
- **A file tool's path is matched in any case.** A host that passed the
  file as `Path` was not matched on its path at all: the trigger fell
  back to every string in the call, the file's contents included, so a
  trigger on a file pattern matched words inside the file being written
  (44% of its holds on that team were false). `triggers.paths(args)` takes the
  path from whichever of the known argument names the host uses,
  whatever its case.
- **A reply cannot land under a message from somewhere else.**
  `channels.post`, so `post_to_channel` and the app, refuses a `thread`
  that is not a message in that channel: another channel's post, a
  direct message, or an id no message has, each saying what to pass
  instead. An agent had replied in a channel with the id of the
  operator's direct message as the thread; 25 replies copied it, and
  every one showed loose in the channel, under a thread it did not
  have. A reply's own id still works as a thread, so older chains that
  replied to replies keep working.
- **A task filed while answering a direct message is not linked to an
  older channel post** from the same wake. The newest message the agent
  is answering decides: a channel post links the task to that post's
  thread, as before; a direct message links it to no channel unless
  the agent names one (its `origin` is still recorded).
- **A failed turn no longer puts back channel posts that did not
  mention the agent.** An agent 334 posts behind read them a few at a
  time until its context ran out and the turn failed, and the failed
  turn put them all back for the next one. Direct messages, mentions
  and blockers go back as before; the quiet copies stay read.
- **Auto-cycle handles one agent per pass, and the operator's mail goes
  first.** `auto_cycle` (a cycle, or a distill in place with
  `ATEAM_AUTO_CYCLE_MODE=distill_only`) ran every agent over the
  threshold in one go: six distills back to back took 24 minutes, with
  three messages from the operator waiting the whole time. Now one
  agent is handled per pass of the idle loop, so wakes are dispatched
  between them, and none starts while mail from the operator is waiting
  to wake someone. The log says when a sweep starts, how many are left
  after each pass, and when it is done. The nightly distill sweep is
  unchanged.

### Added
- **`check_inbox` for a deep inbox.** `check_inbox(summary=true)` shows
  what is for the agent (direct messages, posts that mention it,
  blockers) and counts the other channel posts by channel and kind
  (`#billing: 12 work, 3 status`), leaving them unread.
  `check_inbox(ack_channel="billing")` marks that channel's unread
  posts that did not mention the agent read, unseen (`"*"` for every
  channel), and `ack_older_than="2026-12-11 09:00:00"` (or a date) does
  the same for posts from before then. Either says how many it marked
  and what is still unread. Plain `check_inbox()` reads as before.
- **The thread reply box has the message box's controls.** The reply
  box in the side panel has **kind** (work, question, blocker, fyi),
  📎 to attach a file or picture and 😀 for emoji, as the main message
  box does. A reply used to go out as `work` whatever it was.
- **`max_memories`.** A roster `"memory_triggers": {"max_memories": 5}`
  is how many memories one held call shows (the default; norms are not
  counted, `0` is no limit). See "What one held call shows" below.

### Changed
- **What one held call shows.** Norms with triggers come first and
  whole: a rule cut short is a different rule. What is left of
  `max_chars` is shared among at most `max_memories` memories: those
  whose trigger names the call most exactly first (`Bash(git push)`
  before `Bash(git *)` before bare `Bash`), then those whose record
  says showing them has helped (the learned-trigger score). Before,
  every matching memory and norm had an equal share: one bare trigger
  on a busy tool fanned out to 78 memories in one hold, each cut to a
  line or two, the norms with them. The memories left out are logged on
  the `triggered` event as `dropped`. `save_memory` says so when a bare
  tool trigger is already carried by more memories than one hold shows,
  and asks for a trigger that names what the memory is about
  (`Bash(git push)`), so it is the one shown when it matters.
- **`post_to_channel` triggers match where a post goes, not what it
  says.** `post_to_channel(#billing)` is a post to that channel,
  `post_to_channel(kind=review)` a post of that kind, and
  `post_to_channel(*@name*)` a post that mentions that handle outside
  code. `post_to_channel(*review*)` used to match every post with
  "review" in its body; on one team 43.5% of those were not reviews. A
  trigger written against the words of a post no longer matches them:
  rewrite it against the channel, the kind or a handle.
- **The thread reply box resizes from its top edge**, as the main
  message box does since 4.23.0, with the grip at its upper right: drag
  it up and the thread above gives way, between 44px and 60% of the
  window. It stays at the foot of the thread pane while the thread
  scrolls. Its height is kept in this browser apart from the message
  box's, and a double-click on the edge resets it.
- **"only @me" reaches into the open thread.** With the filter on, a
  thread shows its first post, the replies that mention you and your
  own; a line says how many other replies are hidden, and its **Show
  all** shows that thread whole without turning the filter off. A link
  to a hidden reply shows its thread whole too. The channel is filtered
  as before.

## [4.24.0] - 2026-12-03

### Fixed
- **Update & restart on a git checkout.** Admin → **Update & restart**
  (and `python -m ateam.chat.update`) had its own copy of the update
  planning code. It looked for the checkout one directory too deep (the
  `ateam/` package, not the repository), so on a checkout of a-team the
  button refused with "installed neither from a git checkout nor from git
  with pip", and on a pip or pipx install it reinstalled without the
  `[sdk]` extra. The copy is gone: the button now runs `ateam.update`'s
  own `plan` and `update_code`, the same code as `python -m ateam.update`.
- **`python -m ateam.chat.update` failed with a NameError**, with
  `--check` as well: it used `scope` without importing it.
- **The wiki showed the wrong memories.** It read `agents/<name>/memory/
  *.md` under the team directory itself, ignoring `ATEAM_DURABLE_DIR` and
  the configured memory store, so it could differ from Admin and from
  what the agents read. It now reads the same store they do.

### Added
- **More of the record for another client.** `ateam.record.is_team(dir)`
  says whether a directory holds a team. On `Record`: `tasks_signature()`
  changes when the tasks, the roster or a non-tool-call event does, for
  caching what is worked out from them; `task_history(task_id)` is every
  change to one task and `task_overlaps(task_id)` the other open tasks
  that write where it does; `memories(agent)` is an agent's memories as
  saved, each with `content` and the provenance header split out as
  `when`, `why` and `body` (LookupError for an agent not on the roster);
  `memory_review_queued(agent)`; and `runtime_models()`, `{"runner",
  "models"}` for the team as its supervisor would run it.

### Changed
- **The app's boundary with a-team is drawn and tested.** The question
  was whether the app should be its own package again; not now (it was,
  as agy-team and agy-chat, and most features touch both). Instead the
  app reads a team only through `ateam.record`, changes it only through
  `ateam.actions`, and otherwise uses `roster`, `channels`, `scope`,
  `starter` and `update`, none of their private names. It names none of
  a team's own files, and nothing in a-team except the command line
  imports it. `evals/chat/test_app_boundary.py` enforces all of this, so
  a split later means moving a directory.

## [4.23.0] - 2026-12-03

### Added
- **Ctrl/⌘K on selected text makes a link.** Select text in the message
  box, a thread reply box or a message you are editing, then press Ctrl+K
  (⌘K on a Mac). A small **Link** dialog opens with **Text** filled from
  the selection and the cursor in **Link**, which takes a web address, a
  go link or a file path; **Save** replaces the selection with
  `[text](link)`. If the selection is itself a web address, it fills
  **Link** and the dialog asks for the text instead; empty text shows the
  address. Parentheses and spaces in the address are escaped so the link
  is not cut short, and brackets are dropped from the text. Escape closes
  the dialog and puts you back in the box. With nothing selected, Ctrl/⌘K
  still opens search, as before. The `/help` hint mentions it.

### Changed
- **The message box is resized from its top edge.** It used to have the
  browser's own resize handle at its lower right corner, and since the box
  sits at the bottom of the window that handle could barely move. The
  corner handle is gone. The box's top edge is now the handle, with a
  small grip drawn at its upper right: drag it up to make the box taller
  and the messages above give way. The height is kept per browser with
  the other pane sizes, and double-clicking the edge resets it, as with
  the other splitters. It stays between 44px and 70% of the window. This
  is the main message box only; thread reply boxes are unchanged.

## [4.22.0] - 2026-12-03

### Added
- **Channel groups in the sidebar.** A channel can be filed under a group:
  the **Group** field in **Channel…** and in **New channel** (it suggests
  the groups you already have), or right-click a channel → **Group…**.
  Ungrouped open channels are listed first; each group follows under its
  own heading, in alphabetical order. Clicking a heading folds or unfolds
  it, and the fold is kept per browser. A folded group still shows the
  channel you have open; its heading is bold while any channel in it is
  unread, with a red @ when one mentions you. Right-click a heading for
  **Fold** or **Show**, **Rename group…** (renaming to another group's
  name merges the two) and **Ungroup**. The group is stored with the
  channel in the team's `channels.json`, so it is the same on every
  device; agents do not see it. A name is at most 40 characters. Archived
  channels stay in the Archived list, ungrouped. Only the operator can
  change groups. API: `POST /api/channel {action: "group", name, group}`,
  where `""` removes it.
- **`#channel` completion.** Typing `#` and at least one letter in the
  message box or a thread reply box offers matching channels, as `@` does
  agents. A name matches on its start or on any part after a `-` or `_`,
  so `#runs` finds `#sim-runs`. Open channels come first, then archived;
  deleted channels are not offered. Tab or Enter takes the highlighted
  one, Escape dismisses.
- **Colors.** ⚙ Preferences, on every page, has **Colors**: Match the
  system (the default, as before), Light or Dark. It is kept per browser
  like the other preferences, so a phone and a laptop can differ.
- **Your name.** Admin → Agents → **You** (the "Your picture" section,
  renamed) has your picture, a name and other handles. The name is shown
  on everything you post and in "posting as …" in the header, whatever
  login or `--author` a-team was started under; before, posts showed the
  login (a work LDAP name, say) unless the roster's operator name happened
  to equal it. It is saved as the roster's `operator` block (`{"name",
  "handles"}`), which agents are already told about, so they can @ you by
  the name (when it is one word) or any handle. A name may contain spaces,
  in which case it is shown but is not a handle. Handles must be unique
  against agent names and aliases: a clash is refused and nothing is
  written. Clearing both removes the block. Posts are still recorded under
  the login, as the note under the form says. API: `POST /api/operator
  {name, handles}`; `GET /api/admin` and `/api/state` include
  `operator_author`, the login posts are recorded under.
- **An "only @me" filter.** Next to *quiet updates* in the channel header,
  **only @me** shows only the posts whose thread mentions you: the post
  itself or any reply to it, an agent's direct message to you included. A
  line at the top says how many other posts are hidden, and clicking it
  shows all again. A link to a message the filter hides turns it off. Like
  quiet updates it is not saved, and stays as you set it while you move
  between views.

### Fixed
- **A reply no longer pulls you out of an artifact.** With a thread open in
  the side panel and another of its tabs in front (an artifact you are
  reading, tasks, activity), a new reply, an edit or a task change in that
  thread switched the panel back to the Thread tab. Now the Thread tab
  gets a dot, and the thread is redrawn when you click it. When the Thread
  tab is already in front, replies appear as before.

## [4.21.0] - 2026-11-18

### Added
- **Go links with more than one prefix.** ⚙ Preferences takes one prefix
  and address per line (`go/ http://go/`, `x/ http://x/`), and `x/name` in
  a message, a markdown link or a bookmark links to `http://x/name`. An
  address must be http or https. One address saved by an earlier version
  is kept as the address for `go/`. A go link may now be one character
  after the slash (`x/a`).

## [4.20.0] - 2026-11-12

### Added
- **Tool calls on the record from hosts that run their own tools.** The
  Claude, ACP, Codex and SDK runners record each tool call; the host and
  agy runners never saw them, so nothing was learned from those turns
  and Activity showed no calls. `python -m ateam.hook_step tool`, the
  post-tool hook the agy plugin already installs, now writes a
  `tool_call` event in a supervised turn where the runner does not: the
  call, and what it returned or how it failed, read from whichever of
  the common names the host sends (`tool_response`, `result`, `output`,
  `error`, a non-zero `exitCode`, an MCP result's `isError`). A runner
  says whether it records calls itself (`Runner.records_calls`, per agent
  on a mixed team) and the supervisor writes that into the turn's entry
  in `inflight.json` (`"calls"`), so no call is recorded twice.
- **Triggers see through a host's generic MCP call.** A host with one
  tool for every MCP server names the real tool in its arguments
  (`ToolName`, `Arguments`). `triggers.unwrap` reads the call inside, as
  `tools_off` already did: a trigger on `send_to_teammate(user)` holds
  the call however the host made it, the `triggered` event carries the
  inner call, and trigger learning and recall's "opened it itself" check
  read `read_memory` through the wrapper. A trigger on the generic
  tool's own name still matches.
- **A Waiting on you row opens the question's own thread**, in a channel
  with the reply box addressed to whoever asked (`@coder `), unless you
  are already writing something there.

### Changed
- **A reply clears the question it answers, not every question nearby.**
  Any post by the operator in a channel, in any of its threads, cleared
  every question asked in that channel outside a thread, and a reply in
  a thread cleared every question in it. Now a reply clears the latest
  question still open, in the same thread (or the same channel or
  conversation outside any thread), from each agent it is addressed to:
  the agent a direct message is to, an agent it mentions, an agent the
  channel wakes on every post. Failing that it clears the question whose
  thread it is in. An earlier question from the same agent waits for a
  reply of its own, and the × still clears without replying. A reply
  that was deleted answered nothing.

### Fixed
- **Waiting on you kept up only when something else on the team moved.**
  The page looked again when a turn began or ended, not when a question
  arrived or you answered one, so with the team stopped the list stayed
  as it was until a reload. It now looks again for both.
- **A thread opened twice at once was drawn twice.** A Waiting on you
  row and the view it opens (jumping to what is new) could open the same
  thread together; the second drew over the first and lost where the
  unread began, and anything in the reply box. One opening now serves
  both.
- **A hook or a trigger whose observer would not load could end the
  process.** `observer.load` exits on a bad `ATEAM_OBSERVER`; the step
  hook and the `triggered` event now treat that as a call not recorded.

## [4.19.0] - 2026-11-12

### Fixed
- **The app on a long event log.** Activity and the board took 10 to 60
  seconds, and opening the board could hang the app for minutes. The
  event log is mostly tool calls, each with what the tool returned; one
  refresh read and parsed the whole log three times, the board's five,
  every tool call the team made told every open page to refresh, and
  refreshes that overlapped each slowed the others. Now the log is
  parsed once per process and then only what was appended, tool calls
  are skipped before a byte of them is parsed, and what is worked out
  from turns (who is failing, how busy each agent is, tokens per task)
  is worked out again only when a turn is recorded. Tool calls are no
  longer sent to the page as events. People asking for the state
  together share one answer, never one older than they asked for, and a
  page asks for one refresh at a time. An agent's Activity is read from
  the end of the log. Measured on 200 MB of events: a refresh 3.8 s to
  16 ms (0.4 s the first time after a start), six board refreshes at
  once 14 s to 0.1 s, Activity 0.7 s to 2 ms. The server's listen queue
  is 128, from 5.
- **The supervisor on a long event log.** It read the whole log for the
  turns on every pass, and again after a turn for that turn's tool
  calls. `FileObserver.events(kind)` now costs what was appended
  since, and a turn's calls are read back from the end of the log
  (`Observer.calls`). The review gate's reads (`ateam.activity`) leave
  the tool calls out as well.

### Added
- **A thread opens where the unread begins.** Opening a thread with
  replies you have not read starts the pane at the first of them, under
  a "new" line, where it used to start at the thread's first message.
  The line stays where it was while you read and replies arrive.
- **`Record.activity(agent, limit=120)`**: an agent's latest events, tool
  calls included, read from the end of the log. `Record.events_signature()`
  changes when an event other than a tool call is recorded.
  `Feed(team_dir, tool_calls=False)` leaves tool calls out of what it
  follows. `Observer.calls(agent, since)` is one agent's tool calls from
  a time on; a custom observer inherits a version built on `events()`.
  `ateam.logtail` is the reader behind them: `tail(path, without=kind)`
  and `newest(path)`.

### Changed
- **The event log keeps less of each tool call**: the start and end of
  what it returned (1,000 characters, where it kept up to 20,000), of an
  error (4,000) and of each argument (2,000), with a note of how much
  was left out. Nothing in a-team read more of a result than the 600
  characters Activity shows. `ATEAM_TOOL_RESULT_LOG_CHARS`,
  `ATEAM_TOOL_ERROR_LOG_CHARS` and `ATEAM_TOOL_ARG_LOG_CHARS` change the
  limits; 0 keeps everything. Logs already written are left as they are.
  The observer contract (`evals/test_observer.py`) now asks that a long
  result be cut and say by how much, whatever the length kept.
- **`/api/events` no longer carries `tool_call` events.** A client that
  wants them reads `/api/activity`, or follows the log with `Feed`.
- **`Record.events(kind)` returns copies** for one kind of event; asking
  for everything, or for the tool calls, still reads the whole file.
- **A handle in code is not a mention.** `@name` inside backticks, inline
  or in a fenced block, wakes nobody and marks nothing as mentioning you,
  in a channel or a direct message. A mention recorded from one by
  earlier versions no longer shows the red @.

## [4.18.0] - 2026-11-12

### Added
- **Learned triggers, judged by what happened after.** Which memory
  comes up before which call is now a record that each turn corrects
  (`ateam/trigger_learn.py`). When a call goes wrong and is made again
  differently, with no file changed in between, the memory that would
  have made the first try go right gains a trigger for such calls: the
  one the agent opened before the try that worked, or else the one a
  judge names from the call, what came back, what worked and the
  agent's memories. When a memory is shown before a call, the judge says
  whether it bore on it. A trigger whose recent record falls below
  `show_above` (0.3) stops being shown, whoever wrote it: a learned one
  is retired, a written one is muted with the memory untouched and back
  in wake recall, and the same evidence brings either back. Each verdict
  keeps `decay` (0.9) of the old counts. A memory that was out of sight
  when its call went wrong is shown again at the next one. Saving a
  memory with `triggers` set clears what was learned for it.
  `memory_index` marks `[learned]` and `[not shown: ...]`. The judge is
  recall's, or `"memory_triggers": {"judge": ...}`; without one, only a
  memory opened after a failed call and a held call that came back
  changed count, and nothing is muted. New events `trigger_learned`,
  `trigger_muted`, `trigger_verdict`, `trigger_trouble`;
  `python -m ateam.trigger_learn [agent]` prints the record.
  `"memory_triggers": {"learn": false}` turns it off.
- **Lessons that are missing are asked for.** Calls that went wrong and
  were made again with no memory to help (and calls the agent looked up
  with `--help` first) are listed in the agent's next distillation
  prompt and memory review: the first try, what came back, the number
  of tries and what worked, with the trigger to save the lesson under.
  A memory that was shown before a call that went wrong anyway is named
  as one to deepen.

### Changed
- A trigger matches a command behind `sudo`, `env`, `time`, `nohup` or
  `VAR=value`, and by the program's name wherever it is run from:
  `Bash(kubectl *)` now matches `sudo kubectl apply` and
  `/usr/local/bin/kubectl apply`.
- The `triggered` event carries `via` (the trigger each memory came up
  by), `call` and `family`.

## [4.17.0] - 2026-11-11

### Added
- **Memory triggers.** A memory can name the calls it is about, and it
  then comes up before those calls instead of on every wake.
  `save_memory` and `merge_memories` take `triggers`, written like
  Claude Code permission rules and separated by `;`: `Bash(kubectl *)`,
  `Bash(git push)`, `send_to_teammate(user)`, `create_task(web*)`,
  `Edit(*.ipynb)`, `mcp__github__*`. The first matching call is held
  and the agent gets what it has on that call, with a request to make
  the call again; the second call goes through. A NORMS.md section with
  a `Triggers:` line in its first lines does the same for every agent.
  Shown again after a new conversation, a compaction, `rearm_tokens`
  (100,000) of context growth or `rearm_hours` (6), and when the memory
  or norm changed. Held in the Claude runner, the Antigravity SDK
  runner, OpenCode over ACP, any host running
  `python -m ateam.hook_pre_tool_use` and the team's own tools on every
  host; where a call cannot be stopped (agy's and Codex's own tools) it
  is a note at the next step. Each showing is a `triggered` event.
  Roster: `"memory_triggers": false` turns it off; an object overrides
  `rearm_tokens`, `rearm_hours` and `max_chars` (6000).
- **Browser Back and Forward in the chat app.** Each channel or
  conversation, thread and message you open is a history entry, so
  Back and Forward (and Alt+Left, a mouse's back button) walk them.
  Going back to a view without a thread closes the thread panel; a
  message link you followed goes back to where you were.

## [4.16.0] - 2026-11-11

### Added
- **`task_projects_limit`.** `allowed_task_projects` held for everything an
  agent does with tasks, `list_tasks` included, so an agent that coordinates
  across projects could not see the tasks it was meant to follow, or one a
  teammate asked it to pick up. `"task_projects_limit": "create_assign"` in
  the agent's roster entry, or team-wide under `"policy"` (the entry wins),
  keeps the limit to creating and assigning: `create_task` in or under a
  project outside them, and `update_task` giving a task outside them an
  owner or moving it under a parent outside them, are refused. Listing
  (`under` included), claiming, updating notes or status and completing any
  task are open. `"all"`, or no key, is unchanged: the limit holds for
  everything. `"create-assign"` and `"assign"` are accepted too.

### Fixed
- **Heartbeat while the supervisor waits on a turn of its own.** The
  supervisor writes `<team_dir>/supervisor.json` from its dispatch pass, and
  it is stale after 2 minutes. A distill (auto-cycle's, or the nightly
  sweep), a memory review or a retro waits on its turn in the supervisor's
  own thread, so the pass did not run, the heartbeat went stale, the app
  said "no supervisor: nothing will wake" and a watcher reading the
  heartbeat paged the operator. Now a background thread rewrites the
  heartbeat every 15 s during such a wait, and a new field `busy` says what
  it waits on (`distilling coder`, `reviewing coder's memories`, `retro: qa
  reflecting`), cleared when the wait ends; the app's status pill shows it
  ("running · claude · distilling coder"). A one-off `--distill` run that
  does not drive the team writes no heartbeat, so it never passes for the
  team's supervisor.
- **The "skipping auto-cycle: work outstanding" log line.** Auto-cycle runs
  on every idle pass, about once a second, so an agent over its context
  threshold with mail pending logged that line every second: some 20 MB of
  log a day. It also counted quiet mail (ack, fyi, status, or a channel post
  that does not mention the agent) as work outstanding; quiet mail does not
  wake an agent, so it could hold the cycle off for days. Now only mail that
  will wake the agent holds off the cycle (quiet mail waits for the next
  wake, which a reset does not lose), the line reads "not cycling coder
  yet: N message(s) waiting to wake it; it cycles once they are handled"
  and is said once per agent, then at most every 10 minutes while it lasts.
  Inboxes are peeked once per pass instead of once per agent.
- **A full disk killed the daemon.** The supervisor's log is its stdout
  redirected to a file. When the disk filled briefly, the next print raised
  `OSError` (ENOSPC) out of the dispatch loop and the daemon exited; the
  disk came back, the team did not. Now `--daemon` wraps stdout and stderr:
  a write that fails is dropped and counted, and the first write that works
  again is preceded by "[supervisor] N log line(s) lost: OSError: ...".
  This covers prints from runners in the same process too, and `_log`
  itself swallows the error.
- **A turn that timed out after repeated 503s is a capacity failure.** A
  host CLI that retries a 503 inside the turn can spend the turn's whole
  clock being refused. The turn ended as "[error: the turn ran past 600s]",
  which reads as a slow agent, so `fallback_models` never kicked in and the
  next turn went to the same model. Now a turn that ran out its time after
  2 or more capacity refusals says so ("[error: the turn ran past 600s
  after the provider refused it 3 times for capacity (last: 503 ...)]"),
  the fallback reads it as capacity, the model is cooled down and the next
  attempt runs on the next fallback model. The Claude runner sees the
  refusals in the CLI's `api_retry` notices, Codex in app-server `error`
  notifications with `willRetry` and its stderr, ACP in the harness's
  stderr, agy in what it wrote to stderr before the timeout; the host
  runner cannot see inside the turn, so its timeouts are unchanged. With no
  fallback named, such a timeout is not retried on the same model, as a
  plain timeout never was. One refusal, or a timeout with none, is still a
  plain timeout.

## [4.15.0] - 2026-11-10

### Added
- **A menu on every message.** Right-click a message, in a channel, a direct
  message or a thread, or click its ⋯ (shown on hover beside "make a task",
  always shown on a touch screen). It offers Copy link to message; Copy link
  to thread, when the message is in or has one; Reply in thread, or Open
  thread; Mark unread from here; Follow up later, or Done following up
  while one is open for that message; Make a task…; Copy text; and Edit and
  Delete… on your own messages. A right-click on a link, a picture or a
  text box, with text selected, or with Shift held, gives the browser's own
  menu.
- **Links to messages and threads, pasteable anywhere.** A message's link
  is `/?team=T#channel=C&msg=ID` (a reply adds `&thread=ROOT`; a direct
  message is `#dm=coder`, and a conversation between two agents `#dm=a,b`);
  a thread's is `#channel=C&thread=ROOT`. Opening one opens the view, opens
  the thread if the message is a reply, scrolls to the message and marks it
  for a moment; a message older than the 500 the view loads opens in the
  side panel. A link works pasted anywhere, in the browser that holds the
  app's cookie. Pasted into a message, a link into this app is shown as a
  short in-app link named for what it points at: `↪ coder: "first words…"`
  for a message (looked up if it is not loaded), `↪ a thread in #billing`,
  `↪ #billing`; `[text](link)` keeps your text. Clicking one stays in the
  tab, and a link to another team loads that team. The server answers
  `GET /api/messages?id=ID` with the message.
- **Mark unread.** From a message's menu, what you have seen is set to just
  before it: in a thread, the thread's (the drawer closes, and its first
  message says "N new" again); otherwise the view's, so the **new** line
  shows above that message and the channel or conversation stays bold in
  the sidebar until you next open it, even if it is open now. Right-click a
  channel or conversation in the sidebar for Mark unread, Mark read (its
  threads too) and Copy link. Like the rest of what you have seen, this is
  kept in this browser.
- **Follow up later: a list to get back to, made of tasks you own.** From a
  message's menu, it makes a task owned by you (owner `user`), titled
  "Follow up: <first line>", with the message as its origin and a link to
  it in the note, and no channel, so nothing is posted. It shows in Waiting
  on you as "Your task", with 💬 to open the message and a ✓ that closes it
  (marks it done); a 🔖 tag under the message shows it while it is open, and
  "Done following up" in the menu closes it too. Only the operator has it;
  people with links of their own do not.
- **Any message can make tasks, as many as you like.** Every message, a
  reply in a thread included, has "make a task", and a message can make any
  number of them; before, "make a task" went away once a message had
  replies, and a thread reply had none. Each task made from a message is
  listed under it as a tag with its status dot and title, linking to the
  board. The new-task form's Owner list has you ("<your name> (you: it waits
  on you)"). A task's origin link on the board, and the 💬 on its Waiting on
  you row, now open the exact message, in its thread when it is a reply,
  not just the thread.
- **No message from you to you.** A task created for or handed to the
  operator (owner `user`) no longer sends the operator a message about it;
  before, the app's "tell the owner" wrote a message from the operator to
  the operator.

### Fixed
- **A reply no longer shows in the main channel list, then moves back under
  its thread on a reload.** Three causes. The live feed sent a reply to a
  reply as written, naming that reply rather than the thread's first
  message; on a reload the record resolves it, so the page grouped the
  reply differently live. The feed now resolves it as a reload does (agents
  on current code already write the first message; older agent code did
  not). A message arriving while another view was still loading went into
  the list of the view being left, where its thread's first message was
  not, so it showed as a post of its own until the view finished loading;
  the page now adds live messages only to the list loaded for that view.
  And a view loads its last 500 messages, so a reply among them whose
  thread began earlier showed as a post of its own; the view now brings in
  the first message of each thread it shows. Six tests in
  `evals/chat/test_app_links_and_followups.py` cover the links, follow-ups
  and these fixes.

## [4.14.0] - 2026-11-09

### Added
- **Standing duties: a task with `every` repeats on a schedule the sweep
  keeps.** Some work never finishes: sweeping the user's email and chat,
  watching a dashboard where push is not possible. It had no home. A
  reminder fires once and the agent re-arms it, so a failed turn, an agent
  that closed the task when a pass was done, or a supervisor that was down
  when the reminder came due each ended the duty, silently: no record said
  it should have run, and nobody heard about the miss. Now a task with
  `every` is a standing duty. `every` is a duration (`30m`, `2h`, `1d`;
  under 5 minutes is refused as a loop, use `until` to wait for something)
  or a time of day (`daily 08:00`, `weekdays 17:30`, `weekends 10:00`,
  `mon,thu 09:00`), with an IANA zone; given without one it takes the
  host's zone and stores it (`weekdays 08:00 America/Los_Angeles`). A
  schedule that cannot be kept is refused with a sentence when set. A duty
  needs an owner: an agent that creates one owns it by default, the
  operator picks one. A duration duty runs at once; a time-of-day duty at
  its first time. The sweep (the supervisor on every pass, or `python -m
  ateam.tasks sweep`) delivers each run to the owner as a reminder
  message with the task id and sets the next run from the schedule itself,
  whatever became of the last; the agent never re-arms anything.
  `complete_task` on a duty records the run (the note is what the run
  found, kept as `last_note` with `last_done`) and leaves the duty open:
  "[run recorded: … is a standing duty and stays open; its next run is
  due …]". An agent's `update_task(status=done/failed/cancelled)` on a
  duty is refused with how to record a run instead. The operator ends a
  duty (done or cancelled from the board), or `every=''` turns it back
  into an ordinary task. The operator's create path tells the owner
  quietly (fyi) that they have a duty; the first run comes as the reminder.
- **Missed runs are recorded and reported, never silent.** A run is
  missed when it was due and never marked done by the time the next came
  due: the next reminder tells the owner "your last run, due …, was never
  marked done". Runs that fell due while nothing swept (team stopped, host
  down) are counted too, and caught up with one run, not one per miss: the
  reminder says how many and between when, and asks the run to cover what
  they would have. Each miss is on the task (`missed` in a row,
  `missed_total`, `last_missed`) and in its timeline. A failed turn does
  not end the duty. A duty linked to a channel gets a quiet notice in its
  thread when runs are missed. **Waiting on you** shows "<owner>'s duty is
  behind" when a duty has missed two runs in a row, or when its next run
  is overdue by more than a period (at least 15 minutes) with nothing
  delivering it; that is read from the task alone, so it shows even when
  nothing is sweeping. One miss is the owner's to handle.
- **The board has a Standing column**, shown once the team has a duty,
  holding open duties. Each card shows 🔁 and the schedule, and a red
  "N missed" tag. The detail panel has a **Repeats** field (set or clear
  the schedule) and a line with the next run, the run out with its owner,
  last done and its note, and misses in a row and in all; the timeline
  lists each run sent and each run done. Dropping a card on Standing asks
  for a schedule; dropping a duty elsewhere asks whether to stop it
  repeating. The new-task form has Repeats. Agent tools:
  `create_task(every=...)`, `update_task(every=...)` (`''` to clear);
  `list_tasks` shows "standing duty, every X; next run due …; last done …;
  N missed in a row". New module `ateam/duties.py`.

## [4.13.0] - 2026-11-09

### Fixed
- **The app no longer slows down as the history grows.** Every request
  re-read and re-parsed the whole message log, six times for one state
  refresh, and the 4.12.0 mention check ran a regex over every message's
  text on every refresh; on a 16 MB, 11,000-message team a channel took a
  quarter of a second and got slower with every message. The log is now
  parsed once per app process and then only what was appended (a line
  still being written waits for its end; a log rewritten in place or
  replaced is read from the start again). What is derived from it, the
  merged edits, thread roots, reply counts, conversations, the per-view
  "what's new" and the mentions of you, is worked out again only when the
  log or the edits change, and whether a message mentions you is
  remembered per message. Measured on that team: a channel view 105 ms →
  2 ms in-process (9-12 ms over HTTP in the browser), a state refresh
  350 ms → 3 ms, and 14 ms right after a new message.
- **A channel stays bold while a thread in it has unread replies.** Opening
  a channel marked it read even when a thread in it had replies you had
  not opened, so a reply in a thread you were not looking at went unseen.
  Now a channel or conversation stays bold while any thread in it has a
  reply since you last opened that thread; a thread you never opened
  counts from when you last looked at the channel. Your own replies and
  quiet updates (ack, fyi, status, task notices for one) do not count. The
  server's state carries `thread_latest`: per view, the 50 most recently
  replied threads and when each last had a reply worth reading.
- **A long code line no longer widens the whole message.** A message's
  column could not shrink below its widest line, so one long line of code
  pushed every paragraph in the message past the pane, and you scrolled
  sideways to read prose. Worst in the narrow thread pane. A message now
  keeps to its pane: prose wraps to it, and code blocks wrap too (nothing
  hangs past a pane's edge, since that is what made the pane scroll
  sideways). The copy button still copies the code as written.

## [4.12.0] - 2026-11-06

### Added
- **The page says when the server is behind the code on disk.** The page is
  read from disk on every load, but the server runs the Python it started
  with. An upgrade under a running server (a pip or pipx upgrade, or a pull,
  without restarting a-team) gives a new page talking to an old server: its
  delete button, for one, called an endpoint the server did not have, and the
  page showed a red "unknown endpoint". The server now reports the version
  installed on disk (`installed_version`, read fresh) next to the one it runs
  (`app_version`). When they differ the page shows a banner, "a-team X is
  installed, but this server is still running Y", with a **Restart a-team**
  button. It restarts a-team in place on the installed code, same port and
  token; the page reloads when it is back, and people with their own link
  are told to ask the operator. If the server answers "unknown endpoint",
  the page says a-team was upgraded but this server still runs the old code,
  restart it to finish the update, and shows the same banner. New action:
  `POST /api/update {"action": "restart"}`. A server older than 4.12.0 has no
  restart action, so the button cannot restart it: restart a-team by hand or
  use Admin's Update & restart.

### Fixed
- **The red @ on a channel, not only on a DM.** It came only from the
  `mentions` an agent recorded on its post. Agents see your name on what you
  post (the app posts as `--author`, by default `$USER`) and write @matt;
  that was recorded as a mention only if the roster's `operator` listed that
  handle, and agents on older code never recorded @user. So a direct message
  got the red @ and a channel mostly did not. The app now reads the @ itself
  when it reads the post, in the server's per-view mentions of you and in
  the page: @user, the roster operator's name and handles, and the name you
  post as, in any case. An email address (matt@example.com) is not a
  mention. The red @ shows on the channel live and after a reload. The
  server's state carries `my_handles`.

## [4.11.0] - 2026-11-05

### Added
- **A task links back to the discussion it came from.** A task has `thread`
  (the id of the message in its `channel` that its discussion hangs off) and
  `origin` (the message it was made from: id, channel, thread, from, to; a
  direct message included). An agent that calls `create_task` while answering
  a channel post gets the task linked to that channel and that post's thread
  without naming either; a channel it names wins, and `origin` is recorded
  either way. A linked task with no thread starts one with its first notice in
  the channel ("Task X: created"), and every later notice about it is a reply
  in that thread, not a new top-level line; a channel change starts over in
  the new channel, and unlinking clears the thread. A task set to `blocked`
  with no channel is linked to the conversation the agent is in; with none,
  the tool reply says it was blocked with no channel and names the channels
  to pick from. `create_task` and `update_task` take `thread`. In the app, a
  card's `#channel` shows 🧵 and opens the thread, its detail says where it
  came from ("from #channel", or "from A → B" for a DM) and offers "Open its
  thread in #channel", "Waiting on you" rows have a 💬 that opens the
  discussion, and a task made from a message in chat is linked to that
  message's thread. `/?team=T#channel=C&thread=ID` opens a thread. The
  board's timeline shows when the thread started.

## [4.10.0] - 2026-11-04

### Added
- **Agents on OpenCode, and on any harness that speaks ACP.**
  `ateam.runner_acp:AcpRunner` drives an agent harness over the Agent Client
  Protocol, the one editors use: each turn resumes the agent's session, sets
  its model, hands it the team's MCP servers, sends the wake, and records the
  tool calls, tokens, context size and cost the harness reports. OpenCode is
  the default (`{"agent": "opencode"}`), and agents run on whatever providers
  and sign-ins it already has; Grok Build, Goose and Gemini CLI are presets by
  their documented ACP commands, not yet run; any other ACP agent goes by
  `"command"`. Permission requests are answered from the team's policy, and
  for OpenCode a plugin of a-team's checks every tool call with its full
  arguments and keeps provider keys out of the agent's shell. Run for real:
  a two-agent OpenCode team (Gemini) wrote a file, asked for a review over the
  bus, and the reviewer ran it and recorded an approval; a read of a
  `refuse_paths` file was refused with the reason. The first-run page offers
  OpenCode when the `opencode` command is installed.
- **The README says what a-team is**: not an agent, but a team of durable
  agents running in one agent harness or many, with the durability and the
  teamwork a single harness does not have.
- **Distilling shows as its own state.** An agent saving what it learned to
  memory, asked for or before an auto-cycle, has a blue pulsing dot and says
  so, where it showed as working (or, for auto-cycle's distill, idle).
  `Record.presence()` gives it as `"distilling"`.

## [4.9.0] - 2026-11-04

### Added
- **Task projects per agent.** `allowed_task_projects` in an agent's roster
  entry (names or patterns, `web-*`) keeps it to those projects: it creates,
  claims, changes, closes and lists tasks only there. With one project and
  none named, a new task goes in it. Enforced in the task server, so it holds
  on any host.
- **A subtask is in its parent's project.** Created under a task, it takes
  that task's project, and naming another is an error; moved under another
  task, it takes that one's. `update_task` takes `project`, which moves the
  task and everything under it that was in the same project. So scoping a
  project scopes its whole tree.
- **`write_roots`**, the allow-list beside `refuse_paths`: per agent or
  team-wide under `policy`, the only places an agent may write (with its own
  workspace and the shared directory). A file tool that writes, and a shell
  command's redirections, copy destinations, `rm`/`touch`/`tee`/`sed -i`
  targets and the like, are checked. Reads are not limited.
- **`refuse_paths` on a shell command's words.** The command is split as
  the shell would split it (quotes keep a word together, `--out=PATH` opened
  up, `sh -c` split again), each path resolved against the call's working
  directory, and a command run from inside a refused directory is refused.
  `cat key.json` from inside one, or `cat ../answers/key.json`, got past the
  text match.
- **An image still being written is not read.** A file tool reading a
  .png, .jpg, .gif or .webp without its end marker is refused with a note to
  wait. Read mid-write, a truncated image reaches the model, the request is
  rejected, and on some runtimes so is every later one in that conversation.
  A JPEG unchanged for ten minutes passes (data after its end is legal).
  `"policy": {"refuse_partial_images": false}` turns it off.
- **`operator_reminder`** in the roster: a line added to every wake that
  carries a message from you, for standing instructions that otherwise live
  in a brief read once.
- **`memory_nudge_tokens`** in the roster: once an agent's conversation
  passes that size, its next wake asks it, once per conversation, to save
  what it has learned before it is compacted or cycled. Both can be set per
  agent, and "" or 0 there turns them off for that one.
- **Falling back when a model is full.** With `fallback_models` in the
  roster (and optionally `fallback_cooldown`, 600 s by default), a turn
  refused with a 429 or a 503 cools that model down for the team, and its
  agents run on the first fallback that is not cooling until it is over,
  instead of waiting to retry the same model. The Claude and Codex runners
  switch inside the turn's retry; for agy and host runners the supervisor
  switches on the failed turn. The model badge says "cooling". Without
  `fallback_models` nothing changes.
- **A copy button on code blocks** in the app.
- **Edit and delete what you sent.** Under your own messages in the app,
  and `actions.edit_message` / `actions.delete_message`. A copy an agent has
  not read yet is changed (or removed) where it waits; an agent that already
  read it, or is reading it now, gets a note with the new text, or to
  disregard it, in the same thread. `bus.jsonl` keeps the message as sent,
  `edits.jsonl` records the change and who was told, and the app shows the
  message as it now stands, marked edited or deleted. An agent's messages
  cannot be changed.
- **`launch` in the roster's `supervisor` block**: the command the app's
  Start button runs for the team instead of `python -m ateam.supervisor
  --daemon`, for a host whose supervisor needs its own interpreter or
  wrapper. `{team_dir}`, `{team}` and `{python}` are filled in.

## [4.8.1] - 2026-11-03

### Fixed
- **@user in a channel is a mention of you.** Agents are told to address
  'user', so in a channel they write @user. Only the roster `operator`'s own
  handles were recorded as a mention of the operator, so on a roster without
  one (or a post that used @user anyway) the app showed the channel as unread
  but never with the red @. @user now always counts; it still wakes nobody,
  and the brief tells agents it shows you the post.

## [4.8.0] - 2026-11-03

### Fixed
- **Notices from before messages had ids can be cleared.** Clearing went by a
  message's id, and notices written before ids had none, so neither the × nor
  Clear all could take them off Waiting on you. Each question and blocker row
  of `Record.needs_you()` now carries a `key`: its id, or for a message
  without one, a key made from the message itself, the same on every read.
  `actions.clear_waiting` and the app go by keys. What was cleared before
  still is.

### Added
- **How much quota a model has left, and what it costs.** A runner's model
  listing may carry `remaining` (0-1, of the tightest limit that applies),
  `resets_at`, `window`, `status`, `credits` and `cost` (USD per million
  tokens, from the pricing table), each where known. The Claude runner
  records the CLI's rate-limit events (a subscription's five-hour and weekly
  limits); the Codex runner the app-server's account limits and credit
  balance. A host's adapter reports its own with `Runner.note_quota`, or on
  its config's `models` entries. Kept in `quota.json`; a limit past its reset
  is dropped. `runner.list_models(team_dir=...)`, `ateam.models available`
  and the app's model picker show them.
- **A badge on an agent whose model is low**: under the roster's `quota_low`
  (0.2 unless set) left, or refused. `Record.models()` gives each agent's
  `quota`, with `low`.
- `key` on question and blocker rows of `Record.needs_you()`.

## [4.7.0] - 2026-11-03

### Added
- **A fast path for recall, in shadow.** A scorer that ranks every memory with
  no model call (`ateam/recall_fast.py`), trained by the judge on every wake
  and by what followed: a memory the agent opened that recall had not
  offered, the used-check's verdict, and corrections that restate a memory.
  Each memory keeps its own bounded evidence; six shared weights take smaller
  steps as they learn and are pulled back toward where they started. On by
  default when recall is on, as `"fast": "shadow"`: it records what it would
  have offered (`fast` on each `recall` event) and offers nothing; `"fast":
  "off"` turns it off. Agents still see only the judge's choice.
- The judge also grades up to two memories the fast path adds to its
  candidates (`fast_explore`, default 2), so the fast path learns beyond what
  it already ranks high. The judge can now find a memory the candidates
  missed.
- `bench/recall/fast_report.py`: how often the fast path agrees with the judge,
  by day, from a team's record; `--replay` reruns it from nothing over the
  recorded requests, with no model calls.
- Each `recall` event carries its request (`query`, the first 2000
  characters), an id (`rid`), and every candidate rather than the first ten.
  `recall_miss`, `recall_ignored` and `recall_used` name the recall they are
  about (`recall`).

### Fixed
- `bench/recall/late_misses.py` joins a miss to the turn it corrects by that
  id: since 4.6.0 a miss can be logged after the next wake's recall.

## [4.6.0] - 2026-11-03

### Changed
- **Recall no longer makes a turn wait for three model calls.** Before a turn,
  recall wrote cues for memories saved since last time, checked the mail for a
  miss, and asked the judge, one after another, while the turn waited; with
  the agy CLI judge that was 15-50 seconds. Now cues, vectors and the miss
  check run in the background, after each turn and beside each wake, and only
  the judge is on the turn's path.
- **A turn waits for the judge at most 5 seconds** (`"wait"` under
  `memory_recall`; it was `2 * timeout + 10`, 50 seconds by default). A slower
  judge's choice reaches the agent at its next step, like mid-turn mail, and is
  recorded as a `recall_late` event, with `delivered` false if the turn had
  already ended. `"wait": 0` never waits.
- A memory saved since the index was last refreshed is found by its words
  until its vector is written; before, with embeddings on, it was not found.

### Fixed
- **A reply arriving in a thread no longer clears what you are typing in it.**
  Each new message in an open thread rebuilt the whole panel, reply box
  included, and the draft was lost. Now only the messages are redrawn: the
  box keeps its text, cursor and focus. A thread reply's draft is also kept
  per thread in the browser, so another thread or a reload does not lose it.
- `recall_ignored` was never recorded: the check of whether an offered memory
  was used took the offer off the record when the turn ended, so a later
  correction of it looked like a memory never shown.
- The used-memory check and the second review run in a background pool of
  their own, so a 3-minute second review can no longer hold a turn's judge.

## [4.5.0] - 2026-11-02

### Added
- **A second review from another vendor's model on approved code**
  (`"second_review": {"model": "gpt-6-astra"}` in roster.json, or under
  `"policy"`; off unless the team asks). A reviewer on the same model as the
  author shares its blind spots. After a turn records an approved code review
  (one with a proof file), one call to OpenAI's Responses API (`store: false`;
  key from `OPENAI_API_KEY` in the supervisor's environment only; `"provider"`
  for another endpoint that speaks it, https or loopback) is given the review
  and what git says moved in each workspace since the episode began, committed
  or not, plus new files, up to 60,000 characters (`max_chars`), and asked for
  defects. `"paths"` limits it to changes touching those globs. It is findings
  only: it cannot block, approve or reopen. Findings go to the reviewer who
  approved, as a message from the supervisor, to check against the code and
  reopen the work if one holds; "No findings." sends nothing. Every check,
  skip and error is a `second_review` event, with tokens. It runs off the
  supervisor's thread, so it holds up neither the team nor the answer to the
  user: if the lead reports straight after the approval, the findings arrive
  after the report. Without git nothing is sent. 8 tests against a local
  stand-in; live on `gpt-6-astra` it found both planted bugs in a password
  check a review had approved, in 8 seconds and about 700 tokens. See the
  README for the rest.
- The image is built and checked on Docker Engine on every push and tag
  (`.github/workflows/container.yml`), with `evals/container_smoke.sh`, which
  runs the same checks under podman: it serves only with its token, refuses a
  foreign Host header, runs as the `ateam` user, and keeps teams across a
  restart. No key is passed in, so no agent runs.

### Fixed
- **The roster guard could keep an empty copy of a roster an agent rewrote
  during a turn.** It read the file while the agent was half way through
  writing it. The change was still put back; only the evidence was blank,
  about one time in fifteen. It now waits for the file to stop changing first.
- `CodexRunner` says when the `codex` it found is too old to have the
  app-server, and what to install.

## [4.4.0] - 2026-11-02

### Added
- **`CodexRunner` runs agents on OpenAI models** through Codex's `app-server`
  (`ateam.runner_codex:CodexRunner`; needs the Codex CLI 0.166 or later and
  `OPENAI_API_KEY`, no Python package). The key is read from the environment
  only; a ChatGPT sign-in on the machine is never used. Each turn starts the
  app-server, resumes the agent's thread and exits, so a supervisor restart
  loses nothing. Commands run in Codex's sandbox, which holds writes to the
  agent's workspaces; reads are not held. With no model named, the manager and
  anyone who reviews run on `gpt-6-astra` and everyone else on `gpt-6.1-sol`.
  Turns are recorded with tokens and no cost, and stop at 1,000,000 tokens
  unless `max_turn_tokens` says otherwise. `"provider"` in the runner config
  points it at another Responses API endpoint; only OpenAI's own has been
  tried. Tested against a local stand-in and on two live turns; a full
  supervised team on Codex has not yet run. See the README for the rest.
- First-run setup lists OpenAI as a runtime, saying what is missing.

### Fixed
- **Mid-turn notes were lost on Codex's code mode.** The team's MCP servers
  added notes (new mail, repeated calls) to a team tool's result, but on code
  mode the model only sees what its script prints, so a note was marked
  delivered and never read. A runner that delivers notes itself now sets
  `ATEAM_NOTES_BY_RUNNER=1` for its MCP servers, and `CodexRunner` delivers
  them through Codex's turn/steer.

## [4.3.0] - 2026-11-02

### Added
- **Recall checks whether a memory was used on real turns.** After a sample of
  turns that were offered memories (`memory_recall.used_sample`, 0.25 by
  default, 0 to turn it off), the judge compares each memory with what the turn
  did and logs `recall_used`: used, ignored, overruled on visible evidence, or
  not bearing. A turn with no record of its actions gets no verdict, which
  includes agy CLI turns with an empty final text. A correction that restates a
  memory the agent had been shown is logged as `recall_ignored`, at no extra
  model cost. The Memories page shows both.
- **Gateways.** A `gateway` on a roster entry or the Claude runner's config
  points that agent at an Anthropic-shaped endpoint, for other vendors' models.
  See the README for what it does not do; it has not yet run against a real
  gateway.
- `MixedRunner` takes `"runners": {spec: config}`, so each runner class can
  have its own settings.

### Changed
- **The memory block says a lesson can go out of date**, and to act on what the
  agent can see when the two disagree. In the bench, following a stale memory
  fell from 31% to 12%, and sound memories stayed at 92%.
- **New Claude defaults.** With no model named, the manager and anyone who
  reviews run on Opus 5.5 and everyone else on Sonnet 5.5, where everyone used
  to get Opus. A turn stops at $1 unless `max_budget_usd` says otherwise, where
  there used to be no cap. Set `model` and `max_budget_usd` to keep the old
  behaviour.
- Running out of AI Studio credit now stops the team. Google reports it as a
  429, which looked like a rate limit, so agents kept retrying and failing.
  OpenRouter's credit errors are recognised too.

### Fixed
- Cancelling a turn on a mixed team now reaches `ClaudeRunner`, which stops the
  turn where it runs. Before, the result was only discarded.

## [4.2.0] - 2026-11-02

### Added
- **Memories say where they came from.** Every save and merge an agent makes in
  a turn is logged with that turn, who its mail came from, and any outside
  content in the conversation so far: a web page, a download, or a tool a-team
  does not know. The Memories page shows it, as does the memory review, and
  recall adds a note to a marked memory: its ordinary advice stands, but a step
  that runs, sends, trusts or skips needs first-hand support. In the bench that
  note cost nothing on sound memories and took a planted bad step from 11% to
  0%. A mark survives a rewrite, a merge and a delete and
  restore; only the operator saving the memory clears it. This is a record, not
  a safety check: an unmarked memory can still have come from a file in the
  repository, and a shell command can reach the network in ways a-team does not
  see. Memories saved before this release have no stamp. New: `ateam/origin.py`,
  `<team_dir>/origin/`, and the `turn`, `from`, `mail` and `outside` fields in
  `memory_log.jsonl`.
- `bench/recall/behave.py` measures whether an agent acts on a memory it is
  given, what recall loses compared with always offering the right one, what
  the note costs on a sound memory, what it stops on a planted one, and whether
  an agent drops a stale memory when the request shows it no longer holds.
- `bench/recall/late_misses.py <team_dir>` replays a team's recall misses as if
  recall had also run during the turn, to show whether that is worth building.
  It writes nothing to the team, and also reads agy-team directories.

## [4.1.0] - 2026-11-02

### Added
- **Waiting on you can be cleared.** Supervisor notices had nobody to reply to,
  so they stayed on the list for good. Each message now has an ×, and notices
  have **Clear all**. A cleared message stays where it was sent, and an agent
  whose question is cleared is not told. `actions.clear_waiting` and
  `POST /api/clear_waiting` do this, for the operator only; `cleared.jsonl` in
  the team directory records it.
- A notice that an agent keeps failing clears itself once that agent's turn
  works. It carries the new message field `failing`.

### Fixed
- Notices no longer offer a thread reply, which had nowhere to go.

## [4.0.2] - 2026-11-01

### Changed
- **Claude turns cost about 60% less.** Agents are offered only the tools they
  may call. A one-word turn's context fell from 47,800 tokens to 19,300.
- On the board, **Waits for** takes task titles instead of ids, and a task's
  detail says which open tasks overlap the paths it expects to write.
- Someone with a link of their own no longer sees controls they cannot use, and
  the sidebar calls the operator's tasks that.

### Fixed
- Every page still said agychat, agyboard, agyadmin or agywiki in its corner.
- First run no longer shows a message box with nowhere to send to.
- Wrapped text in Waiting on you lines up, and the status line reads plainly.

## [4.0.1] - 2026-11-01

### Fixed
- **A Claude turn that reaches `max_budget_usd` or `max_turns` now stops.** It
  was treated as a failure and retried, so a cap meant to limit spending kept
  spending, with no cost recorded. The turn now ends, its cost is recorded, and
  the agent tells you with a `blocker`. Reply to have it continue.
- Update & restart works on a `uv tool` install, which has no pip.

## [4.0.0] - 2026-11-01

agy-team and agy-chat are now one product, a-team, in a new repository. It is
forked from agy-team 3.24.0 and agy-chat 0.19.0 with the history of both. Those
repositories stay where they are; nothing changes for a team that stays on them.

### Changed
- **One package and one command.** `pip install a-team` or pipx. `a-team` runs
  the app, and `a-team cli`, `a-team lifecycle`, `a-team starter`, `a-team
  people` and `a-team plugin` do the rest. The app's history is in
  `docs/app-changelog.md`.
- **Renamed:** the package to `ateam`, variables to `ATEAM_*`, the default home
  for teams to `~/a-teams`, a project's shared directory to `.a-team-shared`, and
  the plugin and its MCP servers to `a-team` and `ateam_*`.

### Added
- **It runs in a container.** The `Dockerfile` works with Docker or Podman, on
  an API key, as a non-root user. `a-team --start-teams` brings back every team
  that was not stopped on purpose, and SIGTERM now stops the app promptly.

### Kept working
- `AGYTEAM_*` and `AGYCHAT_*` variables are read when the new name is not set.
- `~/agy-teams` stays the default until `~/a-teams` exists, and an existing
  `.agy-team-shared` stays in use.
- A roster's `agyteam.*` runner, transport and memory specs, and
  `allowed_mcp_servers` entries, are read as their new names.

### Removed
- The `agyteam` and `agy-chat` commands, and importing `agyteam`. Code of your
  own that imports it needs `ateam` instead.

## [3.24.0] - 2026-11-01

### Changed
- Agents are told that several people may share a team: open with the asker's
  name, and name a conflict between people as a question instead of picking one.

## [3.23.0] - 2026-11-01

### Added
- **A team can start with no checkout.** `python -m agyteam.starter runtimes`
  says what this machine can run and what each runtime still needs, and
  `python -m agyteam.starter new <name>` creates a team on the starter roster.
  `actions.create_team` does the same for a client.
- **The plugin ships inside the package.** `python -m agyteam.install_plugin`
  installs it from a plain pip or pipx install.

### Changed
- The starter roster moved from a heredoc in `plugin/install.sh` to
  `plugin/starter_roster.json`.

## [3.22.0] - 2026-11-01

### Added
- **Tasks can wait for other tasks.** `blocked_by` names what must be done
  first. Until then only the operator can start the task, and its owner is
  told when it is ready, or when something it waits for fails.
- **Tasks can say where they will write.** `writes` names the paths a task
  expects to change, and `list_tasks` warns when open tasks overlap. It locks
  nothing.
- **`Record.needs_you()` lists what is waiting on a person:** a stopped team,
  unanswered questions and blockers, tasks the operator owns, and tasks an
  agent marked blocked.

### Changed
- Agents are now told how to write to the user: only when there is something
  to review, use, decide or unblock, result first, with `kind="question"` and
  `kind="blocker"` kept for what needs an answer.

## [3.21.0] - 2026-11-01

### Added
- **Mail reaches an agent during its turn.** Waking mail that arrives while an
  agent works is put in front of the model at its next step, with a pointer to
  `check_inbox`. It works on the agy CLI, Claude and the Antigravity SDK, and
  on any other host at the next team tool result. Quiet posts still wait.
- **Agents are told when they repeat themselves.** The same tool call 3, 5 or
  8 times in a row gets a note. It is advice and blocks nothing, except on the
  Antigravity SDK, where a repeat of 5 or more refuses one call to say so.
- The installed plugin now has a `hooks.json`, and `python -m agyteam.hook_step`
  is there for any host with step hooks. Both leave anything that is not a
  supervised turn alone.

### Fixed
- Mail read with `check_inbox` during a turn was lost if that turn then failed,
  unless the team used `inbox_pull`. It now goes back to the inbox.
- `check_inbox` during a turn no longer repeats the mail already in the prompt.

## [3.20.0] - 2026-11-01

### Added
- **Agents can run on Claude.** `agyteam.runner_claude:ClaudeRunner` wakes
  agents through the Claude Agent SDK, with an API key or Bedrock, Vertex or
  Foundry. A whole team can use it, or one agent in a mixed team. Agents keep
  the same team tools, brief, memory and roster policy. Each agent has a fixed
  tool list, and `tools_off` accepts either runtime's tool names. Sessions
  live in `<team_dir>/claude`, and provider keys are unset in agents' shells.
  Tool calls are audited, and each turn records its tokens, context size
  and cost. Install it with `pip install "agyteam[claude]"`.

### Changed
- A provider's `529` or "overloaded" now counts as a transient failure, and
  is waited out like a `429`.
- The cost report uses what a turn says it cost, when it says so.

## [3.19.0] - 2026-10-31

### Added
- **The record says what channel membership costs.** A quiet post wakes
  nobody, but it arrives with the agent's next wake. Each turn's `trigger`
  now records the quiet mail it carried: `quiet` with `msgs`, `bytes`,
  `deferred` and `channels`. `Record.quiet_mail(days=7)` adds it up by
  channel and agent, with a token estimate and its share of uncached input.
  `agyteam --cost` prints it. Turns before this release record nothing.

## [3.18.0] - 2026-10-29

### Added
- **Recall's judge can be a command of your own.** Set the roster's
  `memory_recall.judge_via` to an argv list, e.g.
  `["/usr/bin/python3", "/opt/team/judge.py"]`, for a team that has a model
  SDK but neither `GEMINI_API_KEY` nor the agy CLI. Before this, such a team
  had no judge, and recall offered only names. The prompt goes to the
  command's stdin, and its stdout is the JSON answer (fenced, or on the last
  line). A nonzero exit or no JSON falls back to names, as a failed judge
  does. It runs in an empty directory with the supervisor's environment.
  The same command writes memory cues and spots recall misses.

## [3.17.0] - 2026-10-29

### Added
- **Channels can wake some members on every post.** A channel's `wake` list
  names members that every post wakes, mention or not. Set it with
  `actions.set_channel_wake(team_dir, channel, agents)`. It suits an agent
  that owns a channel's work, such as a docs agent in `#docs`, so a teammate
  hands work off by posting there. Only members can be on it, and removing
  a member takes them off it. A post never wakes its author, and quiet kinds
  wake nobody. `list_channels` says who every post wakes ("every post wakes
  you" to that agent). Agent posts and thread replies wake the list too.
- `Transport.post` takes `wake`, the members to wake besides those
  mentioned. They are not recorded as mentions. A transport whose `post`
  lacks the parameter still works: they are passed as mentioned.

### Fixed
- A channel post of a quiet kind (`fyi`, `status`, `ack`) no longer
  reports the agents it mentions under `woke`: it wakes nobody.

## [3.16.0] - 2026-10-29

### Added
- **Agents can see who has room.** `list_teammates` now says how busy each
  teammate is, and the caller too. For each: working now or idle, waking
  mail not yet picked up, and the share of the last hour and day spent in
  turns. A last line says where the caller stands ("Over the last hour you
  were busier than 2 of your 3 teammates"). Its description asks agents to
  balance both ways. If you are among the busiest and part of your work
  fits a less busy teammate's role, hand that part over. If you are among
  the least busy, offer the busiest your help. The wake prompts point at
  it where they mention delegating.
- **`Record.load()`**: per agent, `working`, `since`, `waiting`, `busy`
  (shares of the last hour and day) and all-time `busy_s` and `turns`. It
  is timed from `turn` and `failure` events and the turn in flight. agy-chat
  shows it in its Agents list.

### Changed
- `doctor` counts `list_teammates` entries by their lines, so the caller's
  own line and the summary are not counted as teammates.

## [3.15.0] - 2026-10-29

### Changed
- **A running team's hop budget is a rate.** It allows `--max-hops` wakes
  in any `AGYTEAM_HOP_WINDOW` seconds (default 600). It used to reset only
  once no turn was in flight, which a busy team, or one long turn, may
  never reach. Until it did, no agent woke, and nothing said why. A
  one-shot episode still counts its whole run.
- **The user's messages are never held by the hop budget.** The budget
  bounds agents waking agents. A message from the user is a new stimulus,
  so it wakes its recipient even when the budget is spent.

### Added
- **`held` presence.** `Record.presence()` reports `held` for an agent
  whose waking mail the hop budget is holding back, with how much of the
  budget is used. The supervisor's heartbeat carries `held` and `hops`, and
  logs once when it starts holding mail.

## [3.14.0] - 2026-10-29

### Added
- **`Record.recall_stats(agent)`**: how recall has gone for an agent, from
  its `recall` and `recall_miss` events. Per day for the last two weeks:
  wakes, wakes offered memories, memories offered, misses, judge errors.
  Per memory, over all time: times offered, hinted and missed. Also the
  last ten misses, with the correction and what was learned. agy-chat
  draws it on its Memories page.

### Fixed
- **A reply to a reply disappeared.** An agent answering the operator's
  reply in a thread named that reply's id, as the tools invited. Stored
  as is, it hung off a message no client shows a thread under. It reached
  neither the channel nor the thread, and the agent believed it had
  answered. A reply now goes under its thread's first message, whichever
  message of the thread it names: channel posts, direct messages,
  agents' and the operator's alike. The record shows replies already
  stored under a reply in their thread too, so lost answers reappear. The
  `thread` parameter of `send_to_teammate` and `post_to_channel` now says
  that any message in the thread will do.

## [3.13.0] - 2026-10-29

### Added
- **Recall: an agent's own memories are put in front of it, per turn.**
  Agents saved good memories and did not read them back. Now, before a
  turn, the incoming mail is the query: candidates come from embeddings
  (with `GEMINI_API_KEY`) or from words and cues (without one). A Flash
  judge, through the API or the agy CLI, picks at most three that apply.
  They come with the wake as "You learned this N days ago (id): ...".
  Without a judge, only names are offered. Recall prepares off the dispatch
  loop and never holds up another agent. A correction that restates a
  memory the agent was not shown is a `recall_miss`, and teaches that
  memory the missed request's words. Off by default: `"memory_recall": true`
  in the roster. See "Recall" in the README and `bench/recall/`, which
  measured it on real memories with up to 10,000 distractors.
- `bench/recall/`: the recall benchmark. Its data stays outside the
  repository.

### Fixed
- **`./run` with a stale virtual environment.** After the system Python was
  upgraded (3.12 to 3.14), `.venv/bin/python` pointed at nothing, and `./run`
  failed. It now notices and rebuilds the environment.

## [3.12.0] - 2026-10-28

### Changed
- **Distills asked of a running supervisor run in parallel, alongside the
  team's work.** `--distill-all` or `--cycle-all` with a daemon running used
  to distill one agent after another, and the daemon's dispatch loop waited
  on each, so no other turn could start. Each requested distill or cycle now
  starts as a turn of its own when its agent is between turns, and is
  recorded when it ends. If the supervisor restarts mid-distill on a runtime
  that cannot resume turns, the request goes back on the queue, so the
  command waiting for it still gets an answer.

## [3.11.1] - 2026-10-27

### Fixed
- **An @mention in a direct message reached nobody.** A DM, or a reply in a
  thread under one, went only to the agent it was addressed to; `@ada can you
  help?` in it did not wake Ada, though the same words in a channel did.
  `actions.dm` now gives each agent it mentions (by name, alias, any case, or
  past a team prefix) a copy, which wakes it, saying it was mentioned in the
  operator's message to the other agent. Group words (`@all`, `@here`) do
  nothing in a DM.

## [3.11.0] - 2026-10-27

### Added
- **The task tree.** Tasks have a `parent` (one each, cycles refused), a
  `level` (set, or worked out from what is under it; names from roster
  `task_levels`, default task/project/program/portfolio), a `priority`
  (P0-P4), `auto_close`, and `archived` (the operator's; it hides a whole
  branch). `tasks.tree()` and `Record.task_tree()` give each task's path,
  closed/total under it, and tokens over its subtree.
- When a parent's last open child closes, its owner (or the operator) is
  told once, or, with `auto_close`, the parent closes itself (not over a
  failed child) and the check climbs.
- `create_task(parent, level, priority, auto_close)`. With no parent, a new
  task goes under the one task the agent is working on, if there is exactly
  one, and the result says so. `update_task` takes the same fields;
  `list_tasks(under=<id>)` shows a branch as a tree and hides archived
  branches unless asked.
- A wake about a task includes what it is part of, and the top task's note.
- The brief has a short section on how work is organised.
- `actions.migrate_project_labels`: each project label becomes a level-1
  parent task, its tasks under it; all-closed labels become closed, archived
  parents. `actions.create_task` and `update_task` take the tree fields.

### Changed
- `project` is optional on `create_task` (a subtask takes its parent's).
  Existing callers that pass it are unaffected.

## [3.10.1] - 2026-10-27

### Fixed
- **`Record.task_usage` counted no inferred turns on real teams.** Tasks are
  stamped in UTC ISO and turns in local time, and the two were compared as
  text. The 3.9.0 memory-review evidence compared failed tasks the same
  way. Both now compare instants (`agyteam.record.instant`, which reads
  either kind).
- **An alias set through `actions.update_agent` was never used.** It wrote an
  `aliases` list, but the roster's field is `alias`, a single name the agent
  is shown by and answers to as @alias. `AGENT_FIELDS` now has `alias`.

## [3.10.0] - 2026-10-27

### Added
- **Tokens per task**: `Record.task_usage()`. A turn woken by a message
  naming tasks counts toward them ("direct"). Any other turn counts toward
  the task its agent owned and was working (claimed, running, review) when
  the turn ended ("inferred"). Each task also gets a per-agent breakdown.
- **Bookmarks**: on channels (`actions.set_channel_bookmarks`, kept in
  `channels.json`) and on tasks (`links`, `actions.set_task_links`), each a
  list of `{title, url}`.
- **Pictures** for agents and the operator: `actions.set_avatar`,
  `Record.avatars()`, files in `<team_dir>/avatars/<name>.<ext>`.
- **Attachments**: `actions.attach` keeps a file the operator shares in
  `<team_dir>/attachments/` and returns its absolute path for the message.

## [3.9.0] - 2026-10-23

### Added
- **`memory_model` / `memory_effort`** (roster, or one agent's entry): run
  distill, memory review and retro turns on a stronger model while work
  turns stay on the agent's own. It needs a runtime that switches models
  inside a conversation (the agy CLI does); otherwise memory turns run on the
  agent's model and the supervisor says so once. A model the runner does not
  offer is skipped. Runners gain `set_turn_model` / `clear_turn_model`,
  honoured by `resolved_model`. `actions.update_agent` and `add_agent` take
  `memory_model` and `memory_effort`.
- **Memory reviews see outcomes**: reviews that asked the agent for changes,
  its failed or cancelled tasks, and what the operator told it since its
  last review. Failed turns are left out, as runtime noise.

### Changed
- Distill and review prompts, the brief, and `save_memory` / `merge_memories`
  descriptions ask for lessons that carry over to the next task rather than
  values true only for this one, and for descriptions that say when a memory
  applies. A review treats a never-read memory as possibly unfindable and
  fixes its description first. From a memory-writing benchmark (Letta's
  FrontierMemory): memories that recorded one task's file sizes did not
  transfer, and one lesson split four ways was never found.

## [3.8.0] - 2026-10-22

### Added
- **Memory history**: the memory server logs every save, read, delete and
  merge to `memory_log.jsonl`, whatever the store. `Record.memory_stats(agent)`
  gives age, revisions, reads and last read; for history from before the
  log, it counts the event log's `read_memory` calls.
- **`merge_memories`** (a memory tool): replaces several memories with one
  the agent writes, archives the sources, and keeps their history.
- **Memory archive**: `delete_memory` and merges copy what they remove to
  `memory_archive/<agent>/`. `actions.archived_memories` and
  `actions.restore_memory` list and restore them.
- **Memory review turns**: an agent goes over its own memories with their
  history and `review_memory`'s flags, and merges, rewrites and deletes. The
  daemon queues one at an agent's first 10 memories, at 25/50/100/200/400/800,
  and weekly after changes, and runs it between the agent's turns.
  `--review-memory`, `--review-memory-all` and `actions.review_memory` ask
  for one. Each is recorded as a `memory_review` event. Configure with
  roster `memory_review` (or `false`).
- **Norm candidates**: `Record.norm_candidates()` finds the same lesson in
  three or more agents' memories, and retros are shown them.
- `Record.memory_archive(agent)`; `memory_log.open_store(team_dir, agent)`.

### Fixed
- The operator's memory actions opened an agent's store by the default
  layout. Where `AGYTEAM_DURABLE_DIR` puts agents elsewhere, they edited
  memories the agent never reads. They now open the store the agent's own
  server does.

## [3.7.1] - 2026-10-20

### Fixed
- The implicit `#general` (a team with no `channels.json`) was written down
  as a fixed member list the first time any channel changed, so agents added
  after that were not in it. It is now saved as an `everyone` channel and
  keeps following the roster.

## [3.7.0] - 2026-10-20

### Added
- **Graceful restart.** A restart request (`./run restart`,
  `python -m agyteam.supervisor --restart`, `actions.restart`, or SIGHUP)
  makes the driving supervisor drain: it starts no new turns, mail keeps
  queuing, and the turns in flight finish. Then a daemon restarts itself in
  place (same pid, arguments and environment) on the installed code.
  `--now` cancels the turns in flight instead, and their mail goes back. The
  heartbeat now records `version`, `started`, `restartable` and `draining`.
- **`python -m agyteam.update` / `./run update`**: one command that updates
  agy-team where it is installed (a git checkout fast-forwards, a pip
  install from git moves to the newest release tag), reinstalls the plugin,
  and gracefully restarts every running team. For a supervisor from before
  graceful restart, it waits for a moment with no turn in flight, then stops
  and starts it. `--check`, `--to`, `--now`, `--no-code`, `--no-restart`,
  `--no-wait`, `--team-dir`, `--json`.
- **Channels that follow the roster**: `everyone=True` on `create_channel`
  and `set_members`. An agent added later is a member without anyone adding
  it.
- **Admin actions** for clients: `add_agent` (which joins every open channel
  by default), `update_agent` (role, model, effort, principal, tools_off,
  aliases), `remove_agent` (which also removes it from channels), `norms` /
  `set_norms` (recorded as a `norms_edited` event), and `memories` /
  `save_memory` / `delete_memory` for one agent's store, opened for that
  team. Roster edits go through the roster's history, so a running
  supervisor adopts them instead of putting them back.

### Changed
- README: `./run stop` cancels the turns in flight; to keep them, use
  restart or update.

## [3.6.0] - 2026-10-20

### Added
- **Distills asked from outside go through the driving supervisor.**
  `--distill`, `--cycle`, `--distill-all`, `--cycle-all` and
  `--nightly-distill` (and `agyteam.supervisor.distill`/`cycle`) queue the
  request (`distill_requests.jsonl`) when another supervisor drives the
  team. That supervisor runs it when the agent is between turns and records
  `distill_request_done`. The command waits for the result, up to
  `AGYTEAM_DISTILL_WAIT_S` (900 s); anything not done by then still runs.
- **Distill ahead of an allowance running out.** At the first warning that a
  model is near its weekly `model_allowance`, the agents working on it
  distill and keep their conversations, while the model can still run a
  distill. Turn it off with roster `"policy": {"distill_before_allowance": false}`.
- `boolean` arguments in the tool servers, with `mcp_base.flag` and
  `mcp_base.check_args`.

### Changed
- `create_task`'s `requires_review` is declared a boolean. The words for one
  (`"true"`, `"no"`, ...) are still accepted.
- Tool arguments are checked against their declared types before a handler
  sees them. A number or boolean sent for a text field becomes its text,
  rather than being dropped as if it were absent.

### Fixed
- **`--distill` ran into a live turn.** While a daemon drove the team, it
  woke the agent in a second process alongside the daemon's turn, because it
  checked only its own process's turns. `distill` also never checked for a
  turn in flight at all; now it skips the agent.
- **`requires_review: true` made an ungated task.** A JSON boolean, or a typo
  like `"ttur"`, was read as false without a word. Now `true` is true, and
  anything that is not a yes or a no is an error the agent sees.
- A distill that fails because the account is out of quota says so: the
  conversation is kept, so nothing is lost, and a `distill_deferred` event
  records it.
- README: training is described as it works. Most of it is conversation that
  lands in each agent's memories; a retro writes only norms and is optional.
  The distillation triggers are listed in full. Model examples no longer use
  names the CLI refuses.
- The brief no longer tells agents their memory index is "below"; they read
  it with `memory_index`.

## [3.5.0] - 2026-10-20

### Added
- **Channels can be archived, deleted and restored**
  (`actions.archive_channel` / `delete_channel` / `restore_channel`,
  `channels.archive` / `delete` / `restore`).
  - Archived: read-only, and out of every agent's `list_channels` and
    channel membership.
  - Deleted: archived, and hidden from clients (`Record.search` skips it).
    Its messages stay in `bus.jsonl`, the team's record, and the name cannot
    be reused until it is restored.
  - `channels.active()` lists the open ones.
- **Tasks name the channel they are discussed in** (`channel=` on
  `create_task` / `update_task`, the tools included; `""` unlinks). A status
  change on a linked task is noted in that channel as a quiet `status`
  line.
- **Board statuses.** `icebox` is parked work: not claimable, reminders
  paused, and only the operator takes it back out. `review` means done and
  waiting on an approved review; `complete_task` still requires the review.
  Common spellings map to them (`backlog`, `in_review`, ...). `rank` orders a
  task within a column.
- **The operator moves any card**: `actions.create_task` and
  `actions.update_task` (status, owner, title, project, note, channel,
  deadline, rank); `tasks.update(by="user")` is no longer limited to unowned
  tasks. The owner is told, waking them when they should stop (iced or
  cancelled mid-work) or start (handed the task).
- **Aliases.** An agent's roster `alias` resolves wherever a name is taken
  (`send_to_teammate`, @mentions), is shown in the brief and in
  `list_teammates`, and is for clients to display. `roster.aliases()`, and
  `resolve_name(..., aliases)`.
- **The operator's handle.** The roster's `operator: {"name", "handles"}`
  tells agents who the user is. `send_to_teammate(to="Matt")` reaches the
  user, and `@Matt` in a channel is recorded in the post's `mentions` as
  `user` without waking anyone. The user stays `user` on the bus.
  `Record.operator()`.

### Changed
- The roster refuses a name, alias or operator handle that would mean two
  things (ignoring case), and an alias that is not a handle.
- @mentions may contain a dot inside the name (`@a.b`), not at its end.

## [3.4.0] - 2026-10-20

### Added
- `runner.team_runner(team_dir, runner_flag=None)` -> `(spec, config,
  source)`: the one resolver for which runner a team runs on (`--runner`,
  then the roster's `supervisor` block, then `AGYTEAM_RUNNER`, then the
  default). `list_models`, `model_available`, `runner_class` and
  `capabilities` take `team_dir=` to answer for that team.
- `Supervisor(..., inspect_only=True)`: a supervisor that reports and never
  drives the team or touches its ledger.
- `--status` also shows whose turn is running, read from `inflight.json`
  without loading it.

### Fixed
- **`--status` wiped `inflight.json`.** It builds a Supervisor to peek at
  the queues, and `Supervisor.__init__` loaded the ledger with a runner that
  resumes nothing, before anything asked whether this process drives the
  team. Every live turn was recorded as a failure ("supervisor restarted
  mid-turn") and an empty ledger was saved over the live supervisor's.
  `--distill`, a retro, and a supervisor about to be refused the team did
  the same. A Supervisor now loads and saves the ledger only when no other
  process holds the team's lock, or once it claims the team itself.
- **Which models the team's runner offers was asked of the environment.**
  `Record.models()`, `agyteam.doctor`, `agyteam.models` (`available`,
  `list`, and the check on `set`), `lifecycle status` and `my_capabilities`
  never read the roster's `supervisor` block. From any process without
  `AGYTEAM_RUNNER` / `AGYTEAM_RUNNER_CONFIG` exported, such as a chat
  client, they described the default runner or nothing, and a model change
  was checked against the wrong runner. They now use `team_runner`, and
  doctor prints where the runner came from.

## [3.3.0] - 2026-10-19

### Fixed
- **Under `--inbox-pull`, mail pulled mid-turn is no longer lost when the
  turn fails.** Reported downstream: an agent sends an early progress note,
  a teammate's mail arrives while the turn runs, and the agent's
  `check_inbox` marks it read; if the turn then crashed, that mail was
  gone. The supervisor restored only the batch it had woken the agent with,
  and only if the turn had sent nothing. Now `check_inbox` writes a receipt
  before marking anything read during a supervised turn. A failed turn gives
  back everything on its receipt that is no longer in the inbox, once, and
  a successful turn discards the receipt.

### Added
- `Message.redelivered` (`"redelivered"` in the inbox record): set on mail a
  failed turn took, saying what that turn had already sent, and shown first
  when the agent reads it, so a turn that answered before it died is not
  simply redone.
- `receipts/<agent>.jsonl` in the team directory: one exists only while a
  supervised pull-mode turn is open, so an agent run by hand keeps none.

## [3.2.0] - 2026-10-19

### Added
- **The supervisor guards the roster.** Every permission an agent has is in
  `roster.json`, and an agent with a shell runs as the user who wrote it.
  Reported from downstream testing: a test agent given no permissions was
  refused an edit, built the roster's path in pieces to get past the check,
  granted itself access, edited the test script and finished its task. The
  supervisor now keeps the roster it accepted. A change made while an
  agent's turn is running, and not written by agyteam itself, is put back
  and kept as `roster.rejected-<time>.json`. A `roster_reverted` event names
  the agents that were running, and the operator gets a `blocker` message,
  which does not count as an answer to the user. A change made while no turn
  runs is adopted. This is detection, not a boundary: see Known limits in
  the README.
- `roster_history.jsonl`: `roster.save` records each write by content hash
  before making it. This is how the supervisor tells `lifecycle` and the
  roster admin tools apart from an agent editing the file.
- `agyteam.doctor` warns when `roster.json` is writable by the user it runs
  as, which on most setups means by the agents too.

### Fixed
- **No agent writes the team directory, confined or not.** The rule was
  enforced only for agents with a declared workspace, so an agent given no
  permissions was the one agent that could rewrite them. File tools and
  shell writes (redirects, `cp`/`mv` destinations, `sed -i`, ...) into it are
  refused, on the SDK runner too. The refusal asks the agent to request a
  missing permission rather than work around it.
- **`agyteam.doctor` no longer eats a live agent's mail.** It probed
  `check_inbox` as the first agent on the roster, which marked that agent's
  real messages read and printed them only to the preflight. It now sees and
  acknowledges only its own probe, and sends the probe as `fyi` so a running
  supervisor does not wake the agent for it.
- `roster.save` writes atomically. A reader between the truncate and the
  write saw an empty roster.

## [3.1.0] - 2026-10-18

### Added
- **The roster's `supervisor` block** (`runner`, `runner_config`, `manager`,
  `inbox_pull`): how a team is run, kept with the team, so a supervisor
  started by a client with none of your environment runs it the same way.
  `--runner` on the supervisor command line; the heartbeat records the
  runner, the manager and where each came from.
- **Team-prefixed handles**: `@Ada` and `send_to_teammate(to="Ada")` reach
  `at-Ada` when exactly one agent can be meant (exact name, then case, then a
  name ending in `-Ada`, `_Ada` or `.Ada`). `agyteam.roster.resolve_name`.
- **Document-fit reviews**: `record_review(..., deliverable, criteria)` --
  each requirement either quoted verbatim from the deliverable (checked) or
  marked unmet with a reason. Approval needs every criterion met; a request
  for changes needs at least one unmet. Code reviews still need a proof.
- **`switches_model_in_conversation`** on runners: a model change on a
  runtime that switches in place (the agy CLI, measured) keeps the
  conversation instead of distilling and cycling it. Host runners declare it
  in `capabilities`.
- **One supervisor per team**: a lock (`supervisor.lock`); a second
  supervisor refuses the team and leaves the live one's heartbeat alone.

### Fixed
- A supervisor started by a client used the client's runner and a guessed
  manager: wakes failed and conversations were lost.
- Turns that time out no longer count toward retiring a conversation; a slow
  agent kept its context.
- Under `inbox_pull`, a successful turn no longer marks the whole batch read;
  only the pages the agent opened are.
- **Review gate window**: an author's work now counts from the start of the
  episode in progress, or of the one that just finished when no new one has
  begun. It used to count only from the end of the last finished episode,
  so a review recorded after an episode could not name work done in it, and
  passed only when the work and the episode's end fell in the same second.
  Work from before that episode still does not count. The supervisor records
  an `episode_start` event in `events.jsonl` to mark where the window opens.
  For episodes recorded before this change, the start is worked out from
  their `duration_s`.

## [3.0.0] - 2026-10-18

The first release under semantic versioning. `v1.0` and `v2.0` were
milestone tags on the early (claw-agy) code and are not semver releases;
anything installed between them and this tag reported itself as `0.1.0`.
Everything below is relative to `v2.0`.

### Added
- **Teams of persistent agents on Antigravity**: the agy CLI plugin (four MCP
  servers: bus, memory, introspection, tasks), a reactive supervisor that
  wakes agents when mail arrives, and runners for the agy CLI (default), the
  Antigravity SDK, a mixed roster, and any host that can start, deliver and
  signal a turn (`HostRunner`, with generic `hook_pre_tool_use` and
  `hook_stop`).
- **Concurrent dispatch** with backoff, escalation, a persisted in-flight
  ledger that survives restarts, and a budget halt that stops the team once
  when the account is exhausted.
- **Channels, threads and mention-only waking** (`post_to_channel`,
  `list_channels`, `thread=`): unmentioned members read posts on their next
  wake; a byte budget keeps a busy channel out of the wake prompt.
- **Tasks and reminders** (`check_after`, `until` conditions, deadlines,
  evidence-gated closure, `requires_review`, operator waivers) and a sweep any
  scheduler can run.
- **Review gate**: proof-backed reviews by a teammate who is not the author
  and who did no work outside the record.
- **Learning**: memory with provenance and correction, retrospectives that
  write team norms, distill-then-cycle (auto, all-at-once in parallel, and a
  scheduled daily sweep), and `distill_only` for hosts that compact.
- **Model choice**: `python -m agyteam.models` overrides per agent or for
  everyone, with expiry, applied as a cycle; weekly usage and allowances;
  each runner's model list, with unavailable models refused and flagged.
- **One policy for every runtime** (`tools_off`, `allowed_send_to`,
  `assigns_tasks`, workspaces, `refuse_paths`, private agent workspaces,
  detach/forbidden commands, MCP-server scoping, inbound message caps).
- **A client API**: `agyteam.record` (read and follow the record) and
  `agyteam.actions` (operator actions); [agy-chat](https://github.com/roelle/agy-chat)
  is built on it.
- **Instruments**: an offline suite of ~600 tests, live evals, a cold-start
  convergence bench with an execution-graded scale suite run in Docker, and
  `agyteam.doctor`.

### Changed
- The Antigravity SDK is an optional extra: `pip install "agyteam[sdk]"`. The
  core is standard library only.
- The seeded roster pins no model; choose them with `agyteam.models`.
- No runner declares `supports_containment`: an agent with a shell is
  contained only by what contains the process.
- Licensed under MIT.

## [2.0] - 2026-09-08
Milestone tag (pre-semver): session cycling, role-scoped tools, an optional
MCP memory server.

## [1.0] - 2026-09-08
Milestone tag (pre-semver).

[Unreleased]: https://github.com/roelle/a-team/compare/v4.62.0...HEAD
[4.62.0]: https://github.com/roelle/a-team/compare/v4.61.3...v4.62.0
[4.61.3]: https://github.com/roelle/a-team/compare/v4.61.2...v4.61.3
[4.61.2]: https://github.com/roelle/a-team/compare/v4.61.1...v4.61.2
[4.61.1]: https://github.com/roelle/a-team/compare/v4.61.0...v4.61.1
[4.61.0]: https://github.com/roelle/a-team/compare/v4.60.0...v4.61.0
[4.60.0]: https://github.com/roelle/a-team/compare/v4.59.0...v4.60.0
[4.59.0]: https://github.com/roelle/a-team/compare/v4.58.0...v4.59.0
[4.58.0]: https://github.com/roelle/a-team/compare/v4.57.0...v4.58.0
[4.57.0]: https://github.com/roelle/a-team/compare/v4.56.1...v4.57.0
[4.56.1]: https://github.com/roelle/a-team/compare/v4.56.0...v4.56.1
[4.56.0]: https://github.com/roelle/a-team/compare/v4.55.0...v4.56.0
[4.55.0]: https://github.com/roelle/a-team/compare/v4.54.1...v4.55.0
[4.54.1]: https://github.com/roelle/a-team/compare/v4.54.0...v4.54.1
[4.54.0]: https://github.com/roelle/a-team/compare/v4.53.1...v4.54.0
[4.53.1]: https://github.com/roelle/a-team/compare/v4.53.0...v4.53.1
[4.53.0]: https://github.com/roelle/a-team/compare/v4.52.0...v4.53.0
[4.52.0]: https://github.com/roelle/a-team/compare/v4.51.0...v4.52.0
[4.51.0]: https://github.com/roelle/a-team/compare/v4.50.0...v4.51.0
[4.50.0]: https://github.com/roelle/a-team/compare/v4.49.0...v4.50.0
[4.49.0]: https://github.com/roelle/a-team/compare/v4.48.0...v4.49.0
[4.48.0]: https://github.com/roelle/a-team/compare/v4.47.0...v4.48.0
[4.47.0]: https://github.com/roelle/a-team/compare/v4.46.0...v4.47.0
[4.46.0]: https://github.com/roelle/a-team/compare/v4.45.0...v4.46.0
[4.45.0]: https://github.com/roelle/a-team/compare/v4.44.0...v4.45.0
[4.44.0]: https://github.com/roelle/a-team/compare/v4.43.0...v4.44.0
[4.43.0]: https://github.com/roelle/a-team/compare/v4.42.0...v4.43.0
[4.42.0]: https://github.com/roelle/a-team/compare/v4.41.0...v4.42.0
[4.41.0]: https://github.com/roelle/a-team/compare/v4.40.0...v4.41.0
[4.40.0]: https://github.com/roelle/a-team/compare/v4.39.0...v4.40.0
[4.39.0]: https://github.com/roelle/a-team/compare/v4.38.0...v4.39.0
[4.38.0]: https://github.com/roelle/a-team/compare/v4.37.0...v4.38.0
[4.37.0]: https://github.com/roelle/a-team/compare/v4.36.1...v4.37.0
[4.36.1]: https://github.com/roelle/a-team/compare/v4.36.0...v4.36.1
[4.36.0]: https://github.com/roelle/a-team/compare/v4.35.1...v4.36.0
[4.35.1]: https://github.com/roelle/a-team/compare/v4.35.0...v4.35.1
[4.35.0]: https://github.com/roelle/a-team/compare/v4.34.0...v4.35.0
[4.34.0]: https://github.com/roelle/a-team/compare/v4.33.0...v4.34.0
[4.33.0]: https://github.com/roelle/a-team/compare/v4.32.0...v4.33.0
[4.32.0]: https://github.com/roelle/a-team/compare/v4.31.0...v4.32.0
[4.31.0]: https://github.com/roelle/a-team/compare/v4.30.0...v4.31.0
[4.30.0]: https://github.com/roelle/a-team/compare/v4.29.0...v4.30.0
[4.29.0]: https://github.com/roelle/a-team/compare/v4.28.0...v4.29.0
[4.28.0]: https://github.com/roelle/a-team/compare/v4.27.0...v4.28.0
[4.27.0]: https://github.com/roelle/a-team/compare/v4.26.0...v4.27.0
[4.26.0]: https://github.com/roelle/a-team/compare/v4.25.0...v4.26.0
[4.25.0]: https://github.com/roelle/a-team/compare/v4.24.0...v4.25.0
[4.24.0]: https://github.com/roelle/a-team/compare/v4.23.0...v4.24.0
[4.23.0]: https://github.com/roelle/a-team/compare/v4.22.0...v4.23.0
[4.22.0]: https://github.com/roelle/a-team/compare/v4.21.0...v4.22.0
[4.21.0]: https://github.com/roelle/a-team/compare/v4.20.0...v4.21.0
[4.20.0]: https://github.com/roelle/a-team/compare/v4.19.0...v4.20.0
[4.19.0]: https://github.com/roelle/a-team/compare/v4.18.0...v4.19.0
[4.18.0]: https://github.com/roelle/a-team/compare/v4.17.0...v4.18.0
[4.17.0]: https://github.com/roelle/a-team/compare/v4.16.0...v4.17.0
[4.16.0]: https://github.com/roelle/a-team/compare/v4.15.0...v4.16.0
[4.15.0]: https://github.com/roelle/a-team/compare/v4.14.0...v4.15.0
[4.14.0]: https://github.com/roelle/a-team/compare/v4.13.0...v4.14.0
[4.13.0]: https://github.com/roelle/a-team/compare/v4.12.0...v4.13.0
[4.12.0]: https://github.com/roelle/a-team/compare/v4.11.0...v4.12.0
[4.11.0]: https://github.com/roelle/a-team/compare/v4.10.0...v4.11.0
[4.10.0]: https://github.com/roelle/a-team/compare/v4.9.0...v4.10.0
[4.9.0]: https://github.com/roelle/a-team/compare/v4.8.1...v4.9.0
[4.8.1]: https://github.com/roelle/a-team/compare/v4.8.0...v4.8.1
[4.8.0]: https://github.com/roelle/a-team/compare/v4.7.0...v4.8.0
[4.7.0]: https://github.com/roelle/a-team/compare/v4.6.0...v4.7.0
[4.6.0]: https://github.com/roelle/a-team/compare/v4.5.0...v4.6.0
[4.5.0]: https://github.com/roelle/a-team/compare/v4.4.0...v4.5.0
[4.4.0]: https://github.com/roelle/a-team/compare/v4.3.0...v4.4.0
[4.3.0]: https://github.com/roelle/a-team/compare/v4.2.0...v4.3.0
[4.2.0]: https://github.com/roelle/a-team/compare/v4.1.0...v4.2.0
[4.1.0]: https://github.com/roelle/a-team/compare/v4.0.2...v4.1.0
[4.0.2]: https://github.com/roelle/a-team/compare/v4.0.1...v4.0.2
[4.0.1]: https://github.com/roelle/a-team/compare/v4.0.0...v4.0.1
[4.0.0]: https://github.com/roelle/a-team/releases/tag/v4.0.0
[3.24.0]: https://github.com/roelle/agy-team/compare/v3.23.0...v3.24.0
[3.23.0]: https://github.com/roelle/agy-team/compare/v3.22.0...v3.23.0
[3.22.0]: https://github.com/roelle/agy-team/compare/v3.21.0...v3.22.0
[3.21.0]: https://github.com/roelle/agy-team/compare/v3.20.0...v3.21.0
[3.20.0]: https://github.com/roelle/agy-team/compare/v3.19.0...v3.20.0
[3.19.0]: https://github.com/roelle/agy-team/compare/v3.18.0...v3.19.0
[3.18.0]: https://github.com/roelle/agy-team/compare/v3.17.0...v3.18.0
[3.17.0]: https://github.com/roelle/agy-team/compare/v3.16.0...v3.17.0
[3.16.0]: https://github.com/roelle/agy-team/compare/v3.15.0...v3.16.0
[3.15.0]: https://github.com/roelle/agy-team/compare/v3.14.0...v3.15.0
[3.14.0]: https://github.com/roelle/agy-team/compare/v3.13.0...v3.14.0
[3.13.0]: https://github.com/roelle/agy-team/compare/v3.12.0...v3.13.0
[3.12.0]: https://github.com/roelle/agy-team/compare/v3.11.1...v3.12.0
[3.11.1]: https://github.com/roelle/agy-team/compare/v3.11.0...v3.11.1
[3.11.0]: https://github.com/roelle/agy-team/compare/v3.10.1...v3.11.0
[3.10.1]: https://github.com/roelle/agy-team/compare/v3.10.0...v3.10.1
[3.10.0]: https://github.com/roelle/agy-team/compare/v3.9.0...v3.10.0
[3.9.0]: https://github.com/roelle/agy-team/compare/v3.8.0...v3.9.0
[3.8.0]: https://github.com/roelle/agy-team/compare/v3.7.1...v3.8.0
[3.7.1]: https://github.com/roelle/agy-team/compare/v3.7.0...v3.7.1
[3.7.0]: https://github.com/roelle/agy-team/compare/v3.6.0...v3.7.0
[3.6.0]: https://github.com/roelle/agy-team/compare/v3.5.0...v3.6.0
[3.5.0]: https://github.com/roelle/agy-team/compare/v3.4.0...v3.5.0
[3.4.0]: https://github.com/roelle/agy-team/compare/v3.3.0...v3.4.0
[3.3.0]: https://github.com/roelle/agy-team/compare/v3.2.0...v3.3.0
[3.2.0]: https://github.com/roelle/agy-team/compare/v3.1.0...v3.2.0
[3.1.0]: https://github.com/roelle/agy-team/compare/v3.0.0...v3.1.0
[3.0.0]: https://github.com/roelle/agy-team/compare/v2.0...v3.0.0
[2.0]: https://github.com/roelle/agy-team/compare/v1.0...v2.0
[1.0]: https://github.com/roelle/agy-team/releases/tag/v1.0
