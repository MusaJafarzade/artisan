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


@app.post("/api/approvals/{aid}/{decision}", dependencies=[Depends(auth)])
def decide(aid: int, decision: str):
    if decision not in ("approve", "reject"):
        raise HTTPException(400, "approve|reject")
    try:
        engine.decide(aid, decision == "approve")
    except ValueError as e:
        raise HTTPException(404, str(e))
    return {"ok": True}
