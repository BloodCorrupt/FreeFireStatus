import asyncio
import base64
import json
import logging
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import jwt
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

from app.config import settings
from app.database import SessionLocal
from app.models import FriendStatus, GuestAccount, TrackedUid
from app.pb2 import Fo_pb2, MajoRLoGinrEs_pb2, PorTs_pb2

logger = logging.getLogger("ff_client")

AES_LOGIN_KEY = base64.b64decode("ND4hP0RNRio0VSs6VCQuNA==")
AES_LOGIN_IV = base64.b64decode("dHJ1MSplTiF0SUMuYn1qfg==")
FF_USER_AGENT = "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)"
GARENA_CLIENT_SECRET = "2ee44819e9b4598845141067b281621874d0d5d7af9d8f7e00c1e54715b7d1e3"

FIELD_94 = (
    "KqsHTwiTohVhL9t8dpkxEb+jnDYS4XLx3F617IpTZGMdiHOry35g2vDq4qeKEYV2tvoXWzkaKK46"
    "MPd0Zxrs7OgDN9vPvi4c64TQffvaCBIFBMOH"
)
FIELD_102 = bytes.fromhex("4001164e020d0b5364")
FIELD_108 = bytes.fromhex(
    "47475245010101006b020000966fe669f7b53b3a128690a879e4888138ef11480103b4902e4200ad68fba25ce117cc06f1715112325b0f0c53657c1ad2a7e37e35a95df28b709e091343dbb55e132ce3f387c2d9e5becfe6cbdfc8a4c30450fbca3b80c87b53e999dd3534be12ac811ee8c043a262f2c64c7a461cea083d9415d392eeeddeeeeac4735834db3459d2551f771d4752d8dc1b28cef9b9702b4191ec3619091dfb1b54ac47af3915d7afeaf9f45e33a878e846502f5aaefd2ba5faa44958df675130fa55902901f009cc4dc0fe067ddf88b71c5490ff5d0243c7ffdf3dd224f1902ca718bbd36d32c082e6127ebe9f054cad8a372fdc50d6dd464ba3e441f2628a3a7507428c2a32626699e1ba790958e0720ac708cc9e00b1c52ded33c87cf8909eec19a07c8623b826a575d5e19381f794d7a15c103ffc26be796eadf06734a9adb819a6d9204785fa4fd0dc71750a623e17adcf737aaff94f5622874c617520df8fde6ccc74403a5b75b492bbad087615a1e51ba34807227a74f39ebe6adf526d92dee15af15dc11953b6ee66ef8d37a9850a3e1dbdca9992ace8d7695af15c178702627436e25b9433dbee11d4cdd33e3edf54c41eca69a27164289238239797fc1434dc6f74ea31af405276b06027e3b5579208553881d7c24afc118ce32d487c9c7daf1a0b00088d96cffb558e6b6833e1f9c2045f036d99ca8343db484d00beb5bf0ad49f9a4943df914d56c55783455470a6d062c98ce8fe18104d2c93ac15d51a436102f3a08358bdcd9ec9efad6fd9ee894249d6645d920a33da8f601587c713b259e534ae9d58440a7db42ac0a45997dd81273a5559a4288aade781a4fca201d569603949b6c633e6ee6b09b0b3895ca76a705695f299e6a41757897c55cf4b5f84c3eed8a0d6dc3e9aea426ec1c75a5c7a916ab6"
)


def parse_guest_file_content(raw_bytes: bytes) -> tuple[str, str]:
    """Parse guest100067.dat / .txt / .json content into (guest_uid, guest_password)."""
    text = raw_bytes.decode("utf-8", errors="strict").strip()
    data = json.loads(text)

    if isinstance(data, dict) and "guest_account_info" in data:
        info = data["guest_account_info"]
        uid = str(info.get("com.garena.msdk.guest_uid", "")).strip()
        pw = str(info.get("com.garena.msdk.guest_password", "")).strip()
        if uid and pw:
            return uid, pw

    if isinstance(data, dict):
        uid = str(data.get("guest_uid") or data.get("uid") or "").strip()
        pw = str(data.get("guest_password") or data.get("password") or "").strip()
        if uid and pw:
            return uid, pw

    raise ValueError("Invalid guest account file format. Expected guest_account_info with guest_uid and guest_password.")


def _random_msdk_ua() -> str:
    versions = ["5.4.0P1", "5.4.3B2", "5.5.0P1", "5.5.2P3"]
    models = ["SM-A515F", "SM-A725F", "POCO M4 Pro", "Redmi 9C", "OnePlus Nord", "ASUS_Z01QD"]
    androids = ["10", "11", "12", "13"]
    return f"GarenaMSDK/{random.choice(versions)}({random.choice(models)};Android {random.choice(androids)};en-US;USA;)"


def _encode_uid_varint(uid: int) -> str:
    n = int(uid)
    out = []
    while n:
        out.append((n & 0x7F) | (0x80 if n > 0x7F else 0))
        n >>= 7
    if not out:
        out.append(0)
    return bytes(out).hex()


def _aes_encrypt_hex(hex_str: str, key: bytes, iv: bytes) -> str:
    cipher = AES.new(key, AES.MODE_CBC, iv)
    return cipher.encrypt(pad(bytes.fromhex(hex_str), 16)).hex()


