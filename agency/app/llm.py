"""LLM-слой. Gemini через REST. Без GEMINI_API_KEY — MOCK-режим (детерминированный, только для проверки механики)."""
import json
import os

import httpx

from .roster import CHIEF, CONTROLLER, IDS, system_prompt


def _render(thread, inbox):
    lines = ["ИСТОРИЯ ЗАДАЧИ (старые → новые):"]
    for m in thread:
        lines.append(f"[{m['id']}] {m['sender']} → {m['recipient']} ({m['kind']}): {m['content']}")
    lines.append("\nНОВЫЕ СООБЩЕНИЯ ДЛЯ ТЕБЯ (ответь на них):")
    for m in inbox:
        lines.append(f"[{m['id']}] от {m['sender']} ({m['kind']}): {m['content']}")
    return "\n".join(lines)


def _parse(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("ответ не объект")
    return data


class Gemini:
    def __init__(self, key: str, model: str):
        self.key, self.model = key, model

    def complete(self, agent, thread, inbox) -> dict:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt(agent)}]},
            "contents": [{"role": "user", "parts": [{"text": _render(thread, inbox)}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.7},
        }
        r = httpx.post(url, json=body, headers={"x-goog-api-key": self.key}, timeout=90)
        r.raise_for_status()
        parts = r.json()["candidates"][0]["content"]["parts"]
        return _parse("".join(p.get("text", "") for p in parts))


class Mock:
    """Скриптованные агенты: проверяют шину/маршрутизацию/гейты, НЕ качество контента."""

    STAGES = [["scout", "competitor"], ["copywriter", "seo"], ["editor", "designer"], ["publisher"]]

    def complete(self, agent, thread, inbox) -> dict:
        if agent.id == CHIEF:
            return self._chief(thread, inbox)
        if agent.id == CONTROLLER:
            return {"messages": [{"to": CHIEF, "kind": "approve", "content": "[mock] Пакет проверен, замечаний нет."}]}
        sender = inbox[-1]["sender"]
        out = {"messages": [{"to": sender, "kind": "result",
                             "content": f"[mock:{agent.id}] выполнено: {inbox[-1]['content'][:80]}"}]}
        if agent.id == "publisher":
            out["approval"] = {"action": "publish_instagram", "payload": {"caption": "[mock] подпись", "when": "завтра 19:00"}}
        return out

    def _chief(self, thread, inbox):
        tasked = {m["recipient"] for m in thread if m["sender"] == CHIEF and m["kind"] == "task"}
        resulted = {m["sender"] for m in thread if m["kind"] == "result"}
        kinds = {m["kind"] for m in inbox}
        msgs = []
        if "approve" in kinds:
            pkg = "; ".join(f"{m['sender']}: {m['content'][:40]}" for m in thread if m["kind"] == "result")
            return {"messages": [{"to": "user", "kind": "report", "content": f"[mock] Готово. Пакет: {pkg}"}]}
        for stage in self.STAGES:
            todo = [a for a in stage if a not in tasked]
            if todo:
                if all(a in resulted for s in self.STAGES[: self.STAGES.index(stage)] for a in s):
                    msgs += [{"to": a, "kind": "task", "content": f"Подзадача по брифу: {thread[0]['content'][:60]}"} for a in todo]
                break
        else:
            if tasked and tasked <= resulted and "result" in kinds:
                msgs.append({"to": CONTROLLER, "kind": "task", "content": "Проверь итоговый пакет."})
        return {"messages": msgs}


def make_llm():
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if key:
        return Gemini(key, os.getenv("GEMINI_MODEL", "gemini-2.5-flash")), "gemini"
    return Mock(), "mock"
