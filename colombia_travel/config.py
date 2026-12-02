"""Settings for the Colombia Travel Assistant: API key, model names and where the data lives.

The OpenAI key is read from the first .env file found walking up from this folder (so the
repository's .env works), or from Streamlit secrets when the app runs on Streamlit Community Cloud.
On the class JupyterHub server, the home folder's .env points at the class LLM server, so the app
needs its own .env (see README.md).
"""
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parent
DB_PATH = APP_DIR / "_sql_db" / "colombia_hotels.db"
CHROMA_DIR = APP_DIR / "chroma"
COLLECTION_NAME = "colombia"

DEFAULT_CHAT_MODEL = "gpt-4.1"  # gpt-4.1-mini is cheaper but drops matches when applying per-night price limits
EMBEDDING_MODEL = "text-embedding-3-small"
OPENAI_URL = "https://api.openai.com/v1"

SETTING_KEYS = ("OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL")


def find_dotenv_file(start: Path = APP_DIR) -> Path | None:
    """The nearest .env in this folder or any folder above it."""
    for folder in (start, *start.parents):
        candidate = folder / ".env"
        if candidate.is_file():
            return candidate
    return None


def load_settings() -> bool:
    """Put the OpenAI settings into os.environ. Returns True when an API key is available."""
    dotenv_file = find_dotenv_file()
    if dotenv_file:
        load_dotenv(dotenv_file, override=True)  # same as the course notebooks: .env wins
    if not os.getenv("OPENAI_API_KEY"):
        _load_streamlit_secrets()
    return bool(os.getenv("OPENAI_API_KEY"))


def _load_streamlit_secrets() -> None:
    """On Streamlit Community Cloud the key lives in the app's Secrets, not in a .env file."""
    try:
        import streamlit as st
        for key in SETTING_KEYS:
            if key in st.secrets and not os.getenv(key):
                os.environ[key] = str(st.secrets[key])
    except Exception:  # no secrets.toml: fine when running locally
        pass


def chat_model_name() -> str:
    return os.getenv("OPENAI_MODEL") or DEFAULT_CHAT_MODEL


def openai_base_url() -> str:
    """Where chat and embedding requests go: OPENAI_BASE_URL, else the older OPENAI_API_BASE, else OpenAI.

    The app passes this to LangChain itself, because LangChain would otherwise let OPENAI_API_BASE win.
    """
    return os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_API_BASE") or OPENAI_URL


def endpoint_host() -> str:
    """The model server's host name, e.g. api.openai.com."""
    url = openai_base_url()
    return urlparse(url).hostname or url


COLOMBIA_TZ = timezone(timedelta(hours=-5), "COT")  # Colombia has no daylight saving time


def today_in_colombia() -> date:
    return datetime.now(COLOMBIA_TZ).date()
