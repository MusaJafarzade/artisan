"""Демо AI-ассистент записи для малого бизнеса (барбершоп/салон).
Принципы: цены и часы — только из business.json; запись создаёт КОД, а не модель;
если модель называет цену, которой нет в конфиге, ответ заменяется на передачу администратору."""
import json
import os
import re
import sqlite3
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

HERE = Path(__file__).parent
HANDOFF = "Уточню этот вопрос у администратора и вернусь к вам."


class Business:
    def __init__(self, path=HERE / "business.json"):
        self.cfg = json.loads(Path(path).read_text(encoding="utf-8"))
        self.services = {s["id"]: s for s in self.cfg["services"]}

    def prices(self):
        return {s["price"] for s in self.cfg["services"]}


class Store:
    def __init__(self, path):
        self.c = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            self.c.execute("""CREATE TABLE IF NOT EXISTS bookings(
              id INTEGER PRIMARY KEY AUTOINCREMENT, service_id TEXT, day TEXT, start TEXT, minutes INTEGER,
              name TEXT, phone TEXT, created TEXT)""")
            self.c.commit()

    def day(self, day):
        with self.lock:
            return self.c.execute("SELECT start, minutes FROM bookings WHERE day=?", (day,)).fetchall()

    def add(self, service_id, day, start, minutes, name, phone):
        with self.lock:
            cur = self.c.execute("INSERT INTO bookings(service_id,day,start,minutes,name,phone,created) VALUES(?,?,?,?,?,?,?)",
                                 (service_id, day, start, minutes, name, phone, datetime.now().isoformat()))
            self.c.commit()
            return cur.lastrowid


def _t(s):  # "HH:MM" -> минуты
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def _s(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def free_starts(biz, store, day, minutes):
    cfg = biz.cfg
    taken = [(_t(s), _t(s) + mi) for s, mi in store.day(day)]
    out = []
    t = _t(cfg["open"])
    while t + minutes <= _t(cfg["close"]):
        if all(t + minutes <= a or t >= b for a, b in taken):
            out.append(_s(t))
        t += cfg["slot_minutes"]
    return out


def availability_text(biz, store, today=None):
    today = today or date.today()
    lines = []
    for i in range(3):
        d = (today + timedelta(days=i)).isoformat()
        lines.append(f"{d}: " + (", ".join(free_starts(biz, store, d, 30)[:20]) or "нет мест"))
    return "\n".join(lines)


def system_prompt(biz, store, today=None):
    c = biz.cfg
    svc = "\n".join(f"- {s['id']}: {s['name']}, {s['price']} {c['currency']}, {s['minutes']} мин" for s in c["services"])
    faq = "\n".join(f"- {f['q']}: {f['a']}" for f in c.get("faq", []))
    return (f"Ты ассистент записи «{c['name']}». Отвечай коротко, дружелюбно, на языке клиента.\n"
            f"Работаем {c['open']}–{c['close']}. Услуги:\n{svc}\nFAQ:\n{faq}\n"
            f"Свободные 30-минутные окна ближайших дней:\n{availability_text(biz, store, today)}\n"
            "Правила: называй ТОЛЬКО цены и услуги из списка. Если ответа нет в данных — скажи, что уточнишь у администратора. "
            "Для записи нужны услуга, дата, время, имя и телефон; спрашивай недостающее по одному. Запись создаёт система, не ты.\n"
            'Ответ строго JSON: {"reply":"текст клиенту","action":null} или '
            '{"reply":"...","action":{"type":"book","service_id":"...","date":"YYYY-MM-DD","time":"HH:MM","name":"...","phone":"..."}}.')


class Gemini:
    def __init__(self, key, model):
        self.key, self.model = key, model

    def complete(self, system, history):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        contents = [{"role": "user" if h["role"] == "user" else "model", "parts": [{"text": h["text"]}]} for h in history]
        r = httpx.post(url, headers={"x-goog-api-key": self.key}, timeout=60, json={
            "systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3}})
        r.raise_for_status()
        txt = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
        return json.loads(txt.strip().removeprefix("```json").removesuffix("```").strip())


class Assistant:
    def __init__(self, biz, store, llm, today=None):
        self.biz, self.store, self.llm, self.today = biz, store, llm, today
        self.sessions: dict[str, list] = {}

    def _safe(self, reply: str) -> str:
        cur = re.escape(self.biz.cfg["currency"])
        for m in re.finditer(rf"(\d+(?:[.,]\d+)?)\s*(?:{cur}|₼|манат)", reply, re.I):
            if float(m.group(1).replace(",", ".")) not in self.biz.prices():
                return HANDOFF
        return reply

    def _book(self, a):
        s = self.biz.services.get(a.get("service_id"))
        if not s:
            return "Не удалось записать: услуга не найдена."
        try:
            d = date.fromisoformat(a.get("date", ""))
            t = a.get("time", "")
            _t(t)
        except Exception:
            return "Не удалось записать: проверьте дату и время."
        today = self.today or date.today()
        if not (today <= d <= today + timedelta(days=self.biz.cfg["days_ahead"])):
            return "Не удалось записать: дата вне доступного периода."
        if t not in free_starts(self.biz, self.store, d.isoformat(), s["minutes"]):
            return "Это время уже занято или вне часов работы. Выберите другое."
        if not (a.get("name") or "").strip() or len(re.sub(r"\D", "", a.get("phone") or "")) < 7:
            return "Для записи нужны имя и корректный телефон."
        bid = self.store.add(s["id"], d.isoformat(), t, s["minutes"], a["name"].strip(), a["phone"].strip())
        return f"✅ Запись #{bid}: {s['name']}, {d.isoformat()} в {t}, {s['price']} {self.biz.cfg['currency']}."

    def handle(self, session: str, text: str) -> str:
        h = self.sessions.setdefault(session, [])
        h.append({"role": "user", "text": text[:1000]})
        try:
            out = self.llm.complete(system_prompt(self.biz, self.store, self.today), h[-20:])
            reply = self._safe(str(out.get("reply", "")).strip()) or HANDOFF
            act = out.get("action")
            if isinstance(act, dict) and act.get("type") == "book":
                reply = self._book(act)  # подтверждение формирует код
        except Exception:
            reply = HANDOFF
        h.append({"role": "model", "text": reply})
        return reply


def make_llm():
    key = os.getenv("GEMINI_API_KEY", "").strip()
    return Gemini(key, os.getenv("GEMINI_MODEL", "gemini-2.5-flash")) if key else None
