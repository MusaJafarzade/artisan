"""SQLite-шина сообщений. Все взаимодействия агентов — строки в таблице messages."""
import json
import sqlite3
import threading
import time

KINDS = {"task", "result", "question", "approve", "reject", "report", "note", "user", "error"}


class DB:
    def __init__(self, path: str):
        self.c = sqlite3.connect(path, check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.c.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks(
                  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, title TEXT,
                  status TEXT DEFAULT 'open');
                CREATE TABLE IF NOT EXISTS messages(
                  id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER, ts REAL,
                  sender TEXT, recipient TEXT, kind TEXT, content TEXT, read INTEGER DEFAULT 0);
                CREATE INDEX IF NOT EXISTS ix_unread ON messages(recipient, read);
                CREATE TABLE IF NOT EXISTS jobs(
                  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, source TEXT, ext_id TEXT,
                  title TEXT, description TEXT, budget TEXT, services TEXT, task_id INTEGER,
                  status TEXT DEFAULT 'new', UNIQUE(source, ext_id));
                CREATE TABLE IF NOT EXISTS approvals(
                  id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER, ts REAL,
                  agent TEXT, action TEXT, payload TEXT, status TEXT DEFAULT 'pending');
                """
            )

    def _all(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.c.execute(sql, args).fetchall()]

    def _run(self, sql, args=()):
        with self.lock:
            cur = self.c.execute(sql, args)
            self.c.commit()
            return cur.lastrowid

    # tasks
    def add_task(self, title):
        return self._run("INSERT INTO tasks(ts,title) VALUES(?,?)", (time.time(), title))

    def set_task_status(self, task_id, status):
        self._run("UPDATE tasks SET status=? WHERE id=?", (status, task_id))

    def tasks(self):
        return self._all("SELECT * FROM tasks ORDER BY id DESC LIMIT 50")

    # messages
    def post(self, task_id, sender, recipient, kind, content):
        if kind not in KINDS:
            kind = "note"
        return self._run(
            "INSERT INTO messages(task_id,ts,sender,recipient,kind,content) VALUES(?,?,?,?,?,?)",
            (task_id, time.time(), sender, recipient, kind, content),
        )

    def unread(self, recipient):
        return self._all(
            "SELECT * FROM messages WHERE recipient=? AND read=0 ORDER BY id", (recipient,)
        )

    def mark_read(self, ids):
        for i in ids:
            self._run("UPDATE messages SET read=1 WHERE id=?", (i,))

    def mark_unread(self, ids):
        for i in ids:
            self._run("UPDATE messages SET read=0 WHERE id=?", (i,))

    def thread(self, task_id, limit=40):
        rows = self._all(
            "SELECT * FROM messages WHERE task_id=? ORDER BY id DESC LIMIT ?", (task_id, limit)
        )
        return rows[::-1]

    def count(self, task_id):
        return self._all("SELECT COUNT(*) n FROM messages WHERE task_id=?", (task_id,))[0]["n"]

    def last_verdict(self, task_id):
        r = self._all(
            "SELECT kind FROM messages WHERE task_id=? AND kind IN('approve','reject') "
            "ORDER BY id DESC LIMIT 1",
            (task_id,),
        )
        return r[0]["kind"] if r else None

    def feed(self, after_id=0, limit=300):
        return self._all(
            "SELECT * FROM messages WHERE id>? ORDER BY id DESC LIMIT ?", (after_id, limit)
        )[::-1]

    def reports(self):
        return self._all(
            "SELECT * FROM messages WHERE recipient='user' AND kind='report' ORDER BY id DESC LIMIT 30"
        )

    # jobs (проекты из Радара)
    def find_job(self, source, ext_id):
        r = self._all("SELECT * FROM jobs WHERE source=? AND ext_id=?", (source, ext_id))
        return r[0] if r else None

    def add_job(self, source, ext_id, title, description, budget, services):
        return self._run(
            "INSERT INTO jobs(ts,source,ext_id,title,description,budget,services) VALUES(?,?,?,?,?,?,?)",
            (time.time(), source, ext_id, title, description, budget, ",".join(services)))

    def set_job(self, jid, **kw):
        for k, v in kw.items():
            if k in ("status", "task_id"):
                self._run(f"UPDATE jobs SET {k}=? WHERE id=?", (v, jid))

    def jobs(self):
        return self._all("SELECT * FROM jobs ORDER BY id DESC LIMIT 100")

    # approvals
    def add_approval(self, task_id, agent, action, payload):
        return self._run(
            "INSERT INTO approvals(task_id,ts,agent,action,payload) VALUES(?,?,?,?,?)",
            (task_id, time.time(), agent, action, json.dumps(payload, ensure_ascii=False)),
        )

    def approvals(self):
        return self._all("SELECT * FROM approvals ORDER BY id DESC LIMIT 50")

    def get_approval(self, aid):
        r = self._all("SELECT * FROM approvals WHERE id=?", (aid,))
        return r[0] if r else None

    def set_approval(self, aid, status):
        self._run("UPDATE approvals SET status=? WHERE id=?", (status, aid))
