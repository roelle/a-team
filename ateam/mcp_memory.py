"""MCP stdio server exposing one agent's durable memory.

Any MCP host can mount it — the agy CLI (plugin mcp_config.json), the
Antigravity hub (~/.gemini/antigravity/mcp_config.json), the google-antigravity
SDK (McpStdioServer), Claude Code.

Storage is pluggable (see ateam/memory.py): the default keeps markdown files
in the agent's durable scope, and ATEAM_MEMORY_STORE swaps in any backend
without changing the agent-facing tools.

This module owns *presentation*; stores own storage. Every backend therefore
produces identical wording — including the honest miss, where a read of an
absent memory returns what does exist rather than letting the model guess.

Workspace: `python -m ateam.mcp_memory <workspace_dir>` (explicit), or omit it
and set ATEAM_AGENT — the workspace resolves to that agent's durable scope, so
memory follows the agent between projects instead of being stranded in whichever
repo it happened to be working in.
"""
import os
import sys

from pathlib import Path

from . import memory_log, memory_meta, origin, scope, steer, trigger_learn, triggers
from .mcp_base import serve, string, tool
from .memory import (MemoryStore, detect_conflicts, extract_provenance,
                     normalize_name, review_memories)
from .memory import load as load_store

TRIGGERS_ARG = ("The calls this memory is about. It is put in front of you before "
                "you make one (the first such call is held while you read it) "
                "instead of being loaded on every wake. Write each as a tool and "
                "what it is called on, like Claude Code permission rules: "
                "'Bash(kubectl *)', 'Bash(git push)', 'send_to_teammate(user)', "
                "'create_task(web*)', 'Edit(*.ipynb)', 'mcp__github__*'; separate "
                "several with ';'. Left out, the memory keeps the triggers it has; "
                "'none' removes them.")

TOOLS = [
    tool("save_memory",
         "Save a durable memory so future sessions of you know it: user "
         "preferences, corrections, facts about systems/projects, lessons "
         "learned. Call it the moment you learn something, not at session end. "
         "Saving under an existing name overwrites it — read first and merge if "
         "unsure. Returns the refreshed memory index, and notifies if the memory "
         "appears to overlap or conflict with an existing one.",
         {"name": string("Short kebab-case topic name, e.g. 'user-preferences'"),
          "description": string("One line for your index saying when this applies, e.g. "
                                "'Before approving a fix: run the real binary, not the "
                                "mocked test'. It is all you see when deciding what to read"),
          "content": string("The memory content in markdown"),
          "why": string("Why this was learned: the situation or trigger that produced "
                        "the lesson, so future sessions can judge if it is still true"),
          "when": string("When this was learned (timestamp, optional, defaults to now)"),
          "triggers": string(TRIGGERS_ARG),
          "pinned": {"type": "boolean",
                     "description": "Show this memory, short, on every wake, whatever the "
                                    "message: for the few principles you must never lose "
                                    "sight of (at most 5 pinned). Left out, it stays as it "
                                    "is; false unpins it"},
          "kind": {"type": "string", "enum": list(memory_meta.KINDS),
                   "description": "principle: a rule for how you work, that applies even to "
                                  "messages that share no words with it; detail (the "
                                  "default): a fact, a recipe, a gotcha. Left out, it "
                                  "stays as it is"}},
         ["name", "description", "content"]),
    tool("read_memory",
         "Read one of your memory files by name; lists available names on a miss.",
         {"name": string("Memory name from your index")}, ["name"]),
    tool("delete_memory", "Delete a memory that is wrong or obsolete. A copy is "
         "kept in the team's memory archive, so the operator can restore it.",
         {"name": string("Memory name")}, ["name"]),
    tool("merge_memories",
         "Replace several memories that say overlapping things with one. Write the "
         "merged content yourself, keeping every concrete detail of the sources "
         "(commands, names, numbers, the reason each was learned): a merge that "
         "turns specific lessons into a general one loses what made them useful. "
         "The sources are archived, and the merged memory keeps their history.",
         {"names": string("Comma-separated names of the memories to merge"),
          "into": string("Name of the merged memory: one of them, or a new name"),
          "description": string("One line for your index saying when this applies"),
          "content": string("The merged content in markdown"),
          "why": string("Why these were merged, and what each came from"),
          "triggers": string(TRIGGERS_ARG + " Left out, the merged memory keeps "
                             "every trigger its sources had.")},
         ["names", "into", "description", "content"]),
    tool("distill_memory",
         "Move a memory that is reference material -- a recipe, a table, a "
         "long how-to -- into a shared note, and keep a one-line pointer to it "
         "as the memory. The note is where the team can read and edit it; the "
         "memory stays short, so it no longer crowds out the lessons that "
         "change how you work. The original is archived; the operator can "
         "restore it. Adds to the note if it exists.",
         {"name": string("The memory to move"),
          "note_path": string("The note to move it to: a path under the shared directory "
                              "(relative paths are taken from there), e.g. "
                              "'wiki/recipes.md'")},
         ["name", "note_path"]),
    tool("memory_index",
         "List everything you remember (name + one-line description each). "
         "Check this before claiming you don't know something.", {}),
    tool("review_memory",
         "Examines stored memories and reports items that deserve a second look: "
         "mutual contradictions, unknown vintage, and conditional lessons whose situation "
         "may have passed. Does not change or delete anything — reports findings so the "
         "agent can decide.",
         {}),
]


