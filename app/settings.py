"""Environment settings. Read at call time so tests can change them."""
import os

from dotenv import load_dotenv

load_dotenv()
DEV_SECRET = "dev-only-secret"


def env(name: str, default: str = "") -> str:
    return os.environ.get(name) or default


def flag(name: str) -> bool:
    return env(name) == "1"


def is_production() -> bool:
    return env("APP_ENV", "production") != "development"  # fail safe: unknown means production


def check_startup() -> None:
    if is_production() and env("SECRET_KEY", DEV_SECRET) == DEV_SECRET:
        raise RuntimeError("Set SECRET_KEY before running in production")


def channel_mode(channel: str) -> str:
    """live | simulated | off. Production never simulates."""
    needed = {
        "web": [],
        "whatsapp": ["WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID"],
        "sms": ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM"],
    }[channel]
    if all(env(k) for k in needed):
        return "live"
    return "off" if is_production() else "simulated"


def llm_mode() -> str:
    """ollama | gemini | simulated | off"""
    provider = env("LLM_PROVIDER", "ollama")
    if provider == "gemini" and not env("GEMINI_API_KEY"):
        provider = "simulated"
    return "off" if provider == "simulated" and is_production() else provider
