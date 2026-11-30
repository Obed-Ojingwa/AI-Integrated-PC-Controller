"""PC Controller server. Run from the project root:  python -m server.main"""
import utils.net
import utils.clients
import utils.http_session
import utils.transport
import utils.session
import asyncio
import hmac
import socket
import subprocess
import sys
from pathlib import Path
from typing import Literal, Optional

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from . import config, system_ops as ops
from .agent import Agent

app = FastAPI(title="PC Controller", docs_url=None, redoc_url=None)
INDEX = Path(__file__).parent / "static" / "index.html"


# ---------- auth ----------
def _valid(token: str) -> bool:
    return bool(token) and hmac.compare_digest(token, config.TOKEN)


async def auth(authorization: str = Header(default=""), token: str = Query(default="")):
    supplied = authorization.removeprefix("Bearer ").strip() or token
    if not _valid(supplied):
        await asyncio.sleep(1)  # slow down guessing
        raise HTTPException(401, "Unauthorized")


# ---------- websocket hub ----------
clients: set[WebSocket] = set()


async def emit(event: dict) -> None:
    for ws in list(clients):
        try:
            await ws.send_json(event)
        except Exception:
            clients.discard(ws)


agent = Agent(emit)


# ---------- models ----------
class PowerReq(BaseModel):
    action: Literal["shutdown", "restart", "sleep", "lock", "cancel"]
    delay: int = 10


class TitleReq(BaseModel):
    title: str


class NameReq(BaseModel):
    name: str


class InputReq(BaseModel):
    kind: Literal["click", "double_click", "right_click", "type", "key", "scroll"]
    x: Optional[float] = None
    y: Optional[float] = None
    text: Optional[str] = None
    keys: Optional[str] = None
    dy: Optional[int] = None


# ---------- routes ----------
@app.get("/")
def index():
    return FileResponse(INDEX)  # the page itself holds no secrets; every API call needs the token


@app.get("/api/status", dependencies=[Depends(auth)])
def status():
    return ops.stats()


@app.get("/api/windows", dependencies=[Depends(auth)])
def windows():
    return ops.windows()


@app.get("/api/processes", dependencies=[Depends(auth)])
def processes():
    return ops.processes()


@app.get("/api/screenshot.jpg", dependencies=[Depends(auth)])
def screenshot():
    return Response(ops.screenshot(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/power", dependencies=[Depends(auth)])
def power(req: PowerReq):
    return {"ok": True, "action": ops.power(req.action, req.delay)}


@app.post("/api/windows/focus", dependencies=[Depends(auth)])
def focus(req: TitleReq):
    return {"ok": ops.focus_window(req.title)}


@app.post("/api/windows/close", dependencies=[Depends(auth)])
def close(req: TitleReq):
    return {"ok": ops.close_window(req.title)}


@app.post("/api/processes/kill", dependencies=[Depends(auth)])
def kill(req: NameReq):
    try:
        return {"ok": True, "killed": ops.kill_process(req.name)}
    except PermissionError as e:
        raise HTTPException(403, str(e))


@app.post("/api/apps/open", dependencies=[Depends(auth)])
def open_app(req: NameReq):
    return {"ok": True, "how": ops.open_app(req.name)}


@app.post("/api/input", dependencies=[Depends(auth)])
def remote_input(req: InputReq):
    k = req.kind
    if k in ("click", "double_click", "right_click"):
        ops.click(req.x or 0, req.y or 0, "right" if k == "right_click" else "left", 2 if k == "double_click" else 1)
    elif k == "type":
        ops.type_text(req.text or "")
    elif k == "key":
        ops.press(req.keys or "")
    elif k == "scroll":
        ops.scroll(req.dy or 0)
    return {"ok": True}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket, token: str = Query(default="")):
    if not _valid(token):
        await ws.close(code=4401)
        return
    await ws.accept()
    clients.add(ws)
    try:
        p = config.provider()
        await ws.send_json({"type": "hello", "running": agent.running, "model": f"{config.PROVIDER}/{p['model']}"})
    except RuntimeError as e:  # e.g. missing API key: tell the phone how to fix it
        await ws.send_json({"type": "hello", "running": agent.running, "model": None, "setup_error": str(e)})
    try:
        while True:
            msg = await ws.receive_json()
            kind = msg.get("type")
            if kind == "task":
                try:
                    agent.start(str(msg["text"]), bool(msg.get("step_mode")))
                    await emit({"type": "started", "text": msg["text"]})
                except RuntimeError as e:
                    await ws.send_json({"type": "error", "message": "The agent is already running." if str(e) == "busy" else str(e)})
            elif kind == "stop":
                agent.stop()
            elif kind == "approve":
                agent.resolve(str(msg.get("id")), bool(msg.get("ok")))
    except WebSocketDisconnect:
        pass
    finally:
        clients.discard(ws)


# ---------- startup banner ----------
def _tailscale_ip() -> Optional[str]:
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=3)
        return out.stdout.strip().splitlines()[0] if out.returncode == 0 and out.stdout.strip() else None
    except Exception:
        return None


def _lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def banner() -> None:
    ts = _tailscale_ip()
    url = f"http://{ts or _lan_ip()}:{config.PORT}/#t={config.TOKEN}"
    print("\n  PC Controller is running.")
    print("  Route :", "Tailscale (works anywhere)" if ts else "local Wi-Fi only (install Tailscale for remote access)")
    print("  Open this on your phone (it contains your secret token):\n")
    print("  " + url + "\n")
    try:
        import qrcode
        sys.stdout.reconfigure(encoding="utf-8")
        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.print_ascii(invert=True)
    except Exception:
        pass


if __name__ == "__main__":
    banner()
    uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="warning")
