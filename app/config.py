import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


def normalize_database_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url:
        return "sqlite:///./data/ff_status.db"
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://"):]
    if url.startswith("mysql://"):
        return "mysql+pymysql://" + url[len("mysql://"):]
    return url


@dataclass(frozen=True)
class Settings:
    database_url: str = normalize_database_url(os.getenv("DATABASE_URL", "sqlite:///./data/ff_status.db"))
    admin_username: str = os.getenv("ADMIN_USERNAME", "admin")
    admin_password: str = os.getenv("ADMIN_PASSWORD", "admin123")
    session_secret: str = os.getenv("SESSION_SECRET", "ff-status-panel-dev-secret-change-me")
    session_ttl_hours: int = int(os.getenv("SESSION_TTL_HOURS", "24"))

    # Free Fire client / protocol settings (overridable via env)
    ff_release_version: str = os.getenv("FF_RELEASE_VERSION", "OB56")
    ff_client_version: str = os.getenv("FF_CLIENT_VERSION", "1.135.8")
    ff_client_version_code: str = os.getenv("FF_CLIENT_VERSION_CODE", "2019121503")
    ff_client_using_version: str = os.getenv("FF_CLIENT_USING_VERSION", "7428b253defc164018c604a1ebbfebdf")
    ff_library_token: str = os.getenv(
        "FF_LIBRARY_TOKEN",
        "5b892aaabd688e571f688053118a162b|/data/app/com.dts.freefireth-YPKM8jHEwAJlhpmhDhv5MQ==/base.apk",
    )
    ff_extra_info: str = os.getenv(
        "FF_EXTRA_INFO",
        "KqsHTymw5/5GB23YGniUYN2/q47GATrq7eFeRatf0NkwLKEMQ0PK5BKEk72dPflAxUlEBir6Vtey83XqF593qsl8hwY=",
    )
    ff_login_url: str = os.getenv("FF_LOGIN_URL", "https://loginbp.ppmainecoonghj.com/MajorLogin")
    poll_interval_seconds: int = int(os.getenv("POLL_INTERVAL_SECONDS", "15"))
    demo_mode: bool = os.getenv("DEMO_MODE", "false").lower() in ("1", "true", "yes")


settings = Settings()
