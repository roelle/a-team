"""Tests for fork_team: a new team from an existing one.

A fork carries what a team *is* -- its roster, norms and agent memories -- and
none of what it *did*: conversations, the inbox and bus, and runtime logs. The
acceptance case is that the fork starts with the parent's memories and none of
its conversations.
"""
import json
import sys
import tarfile
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ateam import lifecycle


def _make_parent(src: Path) -> None:
    """A team directory with everything a fork must sort: identity (copied) vs
    history and runtime state (not)."""
    roster = {
        "mission": "Fork me",
        "agents": [
            {"name": "alice", "role": "Principal", "is_principal": True},
            {"name": "bob", "role": "QA", "is_gatekeeper": True},
        ],
        "workspaces": [str(src / "workspaces" / "default")],
    }
    (src / "roster.json").write_text(json.dumps(roster, indent=2))
    (src / "NORMS.md").write_text("# Norms\n- Verify before reporting\n")
    (src / "channels.json").write_text(json.dumps({"channels": ["platform"]}))

    # Identity: agent memories.
    alice_mem = src / "agents" / "alice" / "memory"
    alice_mem.mkdir(parents=True)
    (alice_mem / "core-arch.md").write_text("# Core Architecture\nRemembered fact\n")
    (src / "agents" / "alice" / "MEMORY.md").write_text("- [core-arch] notes\n")
    bob_mem = src / "agents" / "bob" / "memory"
    bob_mem.mkdir(parents=True)
    (bob_mem / "review-log.md").write_text("# Reviews\nRecurring defect\n")

    # History and runtime state: none of this is the team.
    (src / "conversations.json").write_text(json.dumps({"alice": "a conversation"}) + "\n")
    (src / "conversations_retired.jsonl").write_text('{"agent": "alice", "id": "c1"}\n')
    (src / "inbox").mkdir()
    (src / "inbox" / "alice.jsonl").write_text('{"from": "bob", "content": "hi"}\n')
    # An agent directory holds its own inbox, which is not memory and must not
    # ride along in a fork.
    (src / "agents" / "alice" / "inbox").mkdir()
    (src / "agents" / "alice" / "inbox" / "msg.txt").write_text("undelivered")
    (src / "bus.jsonl").write_text('{"sender": "alice", "recipient": "bob"}\n')
    (src / "observer.db").write_text("sqlite-ish")
    (src / "observer.jsonl").write_text('{"event": "start"}\n')
    (src / "events.jsonl").write_text('{"event": "wake"}\n')
    (src / "usage.jsonl").write_text('{"tokens": 1}\n')
    (src / "inflight.json").write_text('{"alice": true}\n')
    (src / ".stop").write_text("")


def test_fork_copies_roster_norms_and_memories():
    with tempfile.TemporaryDirectory(prefix="fork-src-") as src_raw, \
         tempfile.TemporaryDirectory(prefix="fork-parent-") as parent_raw:
        src = Path(src_raw)
        dst = Path(parent_raw) / "newteam"
        _make_parent(src)

        res = lifecycle.fork_team(dst, from_team_dir=src)

        assert res["status"] == "ok"
        assert res["action"] == "fork_team"
        assert res["forked_from"] == str(src.resolve())
        assert sorted(res["agents"]) == ["alice", "bob"]
        assert set(res["components"]) >= {"roster", "norms", "memory"}
        assert res["manifest"]["forked_from"] == src.name

        # Identity carried over.
        assert dst.joinpath("roster.json").is_file()
        assert dst.joinpath("NORMS.md").is_file()
        assert dst.joinpath("agents", "alice", "MEMORY.md").is_file()
        assert dst.joinpath("agents", "alice", "memory", "core-arch.md").is_file()
        assert dst.joinpath("agents", "bob", "memory", "review-log.md").is_file()
        assert dst.joinpath("channels.json").is_file()


