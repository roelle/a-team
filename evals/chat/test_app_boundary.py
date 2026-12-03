"""The app sits on a-team; a-team does not know the app is there.

The chat page (ateam/chat) reads a team through ateam.record and changes it
through ateam.actions, plus a few small public helpers. It does not open a
team's files, import a-team's internals or call anything private, and
nothing in a-team but the command line imports it. Kept that way, the app
could be lifted out into its own package by moving a directory -- and a
change to a file format reaches it through record, not through a parser of
its own that drifts.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "ateam"
CHAT = PKG / "chat"

#: What of a-team the app may use. Add to it on purpose, not to get a test green.
PUBLIC = {"actions", "record", "roster", "channels", "scope", "starter", "update"}
#: From the package itself.
PACKAGE_NAMES = {"__version__"}
#: A team's own files: Record knows how to read them, the app does not.
TEAM_FILES = {"roster.json", "bus.jsonl", "tasks.jsonl", "events.jsonl", "reviews.jsonl",
              "channels.json", "edits.jsonl", "inflight.json", "cleared.jsonl", "NORMS.md",
              "MEMORY.md", "heartbeat.json", ".stop", "quota.json"}


def chat_files():
    return sorted(CHAT.rglob("*.py"))


def core_uses(tree):
    """[(line, module, name)] for each thing taken from a-team (not ateam.chat)."""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == "ateam" or a.name.startswith("ateam."):
                    mod = a.name.split(".")[1] if "." in a.name else None
                    out.append((node.lineno, mod, None))
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module == "ateam":
                out += [(node.lineno, None, a.name) for a in node.names]
            elif node.module.startswith("ateam."):
                mod = node.module.split(".")[1]
                if mod != "chat":
                    out += [(node.lineno, mod, a.name) for a in node.names]
    return out


def test_the_app_uses_only_a_teams_public_surface():
    wrong = []
    for f in chat_files():
        for line, mod, name in core_uses(ast.parse(f.read_text(), str(f))):
            where = f"{f.relative_to(ROOT)}:{line}"
            if mod is None and name is None:
                continue                                    # import ateam
            if mod is None:                                 # from ateam import x
                if name not in PUBLIC | PACKAGE_NAMES:
                    wrong.append(f"{where} from ateam import {name}")
            elif mod not in PUBLIC:
                wrong.append(f"{where} ateam.{mod}")
            elif name and name.startswith("_"):
                wrong.append(f"{where} ateam.{mod}.{name}")
    assert not wrong, "the app reaches past a-team's public surface:\n" + "\n".join(wrong)


def test_the_app_calls_nothing_private_in_a_team():
    wrong = []
    for f in chat_files():
        tree = ast.parse(f.read_text(), str(f))
        aliases = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "ateam":
                aliases |= {a.asname or a.name for a in node.names if a.name in PUBLIC}
            elif isinstance(node, ast.Import):
                aliases |= {a.asname for a in node.names
                            if a.asname and a.name.startswith("ateam.")}
                aliases |= {"ateam" for a in node.names if a.name == "ateam" and not a.asname}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                    and node.value.id in aliases and node.attr.startswith("_")
                    and node.attr not in ("__version__", "__file__")):
                wrong.append(f"{f.relative_to(ROOT)}:{node.lineno} {node.value.id}.{node.attr}")
    assert not wrong, "the app calls a-team's private names:\n" + "\n".join(wrong)


def test_the_app_opens_none_of_a_teams_own_files():
    wrong = []
    for f in chat_files():
        for node in ast.walk(ast.parse(f.read_text(), str(f))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value.strip() in TEAM_FILES or node.value.rsplit("/", 1)[-1] in TEAM_FILES:
                    wrong.append(f"{f.relative_to(ROOT)}:{node.lineno} {node.value!r}")
    assert not wrong, "the app names a team's files; read them through Record:\n" + "\n".join(wrong)


def test_nothing_in_a_team_but_the_command_line_imports_the_app():
    wrong = []
    for f in sorted(PKG.rglob("*.py")):
        if CHAT in f.parents or f == PKG / "cli.py":
            continue
        for node in ast.walk(ast.parse(f.read_text(), str(f))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level == 1 and f.parent == PKG:
                    base = "ateam." + base if base else "ateam"
                names = [base] + [f"{base}.{a.name}" for a in node.names]
            if any(n == "ateam.chat" or n.startswith("ateam.chat.") for n in names):
                wrong.append(f"{f.relative_to(ROOT)}:{node.lineno}")
    assert not wrong, "a-team imports the app:\n" + "\n".join(wrong)


def test_the_check_catches_a_reach_past_the_surface():
    tree = ast.parse("from ateam import tasks\nfrom ateam.update import _run\n"
                     "from ateam import actions\nfrom ateam import __version__\n")
    assert core_uses(tree) == [(1, None, "tasks"), (2, "update", "_run"),
                               (3, None, "actions"), (4, None, "__version__")]


# --- what the boundary turned up ------------------------------------------------------

def test_the_update_button_plans_and_updates_with_a_teams_own_code(monkeypatch):
    """The app had its own copy of planning an update, which looked for a
    git checkout one directory too deep (ateam/, not the repository), so the
    button refused a checkout as "installed neither from a git checkout...";
    and a pip update left out the [sdk] extra. It now runs ateam.update's."""
    from ateam import update as core
    from ateam.chat import update as app_update
    assert app_update.plan is core.plan and app_update.update_code is core.update_code
    assert core.checkout() == ROOT
    seen = []
    monkeypatch.setattr(app_update, "plan", lambda: {"kind": "git-tag", "target": "v9.9.9"})
    monkeypatch.setattr(app_update, "update_code", lambda p: seen.append(p) or "checked out v9.9.9")
    monkeypatch.setattr(app_update, "_ateam", lambda args, log: {"teams": []})
    out = app_update.run([], log=lambda *_: None)
    assert out == {"code": "checked out v9.9.9", "teams": []} and seen[0]["target"] == "v9.9.9"


def test_update_check_from_the_command_line_runs(monkeypatch, capsys):
    """`python -m ateam.chat.update --check` named scope without importing it."""
    from ateam.chat import update as app_update
    monkeypatch.setattr(app_update, "plan", lambda: {"kind": "unknown"})
    assert app_update.main(["--check"]) == 0
    assert '"kind": "unknown"' in capsys.readouterr().out


if __name__ == "__main__":
    import sys

    import pytest
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
