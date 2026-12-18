import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


def env_file_path() -> Path:
    custom = os.environ.get("CHITTI_ENV_FILE", "").strip()
    return Path(custom) if custom else (PROJECT_DIR / ".env")


def _load_dotenv():
    """Load root .env on native runs without overriding explicit env vars or test isolation."""
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("CHITTI_SKIP_DOTENV"):
        return
    env_file = env_file_path()
    if not env_file.is_file():
        return
    for raw in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and v:
            os.environ.setdefault(k, v)


_load_dotenv()


def save_env_var(key: str, value: str):
    """Update a single variable in memory and in .env without touching other entries."""
    clean = value.replace("\r", "").replace("\n", "").strip()
    if clean:
        os.environ[key] = clean
    else:
        os.environ.pop(key, None)
    path = env_file_path()
    if not path.exists() and not path.parent.exists():
        return
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines() if path.is_file() else []
    replaced = False
    out = []
    for line in lines:
        stripped = line.lstrip()
        if not stripped.startswith("#") and "=" in line and line.split("=", 1)[0].strip() == key:
            out.append(f"{key}={clean}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(f"{key}={clean}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


class Settings:
    """Read lazily so tests and operators can change environment variables."""

    @property
    def database_url(self):
        default_sqlite = f"sqlite+aiosqlite:///{(BACKEND_DIR / 'chitti.db').as_posix()}"
        return env("DATABASE_URL", default_sqlite)

    @property
    def upload_dir(self) -> Path:
        return Path(env("UPLOAD_DIR", str(BACKEND_DIR / "data" / "uploads")))

    @property
    def max_upload_bytes(self): return int(env("MAX_UPLOAD_MB", "20")) * 1024 * 1024
    @property
    def cookie_secure(self): return env("COOKIE_SECURE", "false").lower() == "true"
    @property
    def rate_limit_per_minute(self): return int(env("RATE_LIMIT_PER_MINUTE", "120"))
    @property
    def allow_registration(self): return env("ALLOW_REGISTRATION", "true").lower() == "true"


settings = Settings()
