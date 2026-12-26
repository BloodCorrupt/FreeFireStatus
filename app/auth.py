import hmac
from datetime import datetime, timedelta, timezone
import jwt
from fastapi import Cookie, HTTPException, status
from app.config import settings

SESSION_COOKIE_NAME = "ff_panel_session"


def verify_credentials(username: str, password: str) -> bool:
    user_ok = hmac.compare_digest(username.strip(), settings.admin_username)
    pass_ok = hmac.compare_digest(password, settings.admin_password)
    return user_ok and pass_ok


def create_session_token(username: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "iat": now,
        "exp": now + timedelta(hours=settings.session_ttl_hours),
    }
    return jwt.encode(payload, settings.session_secret, algorithm="HS256")


def decode_session_token(token: str) -> str | None:
    if not token:
        return None
    try:
        payload = jwt.decode(token, settings.session_secret, algorithms=["HS256"])
        return payload.get("sub")
    except jwt.PyJWTError:
        return None


def require_auth(ff_panel_session: str | None = Cookie(default=None)) -> str:
    user = decode_session_token(ff_panel_session or "")
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return user
