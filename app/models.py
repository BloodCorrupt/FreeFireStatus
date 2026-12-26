from datetime import datetime, timezone
from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship
from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class GuestAccount(Base):
    __tablename__ = "guest_accounts"

    id = Column(Integer, primary_key=True, index=True)
    label = Column(String(120), nullable=False)
    guest_uid = Column(String(64), unique=True, nullable=False, index=True)
    guest_password = Column(String(255), nullable=False)
    source_filename = Column(String(255), nullable=True)

    # Runtime / last known metadata
    account_uid = Column(String(64), nullable=True)
    account_name = Column(String(120), nullable=True)
    region = Column(String(32), nullable=True)
    is_active = Column(Boolean, default=False, nullable=False)
    connection_state = Column(String(32), default="idle", nullable=False)
    last_error = Column(Text, nullable=True)
    last_connected_at = Column(DateTime(timezone=True), nullable=True)

    # Cached MajorLogin session (reused across reconnects/switches until expiry)
    session_token = Column(Text, nullable=True)
    session_url = Column(String(255), nullable=True)
    session_key_b64 = Column(String(64), nullable=True)
    session_iv_b64 = Column(String(64), nullable=True)
    session_timestamp = Column(BigInteger, nullable=True)
    online_ip_port = Column(String(120), nullable=True)
    session_expires_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    friends = relationship("FriendStatus", back_populates="account", cascade="all, delete-orphan")


class FriendStatus(Base):
    __tablename__ = "friend_statuses"

    id = Column(Integer, primary_key=True, index=True)
    account_id = Column(Integer, ForeignKey("guest_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    friend_uid = Column(String(64), nullable=False, index=True)
    friend_name = Column(String(120), nullable=False, default="")

    # Status fields: offline, online, lobby, in_match, in_squad, in_room
    status_code = Column(String(32), nullable=False, default="offline")
    status_label = Column(String(120), nullable=False, default="Offline")
    activity_detail = Column(String(255), nullable=True)
    room_id = Column(String(64), nullable=True)
    leader_uid = Column(String(64), nullable=True)
    raw_state = Column(Text, nullable=True)

    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    account = relationship("GuestAccount", back_populates="friends")


class TrackedUid(Base):
    __tablename__ = "tracked_uids"

    id = Column(Integer, primary_key=True, index=True)
    uid = Column(String(64), unique=True, nullable=False, index=True)
    nickname = Column(String(120), nullable=False, default="")

    status_code = Column(String(32), nullable=False, default="offline")
    status_label = Column(String(120), nullable=False, default="Offline")
    activity_detail = Column(String(255), nullable=True)
    room_id = Column(String(64), nullable=True)
    leader_uid = Column(String(64), nullable=True)

    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