def render_index(store: MemoryStore, team=None) -> str:
    entries = store.index()
    if not entries:
        return "# Memory index\n(empty — you have not saved anything yet)"
    learned, muted = trigger_learn.standing(team, store.agent) if team else ({}, set())

    def before(name):
        """The calls it comes up before: the ones it names, marked where
        they have stopped being shown, and the ones learned for it."""
        written = triggers.of(store.read(name) or "")
        trig = [t + (" [not shown: it has not borne on those calls]" if (name, t) in muted else "")
                for t in written]
        trig += [f"{t} [learned]" for t in learned.get(name, []) if t not in written]
        return f" (before {'; '.join(trig)})" if trig else ""

    def marks(name):
        raw = store.read(name) or ""
        return ((" [pinned]" if memory_meta.pinned(raw) else "")
                + (" [principle]" if memory_meta.kind(raw) == "principle" else ""))
    return "# Memory index\n" + "\n".join(
        f"- [{e.name}]{marks(e.name)}{before(e.name)} {e.description}" for e in entries)


def _with_triggers(store: MemoryStore, name: str, content: str, why: str,
                   raw_triggers, keep: list[str]) -> tuple[str, str, list[str]]:
    """(content, why, triggers) to save: the triggers asked for, else those
    the content or the memory already has, written into the content."""
    _, old_why, body = extract_provenance(content)
    trig = (triggers.parse(raw_triggers) if raw_triggers is not None and str(raw_triggers).strip()
            else triggers.of(content) or keep)
    return triggers.with_triggers(body, trig), (why or old_why or ""), trig