def _generate_tcp_packet(payload_hex: str, pkt_type: str, key: bytes, iv: bytes) -> bytes:
    enc_hex = _aes_encrypt_hex(payload_hex, key, iv)
    length_hex = hex(len(enc_hex) // 2)[2:]
    if len(length_hex) == 1:
        length_hex = "0" + length_hex
    header = pkt_type + ("0" * (8 - len(length_hex))) + length_hex
    return bytes.fromhex(header + enc_hex)


def _decode_varint(buf: bytes, pos: int) -> tuple[int, int]:
    val = 0
    shift = 0
    while pos < len(buf):
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    return val, pos


def decode_proto_dict(buf: bytes) -> dict[int, Any]:
    """Lightweight pure-Python protobuf wire decoder."""
    pos = 0
    result: dict[int, Any] = {}
    while pos < len(buf):
        tag, pos = _decode_varint(buf, pos)
        field = tag >> 3
        wire = tag & 0x07
        if field <= 0 or field > 10000:
            raise ValueError("Invalid protobuf field")
        if wire == 0:
            val, pos = _decode_varint(buf, pos)
        elif wire == 1:
            if pos + 8 > len(buf):
                raise ValueError("Truncated fixed64")
            val = int.from_bytes(buf[pos:pos + 8], "little")
            pos += 8
        elif wire == 2:
            ln, pos = _decode_varint(buf, pos)
            if pos + ln > len(buf):
                raise ValueError("Truncated length-delimited")
            sub = buf[pos:pos + ln]
            pos += ln
            # Prefer UTF-8 string if it looks like printable text; otherwise try nested message
            text = None
            try:
                decoded = sub.decode("utf-8")
                if decoded and all(ch.isprintable() or ch in "\r\n\t" for ch in decoded):
                    text = decoded
            except UnicodeDecodeError:
                pass
            if text is not None:
                val = text
            else:
                try:
                    nested = decode_proto_dict(sub)
                    val = nested if nested else sub.decode("utf-8", errors="replace")
                except Exception:
                    val = sub.decode("utf-8", errors="replace")
        elif wire == 5:
            if pos + 4 > len(buf):
                raise ValueError("Truncated fixed32")
            val = int.from_bytes(buf[pos:pos + 4], "little")
            pos += 4
        else:
            raise ValueError("Unsupported wire type")

        if field in result:
            if not isinstance(result[field], list):
                result[field] = [result[field]]
            result[field].append(val)
        else:
            result[field] = val
    return result


def _region_pkt_suffix(region: str | None) -> str:
    reg = (region or "").strip().lower()
    if reg == "ind":
        return "14"
    if reg == "bd":
        return "19"
    return "15"


def build_tcp_auth_packet(
    account_uid: int, token: str, timestamp: int, key: bytes, iv: bytes, region: str | None = None
) -> bytes:
    uid_hex = hex(int(account_uid))[2:].zfill(16)
    ts_hex = hex(int(timestamp))[2:].zfill(8)
    now_hex = hex(int(time.time()))[2:].zfill(8)
    enc_token = _aes_encrypt_hex(token.encode().hex(), key, iv)
    enc_len_hex = hex(len(enc_token) // 2)[2:].zfill(8)
    suffix = _region_pkt_suffix(region)
    return bytes.fromhex(f"69{suffix}{uid_hex}{ts_hex}00000000{now_hex}{enc_len_hex}{enc_token}")


def build_status_query_packet(
    target_uid: int, key: bytes, iv: bytes, region: str | None = None
) -> bytes:
    uid_hex = _encode_uid_varint(int(target_uid))
    uid_byte_len = len(uid_hex) // 2
    inner_len = hex(uid_byte_len + 4)[2:].zfill(2)
    uid_len_hex = hex(uid_byte_len)[2:].zfill(2)
    pk = f"080112{inner_len}0a{uid_len_hex}{uid_hex}1005"
    return _generate_tcp_packet(pk, f"0f{_region_pkt_suffix(region)}", key, iv)


def interpret_status_packet(proto_bytes: bytes) -> dict[str, Any] | None:
    """Parse 0f00 status response protobuf into normalized status dict."""
    parsed = decode_proto_dict(proto_bytes)
    if parsed.get(2) != 15:
        return None

    node5 = parsed.get(5)
    if not isinstance(node5, dict):
        return None
    node1 = node5.get(1)
    if not isinstance(node1, dict):
        # Offline response format: field 5 -> field 2 = 5, field 3 = varint UID bytes
        raw_uid = node5.get(3)
        if raw_uid is not None:
            if isinstance(raw_uid, int):
                off_uid = raw_uid
            elif isinstance(raw_uid, str):
                # Re-encode latin1/utf-8 or parse from raw proto_bytes directly
                off_uid = None
                # Extract field 5 -> field 3 raw bytes from proto_bytes
                pos = 0
                while pos < len(proto_bytes):
                    tag, pos = _decode_varint(proto_bytes, pos)
                    fn, wt = tag >> 3, tag & 0x07
                    if wt == 0:
                        _, pos = _decode_varint(proto_bytes, pos)
                    elif wt == 1:
                        pos += 8
                    elif wt == 2:
                        ln, pos = _decode_varint(proto_bytes, pos)
                        sub = proto_bytes[pos : pos + ln]
                        pos += ln
                        if fn == 5:
                            sp = 0
                            while sp < len(sub):
                                stag, sp = _decode_varint(sub, sp)
                                sfn, swt = stag >> 3, stag & 0x07
                                if swt == 0:
                                    _, sp = _decode_varint(sub, sp)
                                elif swt == 2:
                                    sln, sp = _decode_varint(sub, sp)
                                    ssub = sub[sp : sp + sln]
                                    sp += sln
                                    if sfn == 3:
                                        off_uid, _ = _decode_varint(ssub, 0)
                    elif wt == 5:
                        pos += 4
                    else:
                        break
            else:
                off_uid = None
            if off_uid:
                return {
                    "friend_uid": str(off_uid),
                    "status_code": "offline",
                    "status_label": "Offline",
                    "activity_detail": "Offline",
                    "room_id": None,
                    "leader_uid": None,
                    "raw_state": json.dumps(parsed, default=str),
                }
        return None

    player_uid = node1.get(1)
    if not player_uid:
        return None

    state_val = node1.get(3, 0)
    flag_11 = node1.get(11)
    room_id = node1.get(15)
    mode_id = node1.get(5)
    in_match_flag = node1.get(14)
    raw_leader = node1.get(6)
    leader_uid = raw_leader if isinstance(raw_leader, int) and raw_leader >= 100000 else None

    # Map Free Fire status codes
    if room_id:
        status_code = "in_room"
        status_label = "In Custom Room"
        activity_detail = f"Room #{room_id}"
    elif state_val in (3, 4, 5) or in_match_flag == 2:
        status_code = "in_match"
        status_label = "In Match"
        activity_detail = f"Playing match (Mode {mode_id})" if mode_id is not None else "Playing a match"
    elif state_val == 2 or (leader_uid and str(leader_uid) != str(player_uid)):
        status_code = "in_squad"
        status_label = "In Squad"
        activity_detail = f"Team Leader: {leader_uid}" if leader_uid else "In lobby squad"
    elif state_val == 1:
        status_code = "online"
        status_label = "Online (Lobby)"
        activity_detail = "Solo in lobby" if flag_11 == 1 else "In game lobby"
    else:
        status_code = "offline"
        status_label = "Offline"
        activity_detail = "Offline"

    return {
        "friend_uid": str(player_uid),
        "status_code": status_code,
        "status_label": status_label,
        "activity_detail": activity_detail,
        "room_id": str(room_id) if room_id else None,
        "leader_uid": str(leader_uid) if leader_uid else None,
        "raw_state": json.dumps(parsed, default=str),
    }


def _wire_varint(value: int) -> bytes:
    out = bytearray()
    while value > 127:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _wire_field(field_number: int, value: Any) -> bytes:
    if isinstance(value, bool):
        value = 1 if value else 0
    if isinstance(value, int):
        return _wire_varint((field_number << 3) | 0) + _wire_varint(value)
    raw = value.encode("utf-8") if isinstance(value, str) else bytes(value)
    return _wire_varint((field_number << 3) | 2) + _wire_varint(len(raw)) + raw


def _build_major_login_payload(
    open_id: str,
    access_token: str,
    client_version: str,
    client_version_code: str,
) -> bytes:
    fields: dict[int, Any] = {
        3: time.strftime("%Y-%m-%d %H:%M:%S"),
        4: "free fire",
        5: 1,
        7: client_version,
        8: "Android OS 13 / API-33 (TP1A.220624.014_MOD1/eng.compil.20241021.172233)",
        9: "Handheld",
        10: "45412",
        11: "WIFI",
        12: 1280,
        13: 720,
        14: "360",
        15: "ARM64 FP ASIMD AES | 2256 | 8",
        16: 5459,
        17: "Mali-G610",
        18: "OpenGL ES 3.2 v1.g18p0-01eac0.cd571ae59e7ea544df5464df2f921592",
        19: "Google|dcb19845-ccc2-461c-b25d-3649968b6e56",
        20: "162.128.225.202",
        21: "en",
        22: open_id,
        23: "4",
        24: "Handheld",
        25: "vivo V2238",
        26: "SG",
        29: access_token,
        30: 1,
        41: "45412",
        42: "WIFI",
        57: settings.ff_client_using_version,
        60: 28294,
        61: 23330,
        62: 2268,
        64: 23458,
        65: 28294,
        66: 23458,
        67: 28294,
        70: 4,
        73: 1,
        74: "/data/app/~~WdrRGrSpLpM8bAOBWGlNbA==/com.dts.freefireth-6xEWJNa-_NAixi-6sdVZ4Q==/lib/arm64",
        76: 1,
        77: "5c88d87289ac28a96ef28de08b51e00c|/data/app/~~WdrRGrSpLpM8bAOBWGlNbA==/com.dts.freefireth-6xEWJNa-_NAixi-6sdVZ4Q==/base.apk",
        78: 6,
        79: 2,
        81: "64",
        83: client_version_code,
        85: 3,
        86: "OpenGLES2",
        87: 8191,
        88: 4,
        92: 10247,
        93: "3rd_party",
        94: FIELD_94,
        95: 2000000,
        96: '{"cur_rate":[30,45,60],"support_etc2":false}',
        97: 1,
        98: 1,
        99: "4",
        100: "4",
        102: FIELD_102,
        104: 54817,
        105: 1,
        106: "https://dl.cdn.freefiremobile.com/live/ABHotUpdates/|https://dl-core.cdn.freefiremobile.com/live/ABHotUpdates/|6a424c8e961f5b2ca2bb70259b5a2685",
        107: "1.4ef81b4991eb0446",
        108: FIELD_108,
    }
    raw = b"".join(_wire_field(k, v) for k, v in fields.items())
    cipher = AES.new(AES_LOGIN_KEY, AES.MODE_CBC, AES_LOGIN_IV)
    return cipher.encrypt(pad(raw, AES.block_size))


class FatalAccountError(RuntimeError):
    """Non-transient account error (e.g. banned/suspended) that should not auto-retry."""


def _parse_major_login_response(content: bytes) -> MajoRLoGinrEs_pb2.MajorLoginRes:
    for offset in (64, 0, 8, 16, 32, 48, 56, 72, 80, 96, 112, 128):
        if offset >= len(content):
            continue
        msg = MajoRLoGinrEs_pb2.MajorLoginRes()
        try:
            msg.ParseFromString(content[offset:])
        except Exception:
            continue
        if msg.token.startswith("eyJ"):
            return msg
    tail = content[64:] if len(content) > 64 else content
    try:
        parsed = decode_proto_dict(tail)
        notice = parsed.get(13)
        if isinstance(notice, dict) and notice.get(4):
            reason = notice[4]
            raise FatalAccountError(f"Garena blocked login: {reason}")
    except FatalAccountError:
        raise
    except Exception:
        pass
    raise RuntimeError(f"MajorLogin returned no token (len={len(content)}, detail={tail!r})")


def _extract_jwt_expiry(token: str) -> datetime:
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
        exp = claims.get("exp")
        if exp:
            return datetime.fromtimestamp(int(exp), tz=timezone.utc)
    except Exception:
        pass
    return datetime.now(timezone.utc) + timedelta(hours=6)


class AccountConnectionManager:
    """Manages the active Free Fire account TCP connection and friend status polling."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._refresh_event = asyncio.Event()
        self._stop_event = asyncio.Event()

    async def start(self) -> None:
        self._stop_event.clear()
        self._ensure_worker_running()

    async def stop(self) -> None:
        self._stop_event.set()
        self._refresh_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await asyncio.wait_for(self._task, timeout=2.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass

    def _ensure_worker_running(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_loop())

    async def switch_account(self, account_id: int) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await asyncio.wait_for(self._task, timeout=2.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
        self._refresh_event.clear()
        self._task = asyncio.create_task(self._run_loop())

    def trigger_refresh(self) -> None:
        self._refresh_event.set()

    async def _get_or_create_session(self, client: httpx.AsyncClient, account_id: int) -> dict[str, Any]:
        sess = self._load_cached_session(account_id)
        if sess is not None:
            return sess
        db = SessionLocal()
        try:
            acc = db.query(GuestAccount).filter(GuestAccount.id == account_id).first()
            if not acc:
                raise RuntimeError("Account not found")
            uid, pw = acc.guest_uid, acc.guest_password
        finally:
            db.close()
        return await self._fresh_login(client, account_id, uid, pw)

    async def lookup_player(self, account_id: int, target_uid: int) -> dict[str, Any]:
        if settings.demo_mode:
            return {
                "uid": str(target_uid),
                "nickname": f"Player_{str(target_uid)[-4:]}",
                "region": "BD",
                "level": 68,
                "likes": 14280,
                "bio": "Demo mode profile preview",
                "created_at": "2020-05-14 10:30",
                "last_login": "2026-12-26 22:10",
                "clan": {
                    "uid": "3019283746",
                    "name": "NIGHT_RAIDERS",
                    "level": 6,
                    "members": 42,
                    "leader_name": "RAISTAR_YT",
                },
            }

        async with httpx.AsyncClient(verify=False, timeout=20.0) as client:
            sess = await self._get_or_create_session(client, account_id)
            base_url = sess["base_url"]
            headers = {
                "Host": base_url.split("://", 1)[1].split("/", 1)[0],
                "User-Agent": FF_USER_AGENT,
                "Accept": "*/*",
                "Accept-Encoding": "deflate, gzip",
                "X-GA-SV": str(int(time.time())),
                "Authorization": f"Bearer {sess['token']}",
                "X-GA": "v1 1",
                "ReleaseVersion": settings.ff_release_version,
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Unity-Version": "2018.4.12f1",
            }
            payload_hex = f"08{_encode_uid_varint(target_uid)}1007"
            enc_body = bytes.fromhex(_aes_encrypt_hex(payload_hex, AES_LOGIN_KEY, AES_LOGIN_IV))
            resp = await client.post(f"{base_url}/GetPlayerPersonalShow", data=enc_body, headers=headers)
            if resp.status_code in (401, 403):
                self._clear_cached_session(account_id)
                sess = await self._get_or_create_session(client, account_id)
                headers["Authorization"] = f"Bearer {sess['token']}"
                resp = await client.post(f"{base_url}/GetPlayerPersonalShow", data=enc_body, headers=headers)
            if resp.status_code != 200:
                raise RuntimeError(f"Lookup failed ({resp.status_code}): {resp.text[:120]}")

            parsed = decode_proto_dict(resp.content)
            p1 = parsed.get(1)
            if not isinstance(p1, dict) or not p1.get(1):
                raise RuntimeError("Player not found or empty response")

            def _fmt_ts(ts_val: Any) -> str | None:
                if isinstance(ts_val, int) and ts_val > 0:
                    return datetime.fromtimestamp(ts_val, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                return None

            p6 = parsed.get(6) if isinstance(parsed.get(6), dict) else None
            p7 = parsed.get(7) if isinstance(parsed.get(7), dict) else {}
            p9 = parsed.get(9) if isinstance(parsed.get(9), dict) else {}
            clan = None
            if p6 and p6.get(1):
                clan = {
                    "uid": str(p6.get(1)),
                    "name": str(p6.get(2, "")),
                    "level": p6.get(4),
                    "members": p6.get(6),
                    "leader_name": str(p7.get(3, "")) if isinstance(p7, dict) else "",
                }

            return {
                "uid": str(p1.get(1)),
                "nickname": str(p1.get(3, "")),
                "region": str(p1.get(5, "")),
                "level": p1.get(6),
                "likes": p1.get(21),
                "bio": str(p9.get(9, "")) if isinstance(p9, dict) else "",
                "created_at": _fmt_ts(p1.get(44)),
                "last_login": _fmt_ts(p1.get(24)),
                "clan": clan,
            }

    async def send_friend_request(self, account_id: int, target_uid: int) -> str:
        if settings.demo_mode:
            return f"Demo: Friend request sent to {target_uid}"

        async with httpx.AsyncClient(verify=False, timeout=20.0) as client:
            sess = await self._get_or_create_session(client, account_id)
            base_url = sess["base_url"]
            headers = {
                "Host": base_url.split("://", 1)[1].split("/", 1)[0],
                "User-Agent": FF_USER_AGENT,
                "Accept": "*/*",
                "Accept-Encoding": "deflate, gzip",
                "X-GA-SV": str(int(time.time())),
                "Authorization": f"Bearer {sess['token']}",
                "X-GA": "v1 1",
                "ReleaseVersion": settings.ff_release_version,
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Unity-Version": "2018.4.12f1",
            }
            raw_proto = _wire_field(1, int(sess["account_uid"])) + _wire_field(2, int(target_uid))
            enc_body = AES.new(AES_LOGIN_KEY, AES.MODE_CBC, AES_LOGIN_IV).encrypt(pad(raw_proto, AES.block_size))
            resp = await client.post(f"{base_url}/RequestAddingFriend", data=enc_body, headers=headers)
            if resp.status_code == 200:
                return f"Friend request sent to {target_uid}"
            raise RuntimeError(f"Friend request failed ({resp.status_code}): {resp.text.strip()[:120]}")

    def _update_account_state(
        self,
        account_id: int,
        state: str,
        error: str | None = None,
        account_uid: str | None = None,
        account_name: str | None = None,
        region: str | None = None,
        connected: bool = False,
    ) -> None:
        db = SessionLocal()
        try:
            acc = db.query(GuestAccount).filter(GuestAccount.id == account_id).first()
            if not acc:
                return
            acc.connection_state = state
            acc.last_error = error
            if account_uid:
                acc.account_uid = account_uid
            if account_name:
                acc.account_name = account_name
            if region:
                acc.region = region
            if connected:
                acc.last_connected_at = datetime.now(timezone.utc)
            db.commit()
        finally:
            db.close()

    def _load_cached_session(self, account_id: int) -> dict[str, Any] | None:
        db = SessionLocal()
        try:
            acc = db.query(GuestAccount).filter(GuestAccount.id == account_id).first()
            if not acc or not acc.session_token or not acc.session_url or not acc.online_ip_port:
                return None
            if not acc.session_key_b64 or not acc.session_iv_b64 or not acc.account_uid:
                return None
            now = datetime.now(timezone.utc)
            if acc.session_expires_at:
                exp = acc.session_expires_at
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                if exp <= now + timedelta(minutes=5):
                    return None
            return {
                "account_uid": int(acc.account_uid),
                "account_name": acc.account_name,
                "region": acc.region,
                "token": acc.session_token,
                "base_url": acc.session_url.rstrip("/"),
                "key": base64.b64decode(acc.session_key_b64),
                "iv": base64.b64decode(acc.session_iv_b64),
                "timestamp": int(acc.session_timestamp or 0),
                "online_ip_port": acc.online_ip_port,
            }
        finally:
            db.close()

    def _save_cached_session(
        self,
        account_id: int,
        account_uid: int,
        account_name: str,
        region: str,
        token: str,
        base_url: str,
        key: bytes,
        iv: bytes,
        timestamp: int,
        online_ip_port: str,
    ) -> None:
        db = SessionLocal()
        try:
            acc = db.query(GuestAccount).filter(GuestAccount.id == account_id).first()
            if not acc:
                return
            acc.account_uid = str(account_uid)
            acc.account_name = account_name
            acc.region = region
            acc.session_token = token
            acc.session_url = base_url.rstrip("/")
            acc.session_key_b64 = base64.b64encode(key).decode("ascii")
            acc.session_iv_b64 = base64.b64encode(iv).decode("ascii")
            acc.session_timestamp = int(timestamp)
            acc.online_ip_port = online_ip_port
            acc.session_expires_at = _extract_jwt_expiry(token)
            db.commit()
        finally:
            db.close()

    def _clear_cached_session(self, account_id: int) -> None:
        db = SessionLocal()
        try:
            acc = db.query(GuestAccount).filter(GuestAccount.id == account_id).first()
            if not acc:
                return
            acc.session_token = None
            acc.session_expires_at = None
            db.commit()
        finally:
            db.close()

    def _upsert_friends(self, account_id: int, friends: list[tuple[str, str]]) -> None:
        db = SessionLocal()
        try:
            existing = {
                f.friend_uid: f
                for f in db.query(FriendStatus).filter(FriendStatus.account_id == account_id).all()
            }
            for f_uid, f_name in friends:
                if f_uid in existing:
                    if f_name:
                        existing[f_uid].friend_name = f_name
                else:
                    db.add(
                        FriendStatus(
                            account_id=account_id,
                            friend_uid=f_uid,
                            friend_name=f_name or f"Player {f_uid}",
                            status_code="offline",
                            status_label="Offline",
                        )
                    )
            db.commit()
        finally:
            db.close()

    def _update_friend_status(self, account_id: int, parsed: dict[str, Any]) -> None:
        db = SessionLocal()
        try:
            f = (
                db.query(FriendStatus)
                .filter(
                    FriendStatus.account_id == account_id,
                    FriendStatus.friend_uid == parsed["friend_uid"],
                )
                .first()
            )
            if f:
                f.status_code = parsed["status_code"]
                f.status_label = parsed["status_label"]
                f.activity_detail = parsed["activity_detail"]
                f.room_id = parsed["room_id"]
                f.leader_uid = parsed["leader_uid"]
                f.raw_state = parsed["raw_state"]
                if parsed["status_code"] != "offline":
                    f.last_seen_at = datetime.now(timezone.utc)

            tracked = db.query(TrackedUid).filter(TrackedUid.uid == parsed["friend_uid"]).first()
            if tracked:
                tracked.status_code = parsed["status_code"]
                tracked.status_label = parsed["status_label"]
                tracked.activity_detail = parsed["activity_detail"]
                tracked.room_id = parsed["room_id"]
                tracked.leader_uid = parsed["leader_uid"]
                if parsed["status_code"] != "offline":
                    tracked.last_seen_at = datetime.now(timezone.utc)
            db.commit()
        finally:
            db.close()

    def _get_tracked_uids(self) -> list[str]:
        db = SessionLocal()
        try:
            return [t.uid for t in db.query(TrackedUid).all()]
        finally:
            db.close()

    async def _run_demo_loop(self, account_id: int, guest_uid: str) -> None:
        self._update_account_state(
            account_id,
            state="online",
            error=None,
            account_uid=guest_uid,
            account_name="DemoBot_FF",
            region="IND",
            connected=True,
        )
        demo_friends = [
            ("2849103842", "SK_SABIR_BOSS"),
            ("3910482711", "RAISTAR_YT"),
            ("4928173645", "GYAN_GAMING"),
            ("5819203847", "TOTAL_GAMING"),
            ("6728193044", "NOBRU_FF"),
            ("7839201948", "BADGE_99"),
        ]
        self._upsert_friends(account_id, demo_friends)

        states = [
            ("in_match", "In Match", "BR Ranked - Bermuda", None, None),
            ("in_squad", "In Squad", "Team Leader: 2849103842", None, "2849103842"),
            ("online", "Online (Lobby)", "Solo in lobby", None, None),
            ("in_room", "In Custom Room", "Room #884210", "884210", None),
            ("in_match", "In Match", "Clash Squad Ranked", None, None),
            ("offline", "Offline", "Offline", None, None),
        ]
        while not self._stop_event.is_set():
            all_uids = [f_uid for f_uid, _ in demo_friends] + self._get_tracked_uids()
            for idx, f_uid in enumerate(dict.fromkeys(all_uids)):
                st = states[(idx + random.randint(0, 2)) % len(states)]
                self._update_friend_status(
                    account_id,
                    {
                        "friend_uid": f_uid,
                        "status_code": st[0],
                        "status_label": st[1],
                        "activity_detail": st[2],
                        "room_id": st[3],
                        "leader_uid": st[4],
                        "raw_state": json.dumps({"demo": True, "state": st[0]}),
                    },
                )
            self._refresh_event.clear()
            try:
                await asyncio.wait_for(self._refresh_event.wait(), timeout=settings.poll_interval_seconds)
            except asyncio.TimeoutError:
                pass

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            db = SessionLocal()
            try:
                acc = db.query(GuestAccount).filter(GuestAccount.is_active == True).first()  # noqa: E712
                if not acc:
                    await asyncio.sleep(2)
                    continue
                account_id = acc.id
                guest_uid = acc.guest_uid
                guest_pw = acc.guest_password
            finally:
                db.close()

            if settings.demo_mode:
                await self._run_demo_loop(account_id, guest_uid)
                continue

            try:
                await self._connect_and_poll(account_id, guest_uid, guest_pw)
            except asyncio.CancelledError:
                raise
            except FatalAccountError as exc:
                logger.warning("Account %s blocked: %s", guest_uid, exc)
                self._update_account_state(account_id, state="error", error=str(exc))
                # Wait for user to switch account or manually refresh instead of hammering Garena
                await self._refresh_event.wait()
                self._refresh_event.clear()
                continue
            except Exception as exc:
                logger.exception("Connection loop error for account %s", guest_uid)
                self._update_account_state(account_id, state="error", error=str(exc))

            # Backoff before retry unless cancelled
            try:
                await asyncio.wait_for(self._refresh_event.wait(), timeout=15)
                self._refresh_event.clear()
            except asyncio.TimeoutError:
                pass

    async def _fresh_login(self, client: httpx.AsyncClient, account_id: int, guest_uid: str, guest_pw: str) -> dict[str, Any]:
        # 0. Discover live version/server info (fallback to configured defaults)
        client_version = settings.ff_client_version
        release_version = settings.ff_release_version
        client_version_code = settings.ff_client_version_code
        major_login_url = settings.ff_login_url
        try:
            vr = await client.get(
                "https://version.ggwhitehawk.com/live/ver.php",
                params={
                    "version": "1.135.4",
                    "lang": "en",
                    "device": "android",
                    "channel": "3rd_party",
                    "appstore": "thirdparty",
                    "region": "DEFAULT",
                    "release_version": settings.ff_release_version,
                    "whitelist_version": "1.8.1",
                    "whitelist_sp_version": "1.0.0",
                    "device_name": "vivo V2238",
                    "device_CPU": "ARM64 FP ASIMD AES",
                    "device_GPU": "Mali-G610",
                    "device_mem": "5460",
                },
                headers={
                    "Host": "version.ggwhitehawk.com",
                    "User-Agent": FF_USER_AGENT,
                    "X-GA-SV": str(int(time.time())),
                    "X-Unity-Version": "2018.4.12f1",
                },
            )
            if vr.status_code == 200:
                vinfo = vr.json()
                client_version = str(vinfo.get("remote_version") or client_version)
                release_version = str(vinfo.get("latest_release_version") or release_version)
                client_version_code = str(
                    vinfo.get("client_version_code") or vinfo.get("version_code") or client_version_code
                )
                if vinfo.get("server_url"):
                    major_login_url = f"{str(vinfo['server_url']).rstrip('/')}/MajorLogin"
        except Exception:
            pass

        # 1. Guest OAuth token grant
        tok_resp = await client.post(
            "https://100067.connect.garena.com/oauth/guest/token/grant",
            headers={
                "Host": "100067.connect.garena.com",
                "User-Agent": _random_msdk_ua(),
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "uid": guest_uid,
                "password": guest_pw,
                "response_type": "token",
                "client_type": "2",
                "client_secret": GARENA_CLIENT_SECRET,
                "client_id": "100067",
            },
        )
        if tok_resp.status_code != 200:
            raise RuntimeError(f"Guest OAuth failed ({tok_resp.status_code}): {tok_resp.text[:120]}")

        tok_json = tok_resp.json()
        open_id = tok_json.get("open_id")
        access_token = tok_json.get("access_token")
        if not open_id or not access_token:
            raise RuntimeError(f"Invalid guest credentials or missing token: {tok_json}")

        # 2. MajorLogin
        login_payload = _build_major_login_payload(
            open_id, access_token, client_version, client_version_code
        )
        login_host = major_login_url.split("://", 1)[1].split("/", 1)[0]
        ff_headers = {
            "Host": login_host,
            "User-Agent": FF_USER_AGENT,
            "Accept": "*/*",
            "Accept-Encoding": "deflate, gzip",
            "X-GA-SV": str(int(time.time())),
            "Authorization": "Bearer",
            "X-GA": "v1 1",
            "ReleaseVersion": release_version,
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Unity-Version": "2018.4.12f1",
        }
        ml_resp = await client.post(major_login_url, data=login_payload, headers=ff_headers)
        if ml_resp.status_code != 200:
            body_preview = ml_resp.text.strip()[:120]
            raise RuntimeError(
                f"MajorLogin failed ({ml_resp.status_code}): {body_preview} "
                f"(ReleaseVersion={release_version} / ClientVersion={client_version})"
            )

        ml_res = _parse_major_login_response(ml_resp.content)

        # 3. GetLoginData
        base_url = ml_res.url.rstrip("/")
        ff_headers["Host"] = base_url.split("://", 1)[1].split("/", 1)[0]
        ff_headers["Authorization"] = f"Bearer {ml_res.token}"
        ld_resp = await client.post(f"{base_url}/GetLoginData", data=login_payload, headers=ff_headers)
        if ld_resp.status_code != 200:
            raise RuntimeError(f"GetLoginData failed ({ld_resp.status_code})")

        ld = PorTs_pb2.GetLoginData()
        ld.ParseFromString(ld_resp.content)

        self._save_cached_session(
            account_id=account_id,
            account_uid=int(ml_res.account_uid),
            account_name=ld.AccountName,
            region=ml_res.region,
            token=ml_res.token,
            base_url=base_url,
            key=ml_res.key,
            iv=ml_res.iv,
            timestamp=int(ml_res.timestamp),
            online_ip_port=ld.Online_IP_Port,
        )
        return {
            "account_uid": int(ml_res.account_uid),
            "account_name": ld.AccountName,
            "region": ml_res.region,
            "token": ml_res.token,
            "base_url": base_url,
            "key": ml_res.key,
            "iv": ml_res.iv,
            "timestamp": int(ml_res.timestamp),
            "online_ip_port": ld.Online_IP_Port,
        }

    async def _connect_and_poll(self, account_id: int, guest_uid: str, guest_pw: str) -> None:
        self._update_account_state(account_id, state="connecting", error=None)

        async with httpx.AsyncClient(verify=False, timeout=20.0) as client:
            sess = self._load_cached_session(account_id)
            used_cache = sess is not None
            if sess is None:
                sess = await self._fresh_login(client, account_id, guest_uid, guest_pw)

            base_url = sess["base_url"]
            ff_headers = {
                "Host": base_url.split("://", 1)[1].split("/", 1)[0],
                "User-Agent": FF_USER_AGENT,
                "Accept": "*/*",
                "Accept-Encoding": "deflate, gzip",
                "X-GA-SV": str(int(time.time())),
                "Authorization": f"Bearer {sess['token']}",
                "X-GA": "v1 1",
                "ReleaseVersion": settings.ff_release_version,
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Unity-Version": "2018.4.12f1",
            }

            # 4. Fetch friend list (GetFriend requires AES-padded empty payload)
            empty_enc = AES.new(AES_LOGIN_KEY, AES.MODE_CBC, AES_LOGIN_IV).encrypt(pad(b"", AES.block_size))
            fr_resp = await client.post(f"{base_url}/GetFriend", data=empty_enc, headers=ff_headers)
            if fr_resp.status_code in (401, 403) and used_cache:
                self._clear_cached_session(account_id)
                sess = await self._fresh_login(client, account_id, guest_uid, guest_pw)
                base_url = sess["base_url"]
                ff_headers["Host"] = base_url.split("://", 1)[1].split("/", 1)[0]
                ff_headers["Authorization"] = f"Bearer {sess['token']}"
                fr_resp = await client.post(f"{base_url}/GetFriend", data=empty_enc, headers=ff_headers)

            self._update_account_state(
                account_id,
                state="online",
                error=None,
                account_uid=str(sess["account_uid"]),
                account_name=sess["account_name"],
                region=sess["region"],
                connected=True,
            )

            friends_list: list[tuple[str, str]] = []
            if fr_resp.status_code == 200 and fr_resp.content:
                friends_proto = Fo_pb2.Friends()
                friends_proto.ParseFromString(fr_resp.content)
                friends_list = [(str(fr.ID), fr.Name) for fr in friends_proto.field_1]
                self._upsert_friends(account_id, friends_list)

        # 5. Open TCP Online socket and poll friend statuses
        online_ip, online_port = sess["online_ip_port"].split(":")
        region = sess.get("region")
        suffix = _region_pkt_suffix(region)
        reader, writer = await asyncio.open_connection(online_ip, int(online_port))
        try:
            auth_pkt = build_tcp_auth_packet(
                sess["account_uid"], sess["token"], sess["timestamp"], sess["key"], sess["iv"], region
            )
            writer.write(auth_pkt)
            await writer.drain()

            async def _read_loop():
                buf = bytearray()
                while not self._stop_event.is_set():
                    chunk = await reader.read(9999)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    pos = 0
                    while True:
                        idx = buf.find(b"\x0f\x00\x00", pos)
                        if idx == -1 or idx + 5 > len(buf):
                            break
                        pkt_len = int.from_bytes(buf[idx + 2 : idx + 5], "big")
                        if 10 <= pkt_len <= 8192 and idx + 5 + pkt_len <= len(buf) and buf[idx + 5 : idx + 6] == b"\x08":
                            body = bytes(buf[idx + 5 : idx + 5 + pkt_len])
                            try:
                                parsed = interpret_status_packet(body)
                                if parsed:
                                    self._update_friend_status(account_id, parsed)
                            except Exception:
                                pass
                            pos = idx + 5 + pkt_len
                        else:
                            pos = idx + 1
                    if pos > 0:
                        del buf[:pos]
                    elif len(buf) > 65536:
                        del buf[:-16]

            read_task = asyncio.create_task(_read_loop())
            await asyncio.sleep(1.0)
            try:
                while not self._stop_event.is_set() and not read_task.done():
                    poll_uids = list(
                        dict.fromkeys(
                            [f_uid for f_uid, _ in friends_list if f_uid != str(sess["account_uid"])]
                            + self._get_tracked_uids()
                        )
                    )
                    writer.write(bytes.fromhex(f"02{suffix}"))
                    await writer.drain()
                    for f_uid in poll_uids:
                        pkt = build_status_query_packet(int(f_uid), sess["key"], sess["iv"], region)
                        writer.write(pkt)
                        await writer.drain()
                        await asyncio.sleep(0.08)

                    # Give server a moment to reply, then clear any stuck "Checking..." state
                    await asyncio.sleep(1.5)
                    db = SessionLocal()
                    try:
                        stuck = db.query(TrackedUid).filter(TrackedUid.status_label == "Checking...").all()
                        if stuck:
                            for row in stuck:
                                row.status_code = "offline"
                                row.status_label = "Offline"
                                row.activity_detail = "Offline"
                            db.commit()
                    finally:
                        db.close()

                    self._refresh_event.clear()
                    try:
                        await asyncio.wait_for(
                            self._refresh_event.wait(), timeout=settings.poll_interval_seconds
                        )
                    except asyncio.TimeoutError:
                        pass
            finally:
                read_task.cancel()
                try:
                    await read_task
                except asyncio.CancelledError:
                    pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass


connection_manager = AccountConnectionManager()
