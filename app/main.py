from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Cookie, Depends, FastAPI, File, Form, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import (
    SESSION_COOKIE_NAME,
    create_session_token,
    decode_session_token,
    require_auth,
    verify_credentials,
)
from app.config import settings
from app.database import Base, engine, ensure_schema_columns, get_db, get_db_dialect
from app.ff_client import connection_manager, parse_guest_file_content
from app.models import FriendStatus, GuestAccount, TrackedUid

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_schema_columns()
    await connection_manager.start()
    yield
    await connection_manager.stop()


app = FastAPI(title="Free Fire Status Panel", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class LoginRequest(BaseModel):
    username: str
    password: str


class ManualAccountRequest(BaseModel):
    label: Optional[str] = None
    guest_uid: str
    guest_password: str
    activate: bool = True


class TrackedUidRequest(BaseModel):
    uid: str
    nickname: Optional[str] = None


def _serialize_account(acc: GuestAccount) -> dict:
    return {
        "id": acc.id,
        "label": acc.label,
        "guest_uid": acc.guest_uid,
        "source_filename": acc.source_filename,
        "account_uid": acc.account_uid,
        "account_name": acc.account_name,
        "region": acc.region,
        "is_active": acc.is_active,
        "connection_state": acc.connection_state,
        "last_error": acc.last_error,
        "last_connected_at": acc.last_connected_at.isoformat() if acc.last_connected_at else None,
        "created_at": acc.created_at.isoformat() if acc.created_at else None,
    }


def _serialize_friend(f: FriendStatus) -> dict:
    return {
        "id": f.id,
        "friend_uid": f.friend_uid,
        "friend_name": f.friend_name,
        "status_code": f.status_code,
        "status_label": f.status_label,
        "activity_detail": f.activity_detail,
        "room_id": f.room_id,
        "leader_uid": f.leader_uid,
        "last_seen_at": f.last_seen_at.isoformat() if f.last_seen_at else None,
        "updated_at": f.updated_at.isoformat() if f.updated_at else None,
    }


def _serialize_tracked(t: TrackedUid) -> dict:
    return {
        "id": t.id,
        "uid": t.uid,
        "nickname": t.nickname,
        "status_code": t.status_code,
        "status_label": t.status_label,
        "activity_detail": t.activity_detail,
        "room_id": t.room_id,
        "leader_uid": t.leader_uid,
        "last_seen_at": t.last_seen_at.isoformat() if t.last_seen_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }


@app.get("/")
async def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/health")
async def health():
    return {"status": "ok", "db": get_db_dialect()}


@app.get("/api/auth/me")
async def auth_me(ff_panel_session: Optional[str] = Cookie(default=None)):
    user = decode_session_token(ff_panel_session or "")
    return {"authenticated": bool(user), "username": user}


@app.post("/api/auth/login")
async def login(body: LoginRequest, response: Response):
    if not verify_credentials(body.username, body.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    token = create_session_token(body.username.strip())
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=settings.session_ttl_hours * 3600,
    )
    return {"authenticated": True, "username": body.username.strip()}


@app.post("/api/auth/logout")
async def logout(response: Response):
    response.delete_cookie(key=SESSION_COOKIE_NAME)
    return {"authenticated": False}


@app.get("/api/accounts")
async def list_accounts(
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
):
    accounts = db.query(GuestAccount).order_by(GuestAccount.id.asc()).all()
    return {"accounts": [_serialize_account(a) for a in accounts]}


async def _save_account_record(
    db: Session,
    guest_uid: str,
    guest_password: str,
    label: str,
    source_filename: Optional[str],
    activate: bool,
) -> GuestAccount:
    acc = db.query(GuestAccount).filter(GuestAccount.guest_uid == guest_uid).first()
    if acc:
        acc.guest_password = guest_password
        if label:
            acc.label = label
        if source_filename:
            acc.source_filename = source_filename
    else:
        has_any = db.query(GuestAccount).count() > 0
        acc = GuestAccount(
            label=label or f"Guest {guest_uid}",
            guest_uid=guest_uid,
            guest_password=guest_password,
            source_filename=source_filename,
            is_active=not has_any,
        )
        db.add(acc)

    db.commit()
    db.refresh(acc)

    if activate or acc.is_active:
        db.query(GuestAccount).update({GuestAccount.is_active: False})
        acc.is_active = True
        acc.connection_state = "connecting"
        acc.last_error = None
        db.commit()
        db.refresh(acc)
        await connection_manager.switch_account(acc.id)

    return acc


@app.post("/api/accounts/upload")
async def upload_account(
    file: UploadFile = File(...),
    label: Optional[str] = Form(default=None),
    activate: bool = Form(default=True),
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
):
    raw_bytes = await file.read()
    if len(raw_bytes) > 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 1 MB)")

    try:
        guest_uid, guest_password = parse_guest_file_content(raw_bytes)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    clean_label = (label or "").strip() or (file.filename or f"Guest {guest_uid}")
    acc = await _save_account_record(
        db=db,
        guest_uid=guest_uid,
        guest_password=guest_password,
        label=clean_label,
        source_filename=file.filename,
        activate=activate,
    )
    return {"account": _serialize_account(acc)}


@app.post("/api/accounts/manual")
async def add_manual_account(
    body: ManualAccountRequest,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
):
    uid = body.guest_uid.strip()
    pw = body.guest_password.strip()
    if not uid or not pw:
        raise HTTPException(status_code=400, detail="guest_uid and guest_password are required")

    acc = await _save_account_record(
        db=db,
        guest_uid=uid,
        guest_password=pw,
        label=(body.label or "").strip() or f"Guest {uid}",
        source_filename="manual-entry",
        activate=body.activate,
    )
    return {"account": _serialize_account(acc)}


