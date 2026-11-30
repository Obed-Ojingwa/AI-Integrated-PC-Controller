"""Everything that touches the Windows desktop. Synchronous; callers run it in a thread."""
import ctypes
import io
import json
import os
import platform
import subprocess
import time

import mss
import psutil
import pyautogui
import pyperclip
from PIL import Image

from .config import ROOT

try:  # make pixel coordinates match the real screen on scaled (125%/150%) displays
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

try:
    import pygetwindow as gw
except Exception:  # not on Windows (dev machine)
    gw = None

pyautogui.FAILSAFE = True  # slam the mouse into a screen corner = hard abort
pyautogui.PAUSE = 0.12

# Processes the phone may never kill.
PROTECTED = {
    "system", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe",
    "services.exe", "lsass.exe", "svchost.exe", "dwm.exe", "explorer.exe", "python.exe", "pythonw.exe",
}


def _aliases() -> dict:
    """Optional apps.json: {"chrome": "start chrome", "notepad": "notepad.exe"}"""
    path = ROOT / "apps.json"
    if path.exists():
        try:
            return {k.lower(): v for k, v in json.loads(path.read_text("utf-8")).items()}
        except Exception:
            return {}
    return {}


# ---------- read-only info ----------
def stats() -> dict:
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
    bat = psutil.sensors_battery()
    return {
        "host": platform.node(),
        "cpu": round(psutil.cpu_percent(interval=0.3)),
        "ram": round(vm.percent),
        "ram_used_gb": round(vm.used / 1e9, 1),
        "ram_total_gb": round(vm.total / 1e9, 1),
        "disk": round(disk.percent),
        "battery": {"percent": round(bat.percent), "plugged": bat.power_plugged} if bat else None,
        "uptime_min": int((time.time() - psutil.boot_time()) / 60),
    }


def windows() -> list[dict]:
    if not gw:
        return []
    out, seen = [], set()
    for w in gw.getAllWindows():
        title = (w.title or "").strip()
        if not title or title in seen or title == "Program Manager" or not w.visible:
            continue
        seen.add(title)
        out.append({"title": title, "minimized": bool(w.isMinimized), "active": bool(w.isActive)})
    return out


def processes() -> list[dict]:
    agg: dict[str, dict] = {}
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            name, mem = p.info["name"], p.info["memory_info"]
            if not name or not mem:
                continue
        except Exception:
            continue
        a = agg.setdefault(name, {"name": name, "count": 0, "mb": 0.0, "protected": name.lower() in PROTECTED})
        a["count"] += 1
        a["mb"] += mem.rss / 1e6
    rows = [{**v, "mb": round(v["mb"])} for v in agg.values()]
    return sorted(rows, key=lambda r: -r["mb"])[:40]


def screenshot(max_w: int = 1280, quality: int = 60) -> bytes:
    with mss.mss() as sct:
        raw = sct.grab(sct.monitors[1])  # primary monitor
    img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    if img.width > max_w:
        img = img.resize((max_w, round(img.height * max_w / img.width)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


# ---------- actions ----------
def power(action: str, delay: int = 10) -> str:
    cmds = {
        "shutdown": ["shutdown", "/s", "/t", str(delay)],
        "restart": ["shutdown", "/r", "/t", str(delay)],
        "cancel": ["shutdown", "/a"],
        "lock": ["rundll32.exe", "user32.dll,LockWorkStation"],
        "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
    }
    if action not in cmds:
        raise ValueError(f"Unknown power action: {action}")
    subprocess.run(cmds[action], check=False)
    return action


def _find(title: str):
    t = title.lower()
    for w in (gw.getAllWindows() if gw else []):
        if w.title and t in w.title.lower():
            return w
    return None


def focus_window(title: str) -> bool:
    w = _find(title)
    if not w:
        return False
    try:
        if w.isMinimized:
            w.restore()
        w.activate()
    except Exception:  # Windows sometimes refuses focus-steal; minimize/restore nudges it
        try:
            w.minimize()
            w.restore()
        except Exception:
            return False
    return True


def close_window(title: str) -> bool:
    w = _find(title)
    if not w:
        return False
    w.close()
    return True


def kill_process(name: str) -> int:
    if name.lower() in PROTECTED:
        raise PermissionError(f"{name} is protected")
    killed = 0
    for p in psutil.process_iter(["name"]):
        if (p.info["name"] or "").lower() == name.lower():
            try:
                p.terminate()
                killed += 1
            except Exception:
                pass
    return killed


def open_app(name: str) -> str:
    alias = _aliases().get(name.lower())
    if alias:
        subprocess.Popen(alias, shell=True)
        return f"launched via alias: {alias}"
    pyautogui.press("win")  # fall back to Start-menu search: works for anything installed
    time.sleep(0.7)
    type_text(name)
    time.sleep(0.9)
    pyautogui.press("enter")
    return "launched via Start search"


# ---------- input ----------
def _abs(nx: float, ny: float) -> tuple[int, int]:
    w, h = pyautogui.size()
    return int(nx / 1000 * w), int(ny / 1000 * h)  # phone and agent use a 0-1000 grid


def click(nx: float, ny: float, button: str = "left", clicks: int = 1) -> None:
    x, y = _abs(nx, ny)
    pyautogui.click(x, y, clicks=clicks, button=button)


def type_text(text: str) -> None:
    if text.isascii():
        pyautogui.write(text, interval=0.02)
    else:  # pyautogui can't type unicode; paste it instead
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")


def press(keys: str) -> None:
    pyautogui.hotkey(*[k.strip().lower() for k in keys.split("+")])


def scroll(dy: int) -> None:
    pyautogui.scroll(int(dy))
