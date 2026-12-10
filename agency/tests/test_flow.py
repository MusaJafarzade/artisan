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


def test_ingest_job_dedupe_and_triage(eng):
    r = eng.ingest_job("freelancehunt", "123", "Нужен Telegram бот с Google Sheets", "бот + таблица", "100 USD")
    assert r["status"] == "triage" and "bots" in r["services"] and r["task_id"]
    assert eng.ingest_job("freelancehunt", "123", "x", "y")["duplicate"] is True
    assert len(eng.db.jobs()) == 1
    # реестр и красные линии попали в бриф главного
    brief = eng.db.thread(r["task_id"])[0]["content"]
    assert "РЕЕСТР УСЛУГ" in brief and "НЕ БЕРЁМ" in brief


def test_job_outside_profile_costs_no_llm(eng):
    r = eng.ingest_job("freelancehunt", "9", "Грузчик на склад", "переносить коробки")
    assert r["status"] == "not_our_profile" and r["task_id"] is None


def test_services_markdown_in_sync():
    from app.services import render_markdown
    assert open("SERVICES.md", encoding="utf-8").read() == render_markdown()


def test_in_development_not_sold():
    from app.services import match, render_for_prompt
    assert "jarvis" not in render_for_prompt()
    assert "jarvis" not in match("jarvis голосовой ассистент")


def test_job_brief_contains_facts_and_forbids_team_claims(eng):
    r = eng.ingest_job("freelancehunt", "7", "Нужна автоматизация n8n", "интеграция webhook")
    brief = eng.db.thread(r["task_id"])[0]["content"]
    assert "ПРОВЕРЕННЫЕ ФАКТЫ" in brief and "команда специалистов" in brief


RADAR_DRAFT = ("Hello. We specialize in designing robust web portal architectures and implementing advanced data scraping solutions. "
               "Our team has extensive experience in building scalable web platforms and automating data extraction processes.")


def test_checker_blocks_real_radar_draft():
    from app.checker import check_draft
    r = check_draft(RADAR_DRAFT, "Старший Проектировщик-Разработчик интернет порталов")
    codes = {i["code"] for i in r["issues"]}
    assert not r["ok"]
    assert {"team_claim", "experience_claim", "we_voice", "scalable_claims", "no_service_match"} <= codes


def test_checker_passes_honest_draft():
    from app.checker import check_draft
    ok = ("Hi. I build Make and n8n automations. I recently delivered a Tally to Make to Klaviyo pipeline with consent routing "
          "for a UK brand (5.0 review on Upwork). Which source system do you use?")
    assert check_draft(ok, "Make n8n automation Klaviyo")["ok"]


def test_match_no_substring_false_positives():
    from app.services import match
    assert match("Старший Проектировщик-Разработчик интернет порталов") == []
    assert "bots" in match("нужен Telegram бот для заказов")
    assert "bots" in match("сделать ботов")
    assert "llm_assistants" in match("интеграция AI в CRM") and "llm_assistants" not in match("main chair")


def test_tandem_services_offered_with_no_experience_claim():
    from app.services import SERVICES, render_for_prompt, match
    t = {s.id for s in SERVICES if s.case == "tandem"}
    assert {"llm_assistants", "ai_agents", "backend_api", "dashboards", "ecom_sync"} <= t
    p = render_for_prompt()
    assert "llm_assistants" in p and "НЕ утверждай прошлый опыт" in p
    assert "llm_assistants" in match("Нужен AI ассистент на GPT")


def test_gemini_retries_transient_and_shows_body(monkeypatch):
    import httpx
    from app import llm
    from app.roster import BY_ID
    codes = iter([503, 429, 200])
    sleeps = []

    class R:
        def __init__(self, c): self.status_code = c; self.text = ""
        def raise_for_status(self): pass
        def json(self):
            if self.status_code != 200:
                return {"error": {"message": "high demand"}}
            return {"candidates": [{"content": {"parts": [{"text": '{"messages":[]}'}]}}]}

    monkeypatch.setattr(httpx, "post", lambda *a, **k: R(next(codes)))
    monkeypatch.setattr(llm.time, "sleep", sleeps.append)
    assert llm.Gemini("K", "m", retries=3, backoff=1).complete(BY_ID["scout"], [], [{"id": 1, "sender": "c", "kind": "task", "content": "x"}]) == {"messages": []}
    assert sleeps == [1, 2]

    monkeypatch.setattr(httpx, "post", lambda *a, **k: R(404))
    with pytest.raises(RuntimeError, match="HTTP 404: high demand"):
        llm.Gemini("K", "m", retries=3, backoff=0).complete(BY_ID["scout"], [], [])


def test_engine_requeues_then_succeeds(eng):
    calls = {"n": 0}

    class Flaky:
        def complete(self, agent, thread, inbox):
            calls["n"] += 1
            if calls["n"] < 3:
                raise RuntimeError("HTTP 503")
            return {"messages": []}
    eng.llm = Flaky()
    eng.new_task("x", "")
    eng.run_until_idle()
    assert calls["n"] == 3 and not any(m["kind"] == "error" for m in eng.db.feed())


def test_check_draft_negation_and_plural():
    from app.checker import check_draft
    ok = check_draft("I can't claim 10 years of experience or 20 projects, and I don't guarantee sales.")
    assert ok["ok"], ok
    bad = check_draft("Наш подход и опыт: специализируемся на ботах.")
    assert {i["code"] for i in bad["issues"]} >= {"we_plural", "we_voice"}
    assert not check_draft("We have 10+ years of experience.")["ok"]
