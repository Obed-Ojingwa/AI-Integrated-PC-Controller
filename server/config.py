"""Central configuration. Values come from .env (created on first run)."""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
load_dotenv(ENV_FILE)


def _ensure_token() -> str:
    token = os.getenv("CONTROLLER_TOKEN")
    if not token:
        token = secrets.token_urlsafe(24)
        with open(ENV_FILE, "a", encoding="utf-8") as f:
            f.write(f"\nCONTROLLER_TOKEN={token}\n")
        os.environ["CONTROLLER_TOKEN"] = token
    return token


TOKEN = _ensure_token()
HOST = os.getenv("HOST", "0.0.0.0")  # set to your Tailscale IP to bind only there
PORT = int(os.getenv("PORT", "8765"))
MAX_STEPS = int(os.getenv("MAX_STEPS", "20"))

PROVIDER = os.getenv("AI_PROVIDER", "gemini").lower()

# All three expose an OpenAI-compatible /chat/completions endpoint, so one
# client handles every provider. Model names change often: override with AI_MODEL.
PROVIDERS = {
    "gemini": {
        "base": "https://generativelanguage.googleapis.com/v1beta/openai",
        "key_env": "GEMINI_API_KEY",
        "model": "gemini-3.8-flash",
    },
    "groq": {
        "base": "https://api.groq.com/openai/v1",
        "key_env": "GROQ_API_KEY",
        "model": "meta-llama/llama-4-scout-17b-16e-instruct",
    },
    "ollama": {
        "base": "http://localhost:11434/v1",
        "key_env": None,
        "model": "qwen2.5vl:7b",
    },
}


def provider() -> dict:
    if PROVIDER not in PROVIDERS:
        raise RuntimeError(f"Unknown AI_PROVIDER '{PROVIDER}'. Use: {', '.join(PROVIDERS)}")
    p = dict(PROVIDERS[PROVIDER])
    p["model"] = os.getenv("AI_MODEL", p["model"])
    p["key"] = os.getenv(p["key_env"], "") if p["key_env"] else ""
    if p["key_env"] and not p["key"]:
        raise RuntimeError(f"Set {p['key_env']} in .env to use the '{PROVIDER}' provider.")
    return p