def test_fork_does_not_carry_conversations_inbox_or_logs():
    with tempfile.TemporaryDirectory(prefix="fork-src-") as src_raw, \
         tempfile.TemporaryDirectory(prefix="fork-parent-") as parent_raw:
        src = Path(src_raw)
        dst = Path(parent_raw) / "newteam"
        _make_parent(src)

        lifecycle.fork_team(dst, from_team_dir=src)

        for name in ("conversations.json", "conversations_retired.jsonl",
                     "bus.jsonl", "observer.db", "observer.jsonl",
                     "events.jsonl", "usage.jsonl", "inflight.json",
                     ".stop"):
            assert not dst.joinpath(name).exists(), f"fork leaked {name}"
        assert not dst.joinpath("inbox").exists(), "fork leaked inbox/"
        # An agent's own inbox is not memory either.
        assert not dst.joinpath("agents", "alice", "inbox").exists(), \
            "fork leaked an agent's inbox"


def test_fork_acceptance_memory_kept_conversations_dropped():
    """The acceptance case: the fork's agents have the parent's memories and
    none of the parent's conversations. Proven file-by-file, not by count."""
    with tempfile.TemporaryDirectory(prefix="fork-src-") as src_raw, \
         tempfile.TemporaryDirectory(prefix="fork-parent-") as parent_raw:
        src = Path(src_raw)
        dst = Path(parent_raw) / "newteam"
        _make_parent(src)

        lifecycle.fork_team(dst, from_team_dir=src)

        # Memory is byte-identical to the parent's.
        parent_mem = src / "agents" / "alice" / "memory" / "core-arch.md"
        forked_mem = dst / "agents" / "alice" / "memory" / "core-arch.md"
        assert forked_mem.read_text() == parent_mem.read_text()

        # No conversation, live or retired, anywhere in the fork.
        for path in dst.rglob("*"):
            assert "conversations" not in path.name, f"conversation artefact: {path}"


def test_fork_refuses_to_fork_onto_itself():
    with tempfile.TemporaryDirectory(prefix="fork-src-") as src_raw:
        src = Path(src_raw)
        _make_parent(src)
        with pytest.raises(ValueError):
            lifecycle.fork_team(src, from_team_dir=src)


def test_fork_onto_existing_requires_overwrite():
    with tempfile.TemporaryDirectory(prefix="fork-src-") as src_raw, \
         tempfile.TemporaryDirectory(prefix="fork-parent-") as parent_raw:
        src = Path(src_raw)
        dst = Path(parent_raw) / "newteam"
        dst.mkdir()
        (dst / "keep.txt").write_text("already here")
        _make_parent(src)

        with pytest.raises(FileExistsError):
            lifecycle.fork_team(dst, from_team_dir=src)
        assert (dst / "keep.txt").is_file(), "failed fork must not touch dst"

        lifecycle.fork_team(dst, from_team_dir=src, overwrite=True)
        assert dst.joinpath("roster.json").is_file()


def test_fork_bundle_manifest_names_the_parent():
    """The bundle a fork writes is shaped like an export bundle, so import_team
    reads it with no second reader -- and it records where it came from."""
    with tempfile.TemporaryDirectory(prefix="fork-src-") as src_raw, \
         tempfile.TemporaryDirectory(prefix="fork-bundle-") as bundle_raw:
        src = Path(src_raw)
        _make_parent(src)

        captured = {}
        real = lifecycle._write_bundle

        def spy(out_p, files_to_add, manifest):
            captured["files"] = dict(files_to_add)
            captured["manifest"] = manifest
            return real(out_p, files_to_add, manifest)

        lifecycle._write_bundle = spy
        try:
            with tempfile.TemporaryDirectory(prefix="fork-dst-") as dst_raw:
                lifecycle.fork_team(Path(dst_raw) / "newteam", from_team_dir=src)
        finally:
            lifecycle._write_bundle = real

        assert captured["manifest"]["forked_from"] == src.name
        # The bundle is a positive allowlist: no conversation ever enters it.
        assert not any("conversations" in a for a in captured["files"])
        assert not any("inbox" in a or "bus.jsonl" in a for a in captured["files"])
        assert not any(a.startswith("observer") or "events" in a or "usage" in a
                       for a in captured["files"])


