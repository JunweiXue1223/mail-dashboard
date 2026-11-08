"""Paths and settings, loaded from .env."""
from pathlib import Path
import os

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"  # git-ignored: holds credentials, token and the database
DATA_DIR.mkdir(exist_ok=True)

DB_PATH = Path(os.getenv("DB_PATH", DATA_DIR / "mail.db"))
CREDENTIALS_PATH = DATA_DIR / "credentials.json"  # OAuth client file from Google Cloud
TOKEN_PATH = DATA_DIR / "token.json"  # created after the first sign-in

CLASSIFY_MODEL = os.getenv("CLASSIFY_MODEL", "gemini-2.5-flash")
AGENT_MODEL = os.getenv("AGENT_MODEL", "gemini-2.5-flash")

BODY_CHAR_LIMIT = 2500  # how much of each email body is sent to the model


def load_categories() -> list[dict]:
    with open(ROOT / "categories.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)["categories"]
