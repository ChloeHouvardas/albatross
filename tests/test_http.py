import httpx

import main
from sources import http


def test_pacer_slows_down_and_recovers(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(http.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(http.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    p = http.Pacer()
    p.wait("wd3")
    p.wait("wd3")
    assert clock[0] == 101.0  # one second between requests to the same server
    p.wait("wd1")
    assert clock[0] == 101.5  # half a second between servers
    p.throttled("wd3", 30)
    p.wait("wd3")
    assert clock[0] >= 131.5 and p.gap["wd3"] == 2.0
    for _ in range(20):
        p.ok("wd3")
    assert p.gap["wd3"] == 1.6


def test_workday_429_is_retried(monkeypatch):
    replies = iter([429, 429, 200])
    transport = httpx.MockTransport(lambda req: httpx.Response(next(replies), json={"ok": 1}))
    monkeypatch.setattr(http, "client", httpx.Client(transport=transport))
    monkeypatch.setattr(http, "pacer", http.Pacer())
    clock = [0.0]
    monkeypatch.setattr(http.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(http.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    assert http.get_json("https://a.wd3.myworkdayjobs.com/x") == {"ok": 1}
    assert http.pacer.stats["wd3"][:2] == [3, 2]


def test_failed_sources_are_retried_once():
    attempts = {"flaky": 0, "dead": 0}

    def source(name, fail_times):
        def fn():
            attempts[name] += 1
            if attempts[name] <= fail_times:
                raise RuntimeError("429")
            return []
        return fn

    results, errors = main.run_all([("workday:a|wd3|x", "A", source("flaky", 1)), ("lever:b", "B", source("dead", 9))])
    assert list(results) == ["workday:a|wd3|x"] and list(errors) == ["lever:b"]
    assert attempts == {"flaky": 2, "dead": 2}


def test_blocked_server_is_left_alone_and_lagging_boards_go_first(monkeypatch):
    monkeypatch.setattr(main, "GIVE_UP_AFTER", 2)
    calls = []

    def board(name):
        def fn():
            calls.append(name)
            raise RuntimeError("429 Too Many Requests")
        return fn

    tasks = [(f"workday:{n}|wd3|s", n, board(n)) for n in "abcd"]
    _, errors = main.run_all(tasks, retries=0, behind={"workday:c|wd3|s": 5, "workday:d|wd3|s": 2})
    assert calls == ["c", "d"]
    assert len(errors) == 4 and all(main.blocked(e) for e in errors.values())