def handlers(store: MemoryStore, team=None) -> dict:
    """{tool name: handler(args) -> str} for one agent's store."""
    team = team if team is not None else memory_log.team_dir_here()

    def describe(name):
        return next((e.description for e in store.index() if e.name == name), "")

    def save(a):
        name = normalize_name(a["name"])
        try:
            content, why, trig = _with_triggers(
                store, name, a["content"], a.get("why", ""), a.get("triggers"),
                triggers.of(store.read(name) or ""))
        except triggers.TriggerError as e:
            return f"[error: {e}]"
        old = store.read(name) or ""
        pin = memory_meta.parse_pin(a["pinned"]) if "pinned" in a and a["pinned"] is not None \
            else memory_meta.pinned(a["content"]) or memory_meta.pinned(old)
        kind = memory_meta.parse_kind(a.get("kind")) or (
            memory_meta.kind(a["content"]) if memory_meta.kind(a["content"]) != "detail"
            else memory_meta.kind(old))
        if pin and not memory_meta.pinned(old):
            others = [p["name"] for p in memory_meta.all_pinned(store) if p["name"] != name]
            cap = memory_meta.pin_max(team) if team else memory_meta.PIN_MAX
            if len(others) >= cap:
                return (f"[error: you have {len(others)} pinned memories, the most you can "
                        f"have ({', '.join(others)}); unpin one with save_memory(pinned=false) "
                        f"first, or save this one unpinned]")
        content = memory_meta.compose(content, pin, kind)
        a = {**a, "content": content}
        when = a.get("when")

        # Check for contradictions or overlap against existing memories
        existing = []
        for e in store.index():
            if e.name != name:
                raw = store.read(e.name) or ""
                _, _, body = extract_provenance(raw)
                existing.append((e.name, e.description, body))
        conflicts = detect_conflicts(name, a["description"], a["content"], why, existing)

        created = store.save(name, a["description"], a["content"],
                             why=why, when=when)
        if team and str(a.get("triggers") or "").strip():
            trigger_learn.forget(team, store.agent, name)   # the agent has decided
        memory_log.record(team, store.agent, "save", name, new=bool(created),
                          **origin.stamp(team, store.agent))
        verb = "saved" if created else "updated"
        msg = f"[memory '{name}' {verb}]"
        if pin:
            msg += "\n[pinned: shown, short, on every wake]"
        elif trig:
            msg += (f"\n[it comes up before {'; '.join(trig)}, and is not loaded "
                    f"on a wake]")
            for t, n in triggers.crowded(team, store.agent, trig) if team else []:
                msg += (f"\n[{n} of your memories come up on every {t} call, and one "
                        f"held call shows the {triggers.config(team)['max_memories']} that "
                        f"name it most exactly: name what this one is about, like "
                        f"'{t}(pattern)', so it is the one shown when it matters]")
        if conflicts:
            conflict_lines = "\n".join(f"- '{c['name']}': {c['reason']}" for c in conflicts)
            msg += (
                f"\n\n[conflict warning: this memory appears to overlap or conflict with "
                f"existing memories]\n{conflict_lines}\n"
                f"Please review and reconcile if appropriate."
            )
        return f"{msg}\nCurrent memory index:\n{render_index(store, team)}"

    def read(a):
        name = normalize_name(a["name"])
        content = store.read(name)
        if content is not None:
            memory_log.record(team, store.agent, "read", name)
            return content
        have = ", ".join(e.name for e in store.index()) or "none"
        # Never fabricate on a miss: say so, and show what does exist.
        return f"[no memory named '{name}'. Existing memories: {have}]"

    def delete(a):
        name = normalize_name(a["name"])
        content = store.read(name)
        if content is None:
            return f"[no memory named '{name}']"
        memory_log.archive(team, store.agent, name, describe(name), content,
                           reason="deleted", by=store.agent)
        store.delete(name)
        memory_log.record(team, store.agent, "delete", name)
        return f"[memory '{name}' deleted (archived)]\nCurrent memory index:\n{render_index(store, team)}"

    def merge(a):
        names = [normalize_name(n) for n in str(a.get("names") or "").split(",") if n.strip()]
        into = normalize_name(a["into"])
        missing = [n for n in names if store.read(n) is None]
        if len(set(names)) < 2:
            return "[error: name at least two memories to merge]"
        if missing:
            return (f"[error: no memory named {', '.join(missing)}. Existing: "
                    f"{', '.join(e.name for e in store.index()) or 'none'}]")
        if not (a.get("content") or "").strip():
            return "[error: write the merged content; a merge never drops its sources unread]"
        had = [t for n in names for t in triggers.of(store.read(n) or "")]
        if team:                        # and the ones learned for them
            learned, _ = trigger_learn.standing(team, store.agent)
            had += [t for n in names for t in learned.get(n, [])]
        try:
            content, why, _ = _with_triggers(store, into, a["content"], a.get("why", ""),
                                             a.get("triggers"), list(dict.fromkeys(had)))
        except triggers.TriggerError as e:
            return f"[error: {e}]"
        sources = [store.read(n) or "" for n in names]
        content = memory_meta.compose(content, any(memory_meta.pinned(t) for t in sources),
                                      "principle" if any(memory_meta.kind(t) == "principle"
                                                         for t in sources) else "detail")
        for n in names:
            memory_log.archive(team, store.agent, n, describe(n), store.read(n) or "",
                               reason=f"merged into {into}", by=store.agent)
        store.save(into, a["description"], content, why=why or
                   f"merged from {', '.join(names)}")
        for n in names:
            if n != into:
                store.delete(n)
        memory_log.record(team, store.agent, "merge", into, sources=names,
                          **origin.stamp(team, store.agent))
        return (f"[merged {', '.join(names)} into '{into}'; the sources are archived]\n"
                f"Current memory index:\n{render_index(store, team)}")

    def distill(a):
        name = normalize_name(a.get("name") or "")
        raw = store.read(name)
        if raw is None:
            return f"[error: no memory named {name!r}]"
        note = str(a.get("note_path") or "").strip()
        if not note:
            return "[error: note_path is required]"
        try:
            path = Path(note).expanduser()
            if not path.is_absolute():
                path = scope.load().shared_dir() / path
            path = path.resolve()
        except Exception as e:
            return f"[error: {note!r} is not a path: {e}]"
        if path.suffix.lower() not in (".md", ".markdown", ".txt"):
            return "[error: a note is a .md (or .txt) file]"
        if team:
            from . import policy
            refused = policy.check_tool_policy(store.agent, "write_file",
                                               {"file_path": str(path)}, team_dir=team)
            if refused:
                return refused
        _, _, body = extract_provenance(raw)
        body = memory_meta.strip(triggers.strip(body)).strip()
        desc = describe(name)
        section = f"## {name}\n\n{desc}\n\n{body}\n"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                with path.open("a", encoding="utf-8") as f:
                    f.write("\n" + section)
            else:
                path.write_text(f"# {path.stem.replace('-', ' ').replace('_', ' ')}\n\n"
                                + section, encoding="utf-8")
        except OSError as e:
            return f"[error: could not write {path}: {e}]"
        memory_log.archive(team, store.agent, name, desc, raw,
                           reason=f"distilled to {path}", by=store.agent)
        pointer = triggers.with_triggers(
            f"{desc}. The full text is in {path} (section '{name}'); read it there.",
            triggers.of(raw))
        store.save(name, desc, pointer, why=f"moved to {path}; the original is archived")
        memory_log.record(team, store.agent, "distill", name, note=str(path),
                          **origin.stamp(team, store.agent))
        return (f"[moved '{name}' to {path}; the memory is now a pointer to it, and the "
                f"original is archived]")

    return {"save_memory": save, "read_memory": read,
            "delete_memory": delete, "merge_memories": merge, "distill_memory": distill,
            "memory_index": lambda a: render_index(store, team),
            "review_memory": lambda a: review_memories(store)}


def main(store: MemoryStore):
    table = handlers(store)

    def dispatch(name, args):
        fn = table.get(name)
        return fn(args) if fn else f"[error: unknown tool '{name}']"

    try:
        td = scope.team_dir(os.environ.get("ATEAM_TEAM_DIR"))
        serve(f"a-team-memory:{store.agent}", TOOLS, dispatch,
              footer=lambda: steer.take_notes(td, store.agent))
    finally:
        store.close()


if __name__ == "__main__":
    if len(sys.argv) == 2:                 # explicit workspace (SDK path)
        os.environ.setdefault("ATEAM_WORKSPACE", sys.argv[1])
        agent = os.environ.get("ATEAM_AGENT") or "agent"
    else:
        agent = os.environ.get("ATEAM_AGENT", "")
        if not agent:
            sys.exit("ateam.mcp_memory: pass <workspace_dir> or set ATEAM_AGENT")
    main(load_store(agent))
