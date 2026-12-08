import os
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent


def load_env() -> None:
    env_file = API_DIR / ".env"
    if not env_file.exists():
        return

    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


load_env()

APP_KEY = os.environ.get("APP_KEY", "local-development-key-change-me")
DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
DB_PORT = int(os.environ.get("DB_PORT", "3306"))
DB_USER = os.environ.get("DB_USER", "root")
DB_PASS = os.environ.get("DB_PASS", "")
DB_NAME = os.environ.get("DB_NAME", "nextjs_admin")
MESSAGE_UPLOAD_DIR = Path(
    os.environ.get("MESSAGE_UPLOAD_DIR", API_DIR / "storage" / "messages")
)
SESSION_HOURS = 24
REMEMBER_DAYS = 30
