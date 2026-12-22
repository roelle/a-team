"""Opening the app on a team with a long history. Downstream: "Chat is taking
about 1-5 minutes to load ... Tasks also take a very long time to load. It
actually stops me from using the other panels."

Every page waited for the whole state, and the state compared every turn with
every task its agent had ever had open, twice, again after each turn. At
25,000 turns and 3,000 tasks that was 4.6 seconds a time; on a team at work
the next turn came first. These pin the pieces: what each task cost is the
same as counted the long way, chat opens without it, two pages asking
together work it out once, and one log being read does not hold up another.
"""
import gzip
import http.client
import json
import random
import threading
import time

from ateam import logtail
from ateam.record import Record, instant
from test_app_api import call, server, team  # noqa: F401  (fixtures)

BASE = 1_790_000_000


def _utc(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _local(t):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def history(td, tasks=40, turns=400, seed=1):
    """Tasks changing hands and status, and turns, some at the same second."""
    rnd = random.Random(seed)
    agents, log = ["tpm", "coder", "qa"], []
    for i in range(tasks):
        at = BASE + rnd.randrange(2000)
        log.append((at, {"id": f"task_{i:08x}", "kind": "created", "title": f"t{i}",
                         "owner": rnd.choice(agents), "status": "queued"}))
        for _ in range(rnd.randrange(6)):
            at += rnd.randrange(300)
            log.append((at, {"id": f"task_{i:08x}", "kind": "updated", "owner": rnd.choice(agents),
                             "status": rnd.choice(["claimed", "running", "review", "blocked", "done"])}))
    log.sort(key=lambda x: x[0])
    (td / "tasks.jsonl").write_text("".join(json.dumps({**r, "ts": _utc(t)}) + "\n" for t, r in log))
    with (td / "events.jsonl").open("w") as f:
        for _ in range(turns):
            named = [f"task_{rnd.randrange(tasks):08x}" for _ in range(rnd.choice([0, 0, 0, 1, 2]))]
            f.write(json.dumps({"ts": _local(BASE + rnd.randrange(3500)), "event": "turn",
                                "agent": rnd.choice(agents + ["gone"]),
                                "input_tokens": rnd.randrange(99_999),
                                "output_tokens": rnd.choice([None, rnd.randrange(999)]),
                                "trigger": {"task_ids": named}}) + "\n")


def counted_the_long_way(td):
    """task_usage as its docstring defines it: each turn against each span."""
    spans, state, since, out = [], {}, {}, {}
    for r in map(json.loads, (td / "tasks.jsonl").read_text().splitlines()):
        at = instant(r["ts"])
        cur = state.setdefault(r["id"], {})
        cur.update({k: r[k] for k in ("owner", "status") if k in r})
        if r["id"] in since:
            agent, start = since.pop(r["id"])
            spans.append((agent, start, at, r["id"]))
        if cur["status"] in ("claimed", "running", "review"):
            since[r["id"]] = (cur["owner"], at)
    spans += [(a, s, float("inf"), t) for t, (a, s) in since.items()]
    for ev in map(json.loads, (td / "events.jsonl").read_text().splitlines()):
        at, how = instant(ev["ts"]), "direct"
        ids = ev["trigger"]["task_ids"]
        if not ids:
            how = "inferred"
            ids = [t for a, s, e, t in spans if a == ev["agent"] and s <= at <= e]
        for t in ids:
            u = out.setdefault(t, {"turns": 0, "input_tokens": 0, "output_tokens": 0,
                                   "tokens": 0, "direct": 0, "inferred": 0, "agents": {}})
            i, o = ev["input_tokens"] * (1 / len(ids)), (ev["output_tokens"] or 0) * (1 / len(ids))
            for k, n in (("turns", 1), (how, 1), ("input_tokens", round(i)),
                         ("output_tokens", round(o)), ("tokens", round(i + o))):
                u[k] += n
            u["agents"][ev["agent"]] = u["agents"].get(ev["agent"], 0) + round(i + o)
    return out


def test_what_a_task_cost_is_what_it_was_counted_the_long_way(tmp_path):
    for seed in range(8):
        td = tmp_path / str(seed)
        td.mkdir()
        history(td, seed=seed)
        want = counted_the_long_way(td)
        assert any(u["inferred"] for u in want.values()) and any(u["direct"] for u in want.values())
        assert Record(td).task_usage() == want, seed


def test_a_long_history_is_not_every_turn_times_every_task(tmp_path):
    history(tmp_path, tasks=3000, turns=20_000)
    rec = Record(tmp_path)
    rec._events(), rec.tasks()
    start = time.process_time()
    rec.task_usage()
    assert time.process_time() - start < 3, "0.3 s; every turn against every task is over 10"


def test_the_task_log_is_read_once_until_it_changes(tmp_path, monkeypatch):
    from ateam import tasks
    history(tmp_path)
    reads, read = [], tasks.read
    monkeypatch.setattr(tasks, "read", lambda td: reads.append(1) or read(td))
    rec = Record(tmp_path)
    rec.tasks()[0]["title"] = "changed by a caller"
    rec.task_usage(), rec.task_tree()
    assert len(reads) == 1
    assert "changed by a caller" not in [t["title"] for t in rec.tasks()], "a copy each"
    tid = rec.tasks()[0]["id"]
    with (tmp_path / "tasks.jsonl").open("a") as f:
        f.write(json.dumps({"id": tid, "kind": "updated", "ts": _utc(BASE), "title": "new"}) + "\n")
    assert next(t for t in rec.tasks() if t["id"] == tid)["title"] == "new"


def test_chat_opens_without_what_comes_from_the_tasks(server, monkeypatch):
    app, port, td, _ = server
    history(td)
    (td / "bus.jsonl").write_text(json.dumps({"id": "a" * 12, "ts": _local(BASE), "from": "coder",
                                              "to": "user", "content": "done?"}) + "\n")
    full = call(port, "GET", "/api/state?team=demo", token=app.token)[1]
    for name in ("task_usage", "task_tree", "tasks", "presence", "load", "needs_you"):
        monkeypatch.setattr(Record, name, lambda *a, **k: 1 / 0)
    status, quick = call(port, "GET", "/api/state?team=demo&quick=1", token=app.token)
    assert status == 200 and quick["partial"] is True and full["partial"] is False
    assert quick.keys() == full.keys()
    for k in ("channels", "latest", "mentions_of_user", "conversations", "reply_counts", "my_handles"):
        assert quick[k] == full[k], k
    assert [a["name"] for a in quick["agents"]] == [a["name"] for a in full["agents"]]


def test_two_pages_asking_together_count_the_tasks_once(server, monkeypatch):
    app, port, td, _ = server
    history(td)
    runs, usage = [], Record.task_usage

    def slow(self):
        runs.append(1)
        time.sleep(0.2)
        return usage(self)
    monkeypatch.setattr(Record, "task_usage", slow)
    asks = [threading.Thread(target=call, args=(port, "GET", f"/api/{p}?team=demo"),
                             kwargs={"token": app.token}) for p in ("state", "tasks", "tasks")]
    [t.start() for t in asks]
    [t.join() for t in asks]
    assert len(runs) == 1


def test_a_log_being_read_does_not_hold_up_another(tmp_path):
    (tmp_path / "bus.jsonl").write_text('{"id": "a"}\n')
    got = []
    with logtail._lock((str(tmp_path / "events.jsonl"), None)):
        t = threading.Thread(target=lambda: got.append(logtail.tail(tmp_path / "bus.jsonl")[0]),
                             daemon=True)
        t.start()
        t.join(5)
    assert got == [[{"id": "a"}]]


def test_a_large_answer_is_compressed_for_a_browser_that_takes_it(server):
    app, port, td, _ = server
    history(td, tasks=100)

    def get(**headers):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/api/tasks?team=demo", headers={"X-Token": app.token, **headers})
        r = c.getresponse()
        return r.getheader("Content-Encoding"), r.read()
    plain, packed = get(), get(**{"Accept-Encoding": "gzip, br"})
    assert plain[0] is None and packed[0] == "gzip"
    assert gzip.decompress(packed[1]) == plain[1] and len(packed[1]) < len(plain[1]) / 3


def test_the_logs_are_read_before_the_first_page_asks(server):
    app, _, td, _ = server
    history(td)
    logtail.forget()
    app.warm()
    assert any(str(td / "events.jsonl") == k[0] for k in logtail._TAILS)
