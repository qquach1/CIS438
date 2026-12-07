"""Settings for Simon Career Hub: API keys, model names and where the data lives.

The OpenAI key is read from the first .env file found walking up from this folder (so the
repository's .env works), or from Streamlit secrets when the app runs on Streamlit Community Cloud.
"""
import os
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
H1B_FILE = DATA_DIR / "h1b_employers.csv.gz"
DEMO_INBOX_FILE = DATA_DIR / "demo_inbox.json"
DEMO_NETWORK_FILE = DATA_DIR / "demo_network.json"
RUNTIME_DIR = APP_DIR / ".data"  # the tracker database; rebuilt from the inbox if it's lost
TRACKER_DB = RUNTIME_DIR / "tracker.db"

DEFAULT_CHAT_MODEL = "gpt-4.1"        # the Career Copilot's supervisor and agents
DEFAULT_FAST_MODEL = "gpt-4.1-mini"   # email triage and the short AI summaries
OPENAI_URL = "https://api.openai.com/v1"
USER_AGENT = "Mozilla/5.0 (compatible; SimonCareerHub/1.0; CIS438 class project)"

SETTING_KEYS = ("OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL", "OPENAI_FAST_MODEL", "JSEARCH_API_KEY")

ROCHESTER_TZ = ZoneInfo("America/New_York")


def find_dotenv_file(start: Path = APP_DIR) -> Path | None:
    """The nearest .env in this folder or any folder above it."""
    for folder in (start, *start.parents):
        candidate = folder / ".env"
        if candidate.is_file():
            return candidate
    return None


def load_settings() -> bool:
    """Put the settings into os.environ. Returns True when an OpenAI API key is available."""
    dotenv_file = find_dotenv_file()
    if dotenv_file:
        load_dotenv(dotenv_file, override=True)  # same as the course notebooks: .env wins
    _load_streamlit_secrets()
    return bool(os.getenv("OPENAI_API_KEY"))


def _load_streamlit_secrets() -> None:
    """On Streamlit Community Cloud the keys live in the app's Secrets, not in a .env file."""
    try:
        import streamlit as st
        for key in SETTING_KEYS:
            if key in st.secrets and not os.getenv(key):
                os.environ[key] = str(st.secrets[key])
    except Exception:  # no secrets.toml: fine when running locally
        pass


def chat_model_name() -> str:
    return os.getenv("OPENAI_MODEL") or DEFAULT_CHAT_MODEL


def fast_model_name() -> str:
    return os.getenv("OPENAI_FAST_MODEL") or DEFAULT_FAST_MODEL


def openai_base_url() -> str:
    """Where chat requests go: OPENAI_BASE_URL, else the older OPENAI_API_BASE, else OpenAI."""
    return os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_API_BASE") or OPENAI_URL


def endpoint_host() -> str:
    url = openai_base_url()
    return urlparse(url).hostname or url


def jsearch_key() -> str:
    """Optional RapidAPI key for JSearch, which adds LinkedIn, Indeed and Glassdoor listings."""
    return os.getenv("JSEARCH_API_KEY", "")


def now_local() -> datetime:
    return datetime.now(ROCHESTER_TZ)


def today_local() -> date:
    return now_local().date()


def make_llm(model: str | None = None, fast: bool = False, temperature: float = 0.2):
    """A ChatOpenAI client. Reasoning models (gpt-5, o-series) only accept the default temperature."""
    from langchain_openai import ChatOpenAI
    model = model or (fast_model_name() if fast else chat_model_name())
    reasoning = model.startswith(("gpt-5", "o1", "o3", "o4"))
    return ChatOpenAI(model=model, base_url=openai_base_url(), temperature=None if reasoning else temperature,
                      timeout=90, max_retries=2)
