"""Finding teams, reading files people click on, and starting supervisors.

Everything about a team's contents goes through ateam.record and
ateam.actions; this module only knows where teams live on disk and how to
start the one process that drives them.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

from ateam.record import Record, instant, is_team

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"}
_TASK_ID = re.compile(r"\btask_[0-9a-f]{6,}\b")
_MESSAGE_ID = re.compile(r"(?<![\w-])[0-9a-f]{12}(?![\w-])")
ARTIFACT_LIMIT = 400_000          # bytes shown inline; more is truncated
TEXT_SUFFIXES = {".py", ".md", ".txt", ".json", ".jsonl", ".csv", ".diff", ".patch",
                 ".log", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".sh", ".js", ".ts",
                 ".html", ".css", ".rst", ".sql", ".c", ".h", ".cpp", ".go", ".rs",
                 ".java", ".kt", ".rb", ""}


class Team:
    """One team: a directory holding roster.json, bus.jsonl and the rest."""

    def __init__(self, team_dir: Path, name: str | None = None):
        self.dir = Path(team_dir).expanduser().resolve()
        self.name = name or (self.dir.parent.name if self.dir.name == "team" else self.dir.name)

    @property
    def durable(self) -> Path:
        """The team's durable root: agents/<name>/ (identity, memory) sits here."""
        return self.dir.parent if self.dir.name == "team" else self.dir

    def roster(self) -> dict:
        return Record(self.dir).roster()

    def roots(self) -> list[Path]:
        """Where a clicked path may be read from: the team's own tree, the
        workspaces its roster declares, and the shared directory."""
        roster = self.roster()
        declared = list(roster.get("workspaces", []))
        for a in roster.get("agents", []):
            declared += list(a.get("workspaces", []))
        out = [self.durable]
        shared = os.environ.get("ATEAM_SHARED_DIR")
        if shared:
            declared.append(shared)
        for p in declared:
            try:
                out.append(Path(p).expanduser().resolve())
            except OSError:
                continue
        return out

    def resolve(self, raw: str, home_too: bool = True) -> tuple[Path | None, str | None]:
        """(path, None) for something this team may show, else (None, why).

        Absolute and ~ paths are taken as they are; a relative one is looked
        for in each root (the team's tree, its workspaces, the shared
        directory). Allowed: anything under a root, and anything in your home
        directory that is not hidden -- an agent's "~/notes.md" is yours to
        read, and ~/.ssh is not something a message should open."""
        raw = (raw or "").strip()
        if not raw:
            return None, "not a path"
        roots = self.roots()
        try:
            cand = Path(raw).expanduser()
            if not cand.is_absolute():
                found = [(r / cand).resolve() for r in roots if (r / cand).exists()]
                cand = found[0] if found else (roots[0] / cand)
            p = cand.resolve()
        except (OSError, RuntimeError):
            return None, "not a path"
        if any(p == r or r in p.parents for r in roots):
            return p, None
        if not home_too:                # someone other than the operator
            return None, "outside this team and its workspaces"
        home = Path.home().resolve()
        if home in p.parents and not any(part.startswith(".") for part in p.relative_to(home).parts):
            return p, None
        return None, "outside this team's workspaces and your home directory"

    def read_artifact(self, raw: str, home_too: bool = True) -> dict:
        """A file's contents for the artifact pane, if it is somewhere this
        team may show (see resolve). Read-only."""
        p, why = self.resolve(raw, home_too)
        if p is None:
            return {"error": why, "path": raw}
        if not p.exists():
            return {"error": "no such file", "path": str(p)}
        if p.is_dir():
            entries = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name))[:300]
            return {"path": str(p), "kind": "dir",
                    "entries": [{"name": e.name + ("/" if e.is_dir() else ""),
                                 "path": str(e)} for e in entries]}
        size = p.stat().st_size
        if p.suffix.lower() in IMAGE_SUFFIXES:
            return {"path": str(p), "kind": "image", "size": size}
        if p.suffix.lower() not in TEXT_SUFFIXES:
            return {"path": str(p), "kind": "binary", "size": size}
        with p.open("rb") as f:
            data = f.read(ARTIFACT_LIMIT)
        text = data.decode("utf-8", errors="replace")
        kind = ("markdown" if p.suffix.lower() == ".md" else
                "diff" if p.suffix.lower() in (".diff", ".patch") or text.startswith("diff --git")
                else "text")
        return {"path": str(p), "kind": kind, "content": text, "size": size,
                "truncated": size > ARTIFACT_LIMIT}

    def memories(self) -> dict[str, list[dict]]:
        """Each agent's saved memories, for the wiki's pages: "content" as
        saved, "body" without its header, and what the header says."""
        rec = Record(self.dir)
        return {name: [{**m, "content": m["content"][:20000], "body": m["body"][:20000],
                        "cut": len(m["content"]) > 20000, "t": instant(m["when"])}
                       for m in sorted(rec.memories(name), key=lambda m: m["name"])]
                for name in rec.agents()}

    def wiki(self) -> dict:
        """Everything the wiki shows, at once, so that turning a page, a
        search and "linked from" ask for nothing more: the norms, the
        memories, and what the tasks and messages they name are called."""
        rec = Record(self.dir)
        norms, memories = rec.norms(), self.memories()
        text = "\n".join([norms, *(f"{m['description']}\n{m['why']}\n{m['body']}"
                                   for ms in memories.values() for m in ms)])
        tasks, ids = set(_TASK_ID.findall(text)), set(_MESSAGE_ID.findall(text))
        gone = {n for n, c in rec.channels().items() if c.get("deleted")}
        return {"norms": norms, "memories": memories,
                "tasks": {t["id"]: {"id": t["id"], "title": t.get("title"), "status": t.get("status")}
                          for t in rec.tasks() if t["id"] in tasks} if tasks else {},
                "messages": {m["id"]: {"from": m.get("from"), "ts": m.get("ts"), "t": instant(m.get("ts")),
                                       "text": " ".join((m.get("content") or "").split())[:160]}
                             for m in (rec.bus() if ids else [])
                             if m.get("id") in ids and m.get("channel") not in gone}}

    # --- the supervisor ------------------------------------------------------------

    def log_path(self) -> Path:
        return self.durable / "supervisor.log"

    def start_supervisor(self) -> dict:
        """Clear a stop and start `python -m ateam.supervisor --daemon` for
        this team, unless one is already running. The runner and manager are
        the team's (its roster's "supervisor" block), else this app's
        environment's (ATEAM_RUNNER...): a-team resolves them."""
        from ateam import actions
        actions.start(self.dir)
        if Record(self.dir).supervisor():
            return {"started": False, "reason": "a supervisor is already running"}
        env = dict(os.environ, ATEAM_TEAM_DIR=str(self.dir))
        env.pop("ATEAM_AGENT", None)
        argv = self.launch_argv() or [supervisor_python(), "-m", "ateam.supervisor", "--daemon",
                                      "--team-dir", str(self.dir)]
        log = self.log_path().open("ab")
        proc = subprocess.Popen(
            argv,
            env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            start_new_session=True)
        return {"started": True, "pid": proc.pid, "log": str(self.log_path())}

    def launch_argv(self) -> list[str] | None:
        """The roster's own command for starting this team's supervisor, if it
        has one: "launch" in its "supervisor" block, an argv list.

            "supervisor": {"launch": ["/opt/team/bin/run-supervisor", "{team_dir}"]}

        For a host where the supervisor needs more than this app can give it
        -- another interpreter, a wrapper that sets up credentials or a
        container -- so that Start runs the team the way its operator does.
        "{team_dir}", "{team}" and "{python}" in an argument are filled in,
        and a leading ~ expanded. It is started with ATEAM_TEAM_DIR set, and
        is expected to run the supervisor as a daemon (--daemon) and leave."""
        block = self.roster().get("supervisor")
        launch = block.get("launch") if isinstance(block, dict) else None
        if launch is None:
            return None
        if (not isinstance(launch, list) or not launch
                or not all(isinstance(a, str) and a for a in launch)):
            from ateam import actions
            raise actions.OperatorError(
                'the roster\'s supervisor "launch" must be a list of strings, '
                'the command and its arguments')
        fill = {"{team_dir}": str(self.dir), "{team}": self.name,
                "{python}": supervisor_python()}
        out = []
        for a in launch:
            for k, v in fill.items():
                a = a.replace(k, v)
            out.append(os.path.expanduser(a) if a.startswith("~") else a)
        return out

    def stop_supervisor(self, reason: str = "stopped from a-team") -> dict:
        from ateam import actions
        actions.stop(self.dir, reason)
        return {"stopped": True, "note": "the supervisor stops at its next pass; "
                                         "turns in flight finish first"}


def supervisor_python() -> str:
    """The interpreter to run a supervisor with: ATEAM_PYTHON, else the
    virtualenv of the a-team checkout this app imports (it has the runner
    dependencies this app does not need), else this interpreter."""
    explicit = os.environ.get("ATEAM_PYTHON")
    if explicit:
        return explicit
    try:
        import ateam
        venv = Path(ateam.__file__).resolve().parent.parent / ".venv" / "bin" / "python"
        if venv.exists():
            return str(venv)
    except Exception:
        pass
    return sys.executable


def discover(teams_root: Path | None, extra: list[Path]) -> dict[str, Team]:
    """{name: Team} for every team under `teams_root` (one directory per
    team, holding team/roster.json) and every directory given explicitly."""
    found: dict[str, Team] = {}
    if teams_root and Path(teams_root).expanduser().is_dir():
        for d in sorted(Path(teams_root).expanduser().iterdir()):
            if is_team(d / "team"):
                found[d.name] = Team(d / "team", d.name)
    for p in extra:
        t = Team(p)
        if is_team(t.dir):
            found[t.name] = t
    return found
