"""The AI agent: look at the screen, ask the model for ONE action, execute, repeat."""
import asyncio
import base64
import json
import re
import uuid

import httpx

from . import config, system_ops as ops

SYSTEM_PROMPT = """You operate a Windows PC to complete the user's task, one action at a time.
Each turn you get a screenshot, the list of open windows, and your previous actions.
Reply with ONE JSON object and nothing else:
{"thought": "<short reasoning>", "action": {"type": "...", ...}}

Actions:
- open_app   {"name": "chrome"}                  launch an application
- focus_window {"title": "part of window title"} bring a window to front
- click      {"x": 0-1000, "y": 0-1000}          also: double_click, right_click
- type       {"text": "hello"}                   types into the focused field
- key        {"keys": "ctrl+l"}                  also: "enter", "tab", "win+d"
- scroll     {"dy": -300}                        negative = down
- wait       {"seconds": 2}
- done       {"summary": "what you accomplished"}
- fail       {"reason": "why it cannot be done"}

Rules:
- x/y are on a 0-1000 grid over the screenshot (0,0 top-left, 1000,1000 bottom-right).
- Click a text field before typing into it. After launching or navigating, wait or re-check the screen.
- One action per turn. Verify the result on the next screenshot before declaring done.
- Never enter passwords or payment details; use fail and explain instead.
- If something looks risky or irreversible, prefer fail over guessing."""

RISKY_KEYS = {"alt+f4", "win+r", "delete", "shift+delete", "ctrl+shift+delete", "ctrl+shift+esc"}


def _parse(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError(f"Model did not return JSON: {text[:200]}")
    return json.loads(match.group(0))


class Agent:
    def __init__(self, emit):
        self.emit = emit
        self.task: asyncio.Task | None = None
        self.stop_flag = False
        self.pending: dict[str, asyncio.Future] = {}

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    def start(self, goal: str, step_mode: bool) -> None:
        if self.running:
            raise RuntimeError("busy")
        config.provider()  # fail fast if the key is missing
        self.stop_flag = False
        self.task = asyncio.create_task(self._run(goal, step_mode))

    def stop(self) -> None:
        self.stop_flag = True
        for fut in self.pending.values():
            if not fut.done():
                fut.set_result(False)

    def resolve(self, approval_id: str, ok: bool) -> None:
        fut = self.pending.get(approval_id)
        if fut and not fut.done():
            fut.set_result(ok)

    # ---------- main loop ----------
    async def _run(self, goal: str, step_mode: bool) -> None:
        history: list[str] = []
        try:
            for n in range(1, config.MAX_STEPS + 1):
                if self.stop_flag:
                    return await self.emit({"type": "stopped"})
                shot = await asyncio.to_thread(ops.screenshot, 1024, 55)
                wins = await asyncio.to_thread(ops.windows)
                decision = await self._ask(goal, history, shot, wins)
                action = decision.get("action") or {}
                kind = action.get("type")
                await self.emit({"type": "step", "n": n, "thought": decision.get("thought", ""), "action": action})

                if kind == "done":
                    return await self.emit({"type": "done", "summary": action.get("summary", "Done")})
                if kind == "fail":
                    return await self.emit({"type": "failed", "reason": action.get("reason", "Gave up")})

                if step_mode or self._risky(action):
                    if not await self._approve(action):
                        return await self.emit({"type": "stopped", "reason": "Action declined"})

                result = await asyncio.to_thread(self._execute, action)
                history.append(f"{n}. {json.dumps(action)} -> {result}")
                await asyncio.sleep(0.9)
            await self.emit({"type": "failed", "reason": f"Stopped after {config.MAX_STEPS} steps"})
        except Exception as e:  # includes pyautogui.FailSafeException
            await self.emit({"type": "error", "message": f"{type(e).__name__}: {e}"})

    # ---------- model call ----------
    async def _ask(self, goal, history, shot: bytes, wins) -> dict:
        p = config.provider()
        text = (
            f"TASK: {goal}\n\nOPEN WINDOWS: {json.dumps([w['title'] for w in wins][:25])}\n\n"
            f"PREVIOUS ACTIONS:\n{chr(10).join(history[-12:]) or 'none'}\n\nWhat is the next action?"
        )
        body = {
            "model": p["model"],
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": [
                    {"type": "text", "text": text},
                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(shot).decode()}},
                ]},
            ],
        }
        headers = {"Authorization": f"Bearer {p['key']}"} if p["key"] else {}
        async with httpx.AsyncClient(timeout=120) as client:
            for attempt in range(4):  # free tiers rate-limit: back off and retry
                r = await client.post(p["base"] + "/chat/completions", headers=headers, json=body)
                if r.status_code == 429 and attempt < 3:
                    await self.emit({"type": "info", "message": "Rate limited by the AI provider, retrying…"})
                    await asyncio.sleep(6 * (attempt + 1))
                    continue
                r.raise_for_status()
                return _parse(r.json()["choices"][0]["message"]["content"])
        raise RuntimeError("AI provider kept rate limiting")

    # ---------- safety ----------
    @staticmethod
    def _risky(action: dict) -> bool:
        return action.get("type") == "key" and action.get("keys", "").lower().replace(" ", "") in RISKY_KEYS

    async def _approve(self, action: dict) -> bool:
        approval_id = uuid.uuid4().hex[:8]
        fut = asyncio.get_running_loop().create_future()
        self.pending[approval_id] = fut
        await self.emit({"type": "approval", "id": approval_id, "action": action})
        try:
            return await asyncio.wait_for(fut, timeout=120)
        except asyncio.TimeoutError:
            return False
        finally:
            self.pending.pop(approval_id, None)

    # ---------- execution ----------
    @staticmethod
    def _execute(a: dict) -> str:
        t = a.get("type")
        if t == "open_app":
            return ops.open_app(a["name"])
        if t == "focus_window":
            return "focused" if ops.focus_window(a["title"]) else "window not found"
        if t in ("click", "double_click", "right_click"):
            ops.click(a["x"], a["y"], "right" if t == "right_click" else "left", 2 if t == "double_click" else 1)
            return "ok"
        if t == "type":
            ops.type_text(a["text"])
            return "ok"
        if t == "key":
            ops.press(a["keys"])
            return "ok"
        if t == "scroll":
            ops.scroll(a.get("dy", -300))
            return "ok"
        if t == "wait":
            import time
            time.sleep(min(float(a.get("seconds", 1)), 10))
            return "ok"
        return f"unknown action type: {t}"
