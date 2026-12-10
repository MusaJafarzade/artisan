"""Запуск: uvicorn demo_assistant.server:app --port 8001  (из папки agency). Без GEMINI_API_KEY отвечает передачей администратору."""
import os

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .assistant import Assistant, Business, HANDOFF, Store, make_llm


class Offline:
    def complete(self, system, history):
        return {"reply": HANDOFF, "action": None}


app = FastAPI(title="Demo assistant")
bot = Assistant(Business(), Store(os.getenv("ASSISTANT_DB", "assistant.db")), make_llm() or Offline())


class Msg(BaseModel):
    session: str
    text: str


@app.post("/chat")
def chat(m: Msg):
    return {"reply": bot.handle(m.session[:64], m.text)}


@app.get("/", response_class=HTMLResponse)
def page():
    return """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Demo Barbershop</title><body style="font:15px system-ui;max-width:480px;margin:20px auto">
<div id=log style="min-height:260px"></div><input id=t style="width:75%;padding:8px"><button onclick=go()>OK</button>
<script>const s=Math.random().toString(36).slice(2);
function add(w,x){const d=document.createElement('div');d.textContent=w+': '+x;log.append(d)}
async function go(){const x=t.value.trim();if(!x)return;t.value='';add('Вы',x);
const r=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session:s,text:x})});
add('Бот',(await r.json()).reply)}t.addEventListener('keydown',e=>{if(e.key==='Enter')go()})</script>"""
