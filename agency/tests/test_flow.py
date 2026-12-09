import os
import tempfile

import pytest

os.environ.pop("GEMINI_API_KEY", None)

from app.db import DB
from app.engine import Engine
from app.llm import Mock
from app.roster import IDS


@pytest.fixture
def eng():
    d = tempfile.mkdtemp()
    return Engine(DB(os.path.join(d, "t.db")), Mock(), "mock")


def test_full_flow_reports_only_after_controller(eng):
    tid = eng.new_task("Рилс про кофе", "сделай рилс")
    eng.run_until_idle()
    th = eng.db.thread(tid, 500)
    senders = {m["sender"] for m in th}
    assert {"chief", "scout", "competitor", "copywriter", "seo", "editor", "designer", "publisher", "controller"} <= senders
    reports = [m for m in th if m["kind"] == "report"]
    assert len(reports) == 1 and reports[0]["recipient"] == "user"
    # отчёт строго после approve контролёра
    appr = next(m for m in th if m["kind"] == "approve")
    assert appr["id"] < reports[0]["id"]
    assert eng.db.tasks()[0]["status"] == "done"
    # никто, кроме chief, не писал владельцу отчёт
    assert all(m["sender"] in ("chief", "system") for m in th if m["recipient"] == "user" and m["kind"] != "user")


def test_worker_cannot_message_user_and_cannot_approve(eng):
    tid = eng.db.add_task("t")
    a = eng.db.thread(tid)
    from app.roster import BY_ID
    eng._publish(BY_ID["scout"], tid, {"messages": [
        {"to": "user", "kind": "report", "content": "привет"},
        {"to": "chief", "kind": "approve", "content": "сам себя одобрю"},
        {"to": "nobody", "kind": "task", "content": "x"}]})
    th = eng.db.thread(tid)
    assert [(m["recipient"], m["kind"]) for m in th] == [("chief", "report"), ("chief", "note")]


def test_chief_report_without_approval_is_redirected_to_controller(eng):
    from app.roster import BY_ID
    tid = eng.db.add_task("t")
    eng._publish(BY_ID["chief"], tid, {"messages": [{"to": "user", "kind": "report", "content": "готово"}]})
    m = eng.db.thread(tid)[0]
    assert (m["recipient"], m["kind"]) == ("controller", "task")
    assert eng.db.reports() == []


def test_publish_needs_human_approval(eng):
    tid = eng.new_task("x", "y")
    eng.run_until_idle()
    aps = eng.db.approvals()
    assert len(aps) == 1 and aps[0]["status"] == "pending"
    eng.decide(aps[0]["id"], True)
    assert eng.db.approvals()[0]["status"] == "approved"
    with pytest.raises(ValueError):
        eng.decide(aps[0]["id"], True)


def test_loop_guard(eng):
    eng.max_msgs = 5
    class Pingpong:
        def complete(self, agent, thread, inbox):
            return {"messages": [{"to": "scout" if agent.id == "chief" else "chief", "kind": "task", "content": "ping"}]}
    eng.llm = Pingpong()
    tid = eng.new_task("loop", "")
    eng.run_until_idle(200)
    assert eng.db.tasks()[0]["status"] == "stalled"


def test_llm_error_isolated(eng):
    class Boom:
        def complete(self, *a):
            raise RuntimeError("quota")
    eng.llm = Boom()
    eng.new_task("x", "")
    eng.run_until_idle()
    assert any(m["kind"] == "error" for m in eng.db.feed())


def test_gemini_request_and_parse(monkeypatch):
    import httpx
    from app import llm
    from app.roster import BY_ID
    seen = {}

    class R:
        def raise_for_status(self): pass
        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": '```json\n{"messages":[{"to":"chief","kind":"result","content":"ok"}]}\n```'}]}}]}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, body=json, headers=headers)
        return R()

    monkeypatch.setattr(httpx, "post", fake_post)
    out = llm.Gemini("KEY", "m1").complete(BY_ID["scout"], [], [{"id": 1, "sender": "chief", "kind": "task", "content": "x"}])
    assert out["messages"][0]["content"] == "ok"
    assert seen["url"].endswith("/models/m1:generateContent") and seen["headers"]["x-goog-api-key"] == "KEY"
    assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"
