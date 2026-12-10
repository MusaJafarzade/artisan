import os
import tempfile
from datetime import date

from demo_assistant.assistant import Assistant, Business, HANDOFF, Store

TODAY = date(2026, 12, 10)


class Fake:
    def __init__(self, out): self.out = out
    def complete(self, system, history): return self.out


def bot(out):
    return Assistant(Business(), Store(os.path.join(tempfile.mkdtemp(), "a.db")), Fake(out), today=TODAY)


BOOK = {"reply": "ok", "action": {"type": "book", "service_id": "haircut", "date": "2026-12-11", "time": "12:00", "name": "Али", "phone": "+994501234567"}}


def test_booking_created_by_code_and_no_double_booking():
    a = bot(BOOK)
    assert a.handle("s", "запиши").startswith("✅ Запись #1")
    assert "занято" in a.handle("s2", "запиши")


def test_invalid_inputs_rejected():
    for patch in ({"time": "23:00"}, {"date": "2026-12-01"}, {"date": "2027-03-01"}, {"service_id": "nope"}, {"phone": "12"}, {"name": ""}):
        out = {"reply": "ok", "action": {**BOOK["action"], **patch}}
        assert not bot(out).handle("s", "x").startswith("✅"), patch


def test_invented_price_replaced_with_handoff():
    assert bot({"reply": "Стрижка стоит 99 AZN", "action": None}).handle("s", "цена?") == HANDOFF
    assert "25 AZN" in bot({"reply": "Стрижка 25 AZN", "action": None}).handle("s", "цена?")


def test_llm_failure_goes_to_handoff():
    class Boom:
        def complete(self, *a): raise RuntimeError("x")
    a = Assistant(Business(), Store(os.path.join(tempfile.mkdtemp(), "b.db")), Boom(), today=TODAY)
    assert a.handle("s", "привет") == HANDOFF
