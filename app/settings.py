"""Environment settings. Read at call time so tests can change them."""
import os

from dotenv import load_dotenv

load_dotenv()
DEV_SECRET = "dev-only-secret"
# Values printed in this repository, so everybody knows them. Production refuses to start with any of these.
PUBLISHED = {
    "SECRET_KEY": {DEV_SECRET, "compose-only-secret"},
    "STAFF_PASSWORD": {"demo"},
    "WHATSAPP_APP_SECRET": {"demo-whatsapp-secret"},
    "WHATSAPP_VERIFY_TOKEN": {"demo-verify-token"},
    "TWILIO_AUTH_TOKEN": {"demo-twilio-token"},
}


def env(name: str, default: str = "") -> str:
    return os.environ.get(name) or default


def flag(name: str) -> bool:
    return env(name) == "1"


def is_production() -> bool:
    return env("APP_ENV", "production") != "development"  # fail safe: unknown means production


def check_startup() -> None:
    if not is_production():
        return
    problems = [f"{name} still has the value published in this repository" for name, known in PUBLISHED.items()
                if env(name).strip() in known]
    if len(env("SECRET_KEY").strip()) < 16:
        problems.append("SECRET_KEY needs at least 16 characters")
    if not env("STAFF_PASSWORD").strip():
        problems.append("STAFF_PASSWORD is empty")
    if not flag("TRUST_PROXY"):
        # The web server passes requests on, so without this every visitor has the web server's address,
        # and one busy visitor would use up the daily limit of all others.
        problems.append("TRUST_PROXY must be 1, behind a host that sets X-Forwarded-For itself")
    if problems:
        raise RuntimeError("Not safe for production: " + "; ".join(problems))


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
