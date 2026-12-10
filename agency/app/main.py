import asyncio
import json
import os
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .db import DB
from .engine import Engine
from .llm import make_llm
from .checker import check_draft
from .facts import render_for_prompt as facts_prompt
from .services import SERVICES, render_for_prompt

llm, mode = make_llm()
db = DB(os.getenv("DB_PATH", "agency.db"))
engine = Engine(db, llm, mode)
TOKEN = os.getenv("DASHBOARD_TOKEN", "")
STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Agency")


def auth(authorization: str = Header(default="")):
    if TOKEN and authorization != f"Bearer {TOKEN}":
        raise HTTPException(401, "bad token")


class TaskIn(BaseModel):
    title: str
    brief: str = ""


@app.on_event("startup")
async def _start():
    if not TOKEN:
        print("WARNING: DASHBOARD_TOKEN не задан — API открыт всем!")

    async def loop():
        while True:
            try:
                await asyncio.to_thread(engine.step)
            except Exception as e:
                print("engine error:", e)
            await asyncio.sleep(float(os.getenv("TICK_SECONDS", "2")))

    asyncio.create_task(loop())


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/state", dependencies=[Depends(auth)])
def state():
    return {"mode": mode, "agents": engine.agents_state(), "feed": db.feed(), "tasks": db.tasks(),
            "reports": db.reports(), "approvals": db.approvals()}


@app.post("/api/tasks", dependencies=[Depends(auth)])
def create_task(t: TaskIn):
    if not t.title.strip():
        raise HTTPException(400, "title пуст")
    return {"id": engine.new_task(t.title.strip(), t.brief.strip())}


class JobIn(BaseModel):
    source: str
    ext_id: str
    title: str
    description: str = ""
    budget: str = ""


@app.get("/api/services", dependencies=[Depends(auth)])
def services(format: str = "json"):
    if format == "prompt":
        return {"prompt": render_for_prompt()}
    return [s.__dict__ for s in SERVICES]


class DraftIn(BaseModel):
    draft: str
    job_text: str = ""


@app.post("/api/check_draft", dependencies=[Depends(auth)])
def check(d: DraftIn):
    return check_draft(d.draft, d.job_text)


@app.get("/api/facts", dependencies=[Depends(auth)])
def facts():
    return {"prompt": facts_prompt()}


@app.post("/api/jobs", dependencies=[Depends(auth)])
def ingest(j: JobIn):
    if not j.source.strip() or not j.ext_id.strip() or not j.title.strip():
        raise HTTPException(400, "source, ext_id, title обязательны")
    return engine.ingest_job(j.source.strip(), j.ext_id.strip(), j.title.strip(), j.description, j.budget)


@app.get("/api/jobs", dependencies=[Depends(auth)])
def list_jobs():
    return db.jobs()


@app.post("/api/approvals/{aid}/{decision}", dependencies=[Depends(auth)])
def decide(aid: int, decision: str):
    if decision not in ("approve", "reject"):
        raise HTTPException(400, "approve|reject")
    try:
        engine.decide(aid, decision == "approve")
    except ValueError as e:
        raise HTTPException(404, str(e))
    return {"ok": True}
