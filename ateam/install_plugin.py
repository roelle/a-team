"""Install the agy plugin from a plain install, with no checkout.

    python -m ateam.install_plugin
    python -m ateam.install_plugin --hooks-out FILE --agent NAME   # a hooks file

Runs the installer that ships inside the package, plugin/install.sh. It copies
the plugin to ~/.gemini/antigravity-cli/plugins/a-team, or ATEAM_PLUGIN_DIR,
and checks the copy works. Only the agy CLI runtime needs this.
"""
from __future__ import annotations

import subprocess
import sys

from .starter import plugin_dir


def install() -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(plugin_dir() / "install.sh")],
                          capture_output=True, text=True, check=False)


def main(argv=None) -> int:
    """With --hooks-out FILE, write one agent's hooks file instead: the
    team's pre-tool, post-tool and pre-model hooks with that agent's
    identity in their env (ateam.bundle, "hooks"), for a host that reads a
    hooks file. Downstream ask #19."""
    import argparse
    import json
    from pathlib import Path
    ap = argparse.ArgumentParser(prog="ateam.install_plugin")
    ap.add_argument("--hooks-out", metavar="FILE")
    ap.add_argument("--agent")
    ap.add_argument("--team-dir")
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if a.hooks_out:
        if not a.agent:
            ap.error("--hooks-out needs --agent")
        from . import bundle, scope
        td = Path(a.team_dir) if a.team_dir else scope.team_dir(None)
        hooks = bundle.render(bundle.bundle(td, a.agent, resolve_env=False), "hooks")
        Path(a.hooks_out).write_text(json.dumps(hooks, indent=2) + "\n", encoding="utf-8")
        print(f"hooks for {a.agent}: {a.hooks_out}")
        return 0
    r = install()
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
