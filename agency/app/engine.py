"""Оркестратор: раздаёт непрочитанные сообщения агентам, валидирует и публикует их ответы."""
import json
import os
import threading

from .db import DB
from .roster import BY_ID, CHIEF, CONTROLLER, IDS, ROSTER

ALLOWED_ACTIONS = {"publish_instagram"}


class Engine:
    def __init__(self, db: DB, llm, mode: str):
        self.db, self.llm, self.mode = db, llm, mode
        self.max_msgs = int(os.getenv("MAX_MSGS_PER_TASK", "80"))
        self.busy: dict[str, bool] = {}
        self.step_lock = threading.Lock()

    # ---- ввод от владельца
    def new_task(self, title: str, brief: str) -> int:
        tid = self.db.add_task(title)
        self.db.post(tid, "user", CHIEF, "user", f"{title}\n\n{brief}".strip())
        return tid

    # ---- один проход по всем агентам
    def step(self) -> int:
        with self.step_lock:
            n = 0
            for a in ROSTER:
                rows = self.db.unread(a.id)
                by_task: dict[int, list] = {}
                for r in rows:
                    by_task.setdefault(r["task_id"], []).append(r)
                for tid, inbox in by_task.items():
                    self.db.mark_read([m["id"] for m in inbox])
                    n += self._run_agent(a, tid, inbox)
            return n

    def run_until_idle(self, max_steps=50) -> int:
        total = 0
        for _ in range(max_steps):
            k = self.step()
            total += k
            if k == 0:
                break
        return total

    def _run_agent(self, a, tid, inbox) -> int:
        if self.db.count(tid) >= self.max_msgs:
            self.db.set_task_status(tid, "stalled")
            self.db.post(tid, "system", "user", "error",
                         f"Задача #{tid} остановлена: превышен лимит {self.max_msgs} сообщений (защита от зацикливания).")
            return 0
        self.busy[a.id] = True
        try:
            out = self.llm.complete(a, self.db.thread(tid), inbox)
        except Exception as e:  # сеть/квота/битый JSON — не роняем остальных агентов
            self.db.post(tid, "system", "user", "error", f"{a.id}: ошибка LLM: {type(e).__name__}: {str(e)[:300]}")
            return 0
        finally:
            self.busy[a.id] = False
        return self._publish(a, tid, out)

    def _publish(self, a, tid, out) -> int:
        posted = 0
        for m in (out.get("messages") or [])[:10]:
            if not isinstance(m, dict):
                continue
            to = str(m.get("to", "")).strip()
            kind = str(m.get("kind", "note")).strip()
            content = str(m.get("content", "")).strip()[:4000]
            if not content or to == a.id or (to not in IDS and to != "user"):
                continue
            if to == "user" and a.id != CHIEF:  # правило: владельцу пишет только chief
                to = CHIEF
            if a.id != CONTROLLER and kind in ("approve", "reject"):
                kind = "note"
            if a.id == CHIEF and to == "user" and kind == "report":
                if self.db.last_verdict(tid) != "approve":  # гейт: отчёт без одобрения контролёра не уходит
                    to, kind = CONTROLLER, "task"
                    content = "Проверь перед отчётом владельцу:\n" + content
                else:
                    self.db.set_task_status(tid, "done")
            self.db.post(tid, a.id, to, kind, content)
            posted += 1
        ap = out.get("approval")
        if a.id == "publisher" and isinstance(ap, dict) and ap.get("action") in ALLOWED_ACTIONS:
            aid = self.db.add_approval(tid, a.id, ap["action"], ap.get("payload") or {})
            self.db.post(tid, "system", "user", "note", f"Публикатор запросил одобрение #{aid}: {ap['action']}")
            posted += 1
        return posted

    # ---- решение владельца по публикации
    def decide(self, aid: int, approve: bool):
        ap = self.db.get_approval(aid)
        if not ap or ap["status"] != "pending":
            raise ValueError("нет такого ожидающего одобрения")
        self.db.set_approval(aid, "approved" if approve else "rejected")
        if approve:
            txt = ("Владелец одобрил публикацию. Автопубликация в Metricool пока НЕ подключена "
                   "(нужен токен и интеграция) — опубликуйте вручную по плану.")
        else:
            txt = "Владелец отклонил публикацию. Доработайте или снимите с плана."
        self.db.post(ap["task_id"], "user", CHIEF, "user", txt)

    # ---- снимок для дашборда
    def agents_state(self):
        out = []
        for a in ROSTER:
            unread = len(self.db.unread(a.id))
            out.append({"id": a.id, "name": a.name, "role": a.role, "unread": unread,
                        "status": "работает" if self.busy.get(a.id) else ("есть входящие" if unread else "ждёт")})
        return out