def test_fork_cli_subcommand_runs():
    """The `fork` subcommand exists and dispatches to fork_team."""
    with tempfile.TemporaryDirectory(prefix="fork-src-") as src_raw, \
         tempfile.TemporaryDirectory(prefix="fork-parent-") as parent_raw:
        src = Path(src_raw)
        dst = Path(parent_raw) / "newteam"
        _make_parent(src)

        rc = lifecycle.main(["--team-dir", str(src), "fork", str(dst)])
        assert rc == 0
        assert dst.joinpath("roster.json").is_file()
        assert not dst.joinpath("conversations.json").exists()


def test_fork_leaks_no_other_teams_memory(monkeypatch):
    """A fork is derived from the source team only.

    The legacy memory lookup falls back to the *running* scope's durable root
    when the source team has no agents/<name> dir. Forking team A while the
    process is scoped to team C must not pull C's memory into the fork
    (qa review F1)."""
    with tempfile.TemporaryDirectory(prefix="fork-src-") as src_raw, \
         tempfile.TemporaryDirectory(prefix="fork-parent-") as parent_raw:
        root = Path(src_raw)
        src = root / "A" / "team"
        src.mkdir(parents=True)
        (src / "roster.json").write_text(
            json.dumps({"agents": [{"name": "x", "role": "r"}]}))

        # Team C: the current scope, with memory for the same agent name.
        cur = root / "cur"
        (cur / "team").mkdir(parents=True)
        (cur / "team" / "roster.json").write_text(
            json.dumps({"agents": [{"name": "x", "role": "r"}]}))
        cur_mem = cur / "agents" / "x" / "memory"
        cur_mem.mkdir(parents=True)
        (cur_mem / "k.md").write_text("CURRENT TEAM SECRET")

        monkeypatch.setenv("ATEAM_DURABLE_DIR", str(cur))
        monkeypatch.setenv("ATEAM_TEAM_DIR", str(cur / "team"))

        dst = Path(parent_raw) / "B" / "team"
        lifecycle.fork_team(dst, from_team_dir=src)

        blob = "".join(p.read_text() for p in dst.rglob("*") if p.is_file())
        assert "CURRENT TEAM SECRET" not in blob, \
            "fork pulled another team's memory"


def test_fork_memory_from_source_durable_dir():
    """The source team's own durable agents dir IS copied (the normal layout:
    team at <root>/team, agent memory at <root>/agents)."""
    with tempfile.TemporaryDirectory(prefix="fork-src-") as src_raw, \
         tempfile.TemporaryDirectory(prefix="fork-parent-") as parent_raw:
        root = Path(src_raw)
        src = root / "team"
        src.mkdir(parents=True)
        (src / "roster.json").write_text(
            json.dumps({"agents": [{"name": "x", "role": "r"}]}))
        mem = root / "agents" / "x" / "memory"
        mem.mkdir(parents=True)
        (mem / "k.md").write_text("source memory")

        dst = Path(parent_raw) / "B" / "team"
        lifecycle.fork_team(dst, from_team_dir=src)

        copied = dst / "agents" / "x" / "memory" / "k.md"
        assert copied.read_text() == "source memory"


def test_fork_raises_on_unreadable_roster():
    """A roster that cannot be read stops the fork loudly, rather than
    producing a fork that carries the roster file but no agent memory (qa
    review F2)."""
    with tempfile.TemporaryDirectory(prefix="fork-src-") as src_raw, \
         tempfile.TemporaryDirectory(prefix="fork-parent-") as parent_raw:
        src = Path(src_raw)
        (src / "agents" / "alice" / "memory").mkdir(parents=True)
        (src / "agents" / "alice" / "memory" / "m.md").write_text("mem")
        (src / "roster.json").write_text("{ not valid json")

        dst = Path(parent_raw) / "newteam"
        with pytest.raises(ValueError):
            lifecycle.fork_team(dst, from_team_dir=src)
        assert not dst.exists(), "a failed fork must not create the destination"


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main(["-v", __file__]))