@app.post("/api/accounts/{account_id}/activate")
async def activate_account(
    account_id: int,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
):
    acc = db.query(GuestAccount).filter(GuestAccount.id == account_id).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")

    db.query(GuestAccount).update({GuestAccount.is_active: False})
    acc.is_active = True
    acc.connection_state = "connecting"
    acc.last_error = None
    db.commit()
    db.refresh(acc)

    await connection_manager.switch_account(acc.id)
    return {"account": _serialize_account(acc)}


@app.delete("/api/accounts/{account_id}")
async def delete_account(
    account_id: int,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
):
    acc = db.query(GuestAccount).filter(GuestAccount.id == account_id).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")

    was_active = acc.is_active
    db.delete(acc)
    db.commit()

    if was_active:
        next_acc = db.query(GuestAccount).order_by(GuestAccount.id.asc()).first()
        if next_acc:
            next_acc.is_active = True
            db.commit()
            await connection_manager.switch_account(next_acc.id)
        else:
            await connection_manager.switch_account(-1)

    return {"deleted": True}


@app.get("/api/status")
async def get_status(
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
):
    active = db.query(GuestAccount).filter(GuestAccount.is_active == True).first()  # noqa: E712
    friends = []
    counts = {"total": 0, "online": 0, "in_match": 0, "in_squad": 0, "in_room": 0, "offline": 0}

    if active:
        rows = (
            db.query(FriendStatus)
            .filter(FriendStatus.account_id == active.id)
            .order_by(FriendStatus.status_code.asc(), FriendStatus.friend_name.asc())
            .all()
        )
        friends = [_serialize_friend(r) for r in rows]
        counts["total"] = len(friends)
        for f in friends:
            code = f["status_code"]
            if code in counts:
                counts[code] += 1

    tracked_rows = db.query(TrackedUid).order_by(TrackedUid.id.desc()).all()

    return {
        "db_dialect": get_db_dialect(),
        "demo_mode": settings.demo_mode,
        "poll_interval_seconds": settings.poll_interval_seconds,
        "active_account": _serialize_account(active) if active else None,
        "counts": counts,
        "friends": friends,
        "tracked": [_serialize_tracked(t) for t in tracked_rows],
    }


@app.get("/api/tracked")
async def list_tracked(_user: str = Depends(require_auth), db: Session = Depends(get_db)):
    rows = db.query(TrackedUid).order_by(TrackedUid.id.desc()).all()
    return {"tracked": [_serialize_tracked(t) for t in rows]}


@app.post("/api/tracked")
async def add_tracked(
    body: TrackedUidRequest,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
):
    uid = body.uid.strip()
    if not uid.isdigit():
        raise HTTPException(status_code=400, detail="UID must be numeric")
    nickname = (body.nickname or "").strip()
    if not nickname:
        active = db.query(GuestAccount).filter(GuestAccount.is_active == True).first()  # noqa: E712
        if active and active.connection_state == "online":
            try:
                profile = await connection_manager.lookup_player(active.id, int(uid))
                nickname = profile.get("nickname") or ""
            except Exception:
                pass
    row = db.query(TrackedUid).filter(TrackedUid.uid == uid).first()
    if row:
        if nickname:
            row.nickname = nickname
    else:
        row = TrackedUid(
            uid=uid,
            nickname=nickname or f"Player {uid}",
            status_code="offline",
            status_label="Checking...",
        )
        db.add(row)
    db.commit()
    db.refresh(row)
    connection_manager.trigger_refresh()
    return {"tracked": _serialize_tracked(row)}


@app.delete("/api/tracked/{uid}")
async def delete_tracked(
    uid: str,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
):
    row = db.query(TrackedUid).filter(TrackedUid.uid == uid.strip()).first()
    if not row:
        raise HTTPException(status_code=404, detail="Tracked UID not found")
    db.delete(row)
    db.commit()
    return {"deleted": True}


@app.post("/api/status/refresh")
async def refresh_status(_user: str = Depends(require_auth)):
    connection_manager.trigger_refresh()
    return {"refreshing": True}


@app.get("/api/player/{target_uid}")
async def lookup_player(
    target_uid: str,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
):
    if not target_uid.strip().isdigit():
        raise HTTPException(status_code=400, detail="UID must be numeric")
    active = db.query(GuestAccount).filter(GuestAccount.is_active == True).first()  # noqa: E712
    if not active:
        raise HTTPException(status_code=400, detail="No active guest account selected")

    try:
        profile = await connection_manager.lookup_player(active.id, int(target_uid.strip()))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    friend_row = (
        db.query(FriendStatus)
        .filter(
            FriendStatus.account_id == active.id,
            FriendStatus.friend_uid == target_uid.strip(),
        )
        .first()
    )
    profile["is_friend"] = friend_row is not None
    profile["live_status"] = _serialize_friend(friend_row) if friend_row else None
    return {"player": profile}


@app.post("/api/player/{target_uid}/friend-request")
async def send_friend_request(
    target_uid: str,
    _user: str = Depends(require_auth),
    db: Session = Depends(get_db),
):
    if not target_uid.strip().isdigit():
        raise HTTPException(status_code=400, detail="UID must be numeric")
    active = db.query(GuestAccount).filter(GuestAccount.is_active == True).first()  # noqa: E712
    if not active:
        raise HTTPException(status_code=400, detail="No active guest account selected")

    try:
        msg = await connection_manager.send_friend_request(active.id, int(target_uid.strip()))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "message": msg}
