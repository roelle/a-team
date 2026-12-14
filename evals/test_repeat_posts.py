"""A post about a task lands in the task's thread, and an agent does not
post the same thing twice.

Seen live on the maintainers' own team: tpm posted a reply to the top of
#platform-updates without a thread, took it for lost, and posted it four
more times there (each waking coder) before passing the thread.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import channels, mcp_bus, tasks  # noqa: E402
from ateam.record import Record  # noqa: E402
from ateam.transport_file import FileTransport  # noqa: E402


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({"agents": [
        {"name": "tpm"}, {"name": "coder"}, {"name": "qa"}]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.delenv("ATEAM_BUS_TRANSPORT", raising=False)
    channels.create(td, "platform", ["tpm", "coder", "qa"])
    return td


def post(who, **a):
    return mcp_bus._post_to_channel(FileTransport(who), {"channel": "platform", **a})


def last(team):
    return Record(team).bus()[-1]


def test_the_same_post_again_is_refused_and_says_where_the_first_is(team):
    first = post("tpm", content="@coder interface confirmed:\n1. key_env is required.")
    assert first.startswith("[posted")
    pid = last(team)["id"]
    again = post("tpm", content="@coder interface confirmed:  1. key_env is required.")
    assert again.startswith("[refused") and pid in again and "at the top of the channel" in again
    assert sum(1 for r in Record(team).bus() if r.get("from") == "tpm") == 1


def test_moving_it_into_a_thread_and_other_agents_saying_the_same_are_not_repeats(team):
    root = channels.post(FileTransport("coder"), team, "platform", "Proposed interface: ...")["id"]
    post("tpm", content="@coder interface confirmed.")
    assert post("tpm", content="@coder interface confirmed.", thread=root).startswith("[posted")
    assert post("qa", content="@coder interface confirmed.").startswith("[posted")


def test_a_post_about_a_task_goes_to_the_tasks_thread(team):
    root = channels.post(FileTransport("coder"), team, "platform", "Task 4: the judge")["id"]
    t = tasks.create(team, "platform", "Task 4", owner="coder", created_by="tpm",
                     channel="platform", thread=root)
    assert post("tpm", content="@coder go ahead.", task_id=t["id"]).startswith("[posted")
    assert last(team).get("thread") == root


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
