---

### `spoofer.py`

```python
#!/usr/bin/env python3
"""
discord badge spoofer — vanta rebuild.

per-badge custom targets: game hours, games played, streaming hours.
posts launch_game / running_game_heartbeat / media_session / video_stream events
to /api/v9/science, the same endpoint the real client uses.

stdlib only. python 3.10+.

breaks discord tos. your account, your problem.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import random
import re
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
import zlib
import urllib.error
import urllib.request
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Iterator, Sequence

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ImportError:  # pragma: no cover
    tk = None
    ttk = None
    messagebox = None
    filedialog = None

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
GAMES_FILE = DATA_DIR / "games.json"
STATE_FILE = ROOT / "science_state.json"
CUSTOM_HOURS_FILE = ROOT / "custom_hours.json"

API = "https://discord.com/api/v9"
ME_URL = f"{API}/users/@me?with_analytics_token=true"
ME_PLAIN = f"{API}/users/@me"
BADGES_URL = f"{API}/users/@me/badges"
STATS_URL = f"{API}/users/@me/activities/statistics/applications"
SCIENCE_URL = f"{API}/science"
PROPERTIES_URL = "https://cordapi.dolfi.es/api/v2/properties/windows"
GAMES_CDN_URL = "https://cdn.discordapp.com/detectables/games.json"
CDN = "https://cdn.discordapp.com"

GATEWAY_HOST = "gateway.discord.gg"
GATEWAY_PATH = "/?v=9&encoding=json&compress=zlib-stream"
ZLIB_SUFFIX = b"\x00\x00\xff\xff"

BATCH_SIZE = 5
BATCH_DELAY = 1.0
AUTH_MAX_AGE = 12 * 3600
PROPS_CACHE_TTL = 3600
RETRY_429_WAIT = 5.0
DEBUG = False

STREAM_HEARTBEAT_MS = 60_000
STREAM_BACKDATE_CHUNK_MS = 10 * 60_000

CLIENT_VERSION = "1.0.9253"
CLIENT_BUILD_NUMBER = 594031
NATIVE_BUILD_NUMBER = 88414
OS_VERSION = "10.0.26200"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) discord/1.0.9253 Chrome/148.0.7778.280 "
    "Electron/42.7.1 Safari/537.36"
)

YAN_IDLE = ["je t'attends, senpai ♥", "tu es revenu… ♥", "ne me laisse pas seule"]
YAN_RUN = ["je travaille pour toi ♥", "regarde-moi, pas ailleurs", "je remplis tout, pour toi"]
YAN_DONE = ["c'est fait. tu es à moi ♥", "tout t'appartient ♥", "encore ? je peux continuer ♥"]

DISCORD_DIRS = ("discord", "discordptb", "discordcanary", "discorddevelopment", "Lightcord")
_TOKEN_RE = re.compile(rb"(mfa\.[A-Za-z0-9_-]{70,110}|[A-Za-z0-9_-]{23,28}\.[A-Za-z0-9_-]{6,7}\.[A-Za-z0-9_-]{27,120})")
_ENC_RE = re.compile(rb"enc:([A-Za-z0-9+/]{20,}={0,2})")

NITRO = {1: "nitro classic", 2: "nitro", 3: "nitro basic"}

# key -> (id, label, unit, [(seuil, nom de palier)])
ACTIVITY = {
    "game_time": ("orb-time", "temps de jeu", "h", [
        (1, "Casual"), (5, "Curious"), (20, "Keen"), (75, "Dedicated"),
        (150, "Committed"), (300, "Serious"), (500, "Devoted"),
        (1000, "Ironclad"), (2000, "Unshakable"), (5000, "Eternal")]),
    "variety": ("orb-variety", "variété", "jeux", [
        (2, "Dabbler"), (5, "Explorer"), (10, "Collector"), (20, "Enthusiast"),
        (35, "Connoisseur"), (50, "Devotee"), (65, "Archivist"),
        (80, "Curator"), (90, "Virtuoso"), (100, "Universalist")]),
    "streaming": ("orb-streaming", "stream", "h", [
        (1, "Newcomer"), (5, "Fledgling"), (20, "Breakout"), (75, "Standout"),
        (150, "Trendsetter"), (300, "Headliner"), (500, "Superstar"),
        (1000, "Sensation"), (2000, "Visionary"), (5000, "Phenomenon")]),
}
THRESHOLDS = {k: [t for t, _ in v[3]] for k, v in ACTIVITY.items()}
TIER_NAME = {k: {t: n for t, n in v[3]} for k, v in ACTIVITY.items()}
BY_ID = {v[0]: k for k, v in ACTIVITY.items()}
BADGE_ICON = {"game_time": "208e1bb66e311286cae364bc6f19277a",
              "variety": "68af20428336f8c018bab39206644d60",
              "streaming": "852c0e2f5d2d73e75b1eabb286417acf"}

# public_flags -> (id, libellé, glyphe)
FLAGS = {
    1: ("staff", "Discord Staff", "⚙"), 2: ("partner", "Partenaire", "✦"),
    4: ("hypesquad", "HypeSquad Events", "♬"), 8: ("bughunter_1", "Bug Hunter", "✦"),
    64: ("bravery", "Bravery", "◆"), 128: ("brilliance", "Brilliance", "◇"),
    256: ("balance", "Balance", "○"), 512: ("early", "Early Supporter", "✿"),
    16384: ("bughunter_2", "Bug Hunter Or", "✧"), 65536: ("verified_bot", "Bot vérifié", "✓"),
    131072: ("dev", "Développeur vérifié", "⌘"), 262144: ("mod", "Modérateur certifié", "✚"),
    4194304: ("active_dev", "Active Developer", "▶"),
}
FLAG_BY_ID = {fid: (label, glyph) for fid, label, glyph in FLAGS.values()}

_STAT_UNITS = {"total_duration": 1, "duration": 1, "total_ms": 1,
               "total_seconds": 1000, "seconds": 1000,
               "minutes": 60_000, "hours": 3_600_000}

CLOSE_FATAL = {4004: "token refusé", 4010: "shard invalide", 4011: "sharding requis",
               4012: "version d'api invalide", 4013: "intents invalides",
               4014: "intents non autorisés"}
CLOSE_REIDENTIFY = {4007, 4009}


def _user_id_from_token(token: str) -> str:
    try:
        first = token.split(".", 1)[0]
        pad = "=" * (-len(first) % 4)
        return base64.b64decode(first + pad).decode("utf-8")
    except Exception:
        return ""


def _snowflake_date(user_id: str) -> str:
    try:
        ms = (int(user_id) >> 22) + 1420070400000
        return time.strftime("%d/%m/%Y", time.gmtime(ms / 1000))
    except Exception:
        return "?"


# ── gateway ──────────────────────────────────────────────────────────────

class Fatal(Exception):
    pass


class Gateway(threading.Thread):
    """real client-shaped gateway: zlib-stream inflate, resume, ack watchdog."""

    def __init__(self, token: str, on_state, on_ready, on_presence) -> None:
        super().__init__(daemon=True)
        self.token = token
        self.on_state = on_state
        self.on_ready = on_ready
        self.on_presence = on_presence
        self.stop_flag = threading.Event()
        self.sock = None
        self.buf = b""
        self.zbuf = b""
        self.zlib = zlib.decompressobj()
        self.seq = None
        self.session_id = None
        self.resume_url = GATEWAY_HOST + GATEWAY_PATH
        self.user_id = None
        self.acked = True
        self.ready = False

    def stop(self) -> None:
        self.stop_flag.set()
        try:
            if self.sock is not None:
                self.sock.close()
        except Exception:
            pass

    # -- transport --

    def run(self) -> None:
        attempt = 0
        while not self.stop_flag.is_set():
            try:
                self.on_state("connecting", None)
                self._connect(self.resume_url)
                attempt = 0
                self._loop()
            except Fatal as exc:
                self.on_state("dead", str(exc))
                return
            except Exception as exc:
                if DEBUG:
                    print(f"gateway: {exc!r}")
            finally:
                try:
                    if self.sock is not None:
                        self.sock.close()
                except Exception:
                    pass
                self.sock = None
                self.buf = b""
                self.zbuf = b""
                self.zlib = zlib.decompressobj()
                self.acked = True
            if self.stop_flag.is_set():
                break
            delay = min(2 ** min(attempt, 5), 30) + random.uniform(0, 1.5)
            self.on_state("reconnecting", f"{delay:.0f}s")
            if self.stop_flag.wait(delay):
                break
            attempt += 1
        self.on_state("offline", None)

    def _connect(self, target: str) -> None:
        if target.startswith("wss://"):
            parsed = urllib.parse.urlsplit(target)
            host = parsed.netloc
            path = parsed.path + ("?" + parsed.query if parsed.query else "")
        else:
            host, _, path = target.partition("/")
            path = "/" + path
        if "compress=" not in path:
            path += ("&" if "?" in path else "?") + "compress=zlib-stream"
        ctx = ssl.create_default_context()
        raw = socket.create_connection((host, 443), timeout=30)
        self.sock = ctx.wrap_socket(raw, server_hostname=host)
        self.sock.settimeout(75)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            f"User-Agent: {USER_AGENT}\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise OSError("handshake closed")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise OSError("handshake refused")

    def _recv_exact(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise OSError("socket closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _recv_frame(self) -> tuple[int, bytes]:
        payload = b""
        opcode = 0
        while True:
            b1, b2 = self._recv_exact(2)
            fin = b1 & 0x80
            opcode = b1 & 0x0F
            masked = b2 & 0x80
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            data = self._recv_exact(length) if length else b""
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            payload += data
            if fin:
                return opcode, payload

    def _send(self, data: bytes, opcode: int = 1) -> None:
        if self.sock is None:
            raise OSError("not connected")
        header = bytes([0x80 | opcode])
        n = len(data)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        header += mask
        self.sock.sendall(header + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _send_json(self, payload: dict) -> None:
        self._send(json.dumps(payload).encode("utf-8"))

    # -- protocol --

    def _heartbeat_once(self) -> None:
        self._send_json({"op": 1, "d": self.seq})

    def _heartbeat_loop(self, interval: float) -> None:
        time.sleep(interval * random.uniform(0.1, 0.9))
        while not self.stop_flag.is_set():
            if not self.acked:
                try:
                    if self.sock is not None:
                        self.sock.close()
                except Exception:
                    pass
                return
            self.acked = False
            try:
                self._heartbeat_once()
            except Exception:
                return
            if self.stop_flag.wait(interval):
                return

    def _identify(self) -> None:
        self._send_json({
            "op": 2,
            "d": {
                "token": self.token,
                "capabilities": 125,
                "properties": {
                    "os": "Windows",
                    "browser": "Discord Client",
                    "device": "",
                    "system_locale": "en-GB",
                    "browser_user_agent": USER_AGENT,
                    "browser_version": "42.7.1",
                    "os_version": OS_VERSION,
                    "os_arch": "x64",
                    "app_arch": "x64",
                    "release_channel": "stable",
                    "client_build_number": CLIENT_BUILD_NUMBER,
                    "native_build_number": NATIVE_BUILD_NUMBER,
                    "client_version": CLIENT_VERSION,
                    "client_event_source": None,
                },
                "compress": False,
                "client_state": {"guild_versions": {}},
                "intents": 257,
                "presence": {"status": "online", "since": 0,
                             "activities": [], "afk": False},
            },
        })

    def _resume(self) -> None:
        self._send_json({"op": 6, "d": {"token": self.token,
                                        "session_id": self.session_id,
                                        "seq": self.seq}})

    def _emit_presence(self, presence: dict) -> None:
        status = presence.get("status") or "online"
        custom = None
        activity = None
        for act in presence.get("activities") or []:
            kind = act.get("type")
            if kind == 4:
                custom = act.get("state") or (act.get("emoji") or {}).get("name")
            elif kind in (0, 1, 2, 3, 5):
                activity = act.get("name")
        self.on_presence(status, custom, activity)

    def _dispatch(self, name: str, data) -> None:
        if name == "READY":
            user = data.get("user") or {}
            self.user_id = user.get("id")
            self.session_id = data.get("session_id")
            resume_url = data.get("resume_gateway_url")
            if resume_url:
                self.resume_url = resume_url.rstrip("/") + GATEWAY_PATH
            self.ready = True
            self.on_state("ready", None)
            if user:
                self.on_ready(user)
            found = False
            for presence in data.get("presences") or []:
                if (presence.get("user") or {}).get("id") == self.user_id:
                    found = True
                    self._emit_presence(presence)
            if not found:
                self.on_presence("online", None, None)
        elif name == "RESUMED":
            self.ready = True
            self.on_state("ready", None)
        elif name == "SESSIONS_REPLACE" and isinstance(data, list):
            usable = [s for s in data if s.get("status") not in (None, "offline")]
            if usable:
                self._emit_presence(usable[0])
            elif data:
                self._emit_presence({**data[0], "status": "online"})
            else:
                self.on_presence("online", None, None)
        elif name == "PRESENCE_UPDATE":
            if (data.get("user") or {}).get("id") == self.user_id:
                self._emit_presence(data)

    def _loop(self) -> None:
        while not self.stop_flag.is_set():
            opcode, data = self._recv_frame()
            if opcode == 8:
                code = struct.unpack(">H", data[:2])[0] if len(data) >= 2 else 1000
                if code in CLOSE_FATAL:
                    raise Fatal(CLOSE_FATAL[code])
                if code in CLOSE_REIDENTIFY:
                    self.session_id = None
                    self.seq = None
                raise OSError(f"close {code}")
            if opcode == 9:
                self._send(data, 10)
                continue
            if opcode not in (1, 2) or not data:
                continue
            if opcode == 2:
                self.zbuf += data
                if not self.zbuf.endswith(ZLIB_SUFFIX):
                    continue
                try:
                    raw = self.zlib.decompress(self.zbuf)
                except zlib.error:
                    self.zlib = zlib.decompressobj()
                    self.zbuf = b""
                    continue
                self.zbuf = b""
            else:
                raw = data
            msg = json.loads(raw)
            if msg.get("s") is not None:
                self.seq = msg["s"]
            op = msg.get("op")
            if op == 10:
                threading.Thread(
                    target=self._heartbeat_loop,
                    args=(msg["d"]["heartbeat_interval"] / 1000.0,),
                    daemon=True,
                ).start()
                if self.session_id and self.seq is not None:
                    self.on_state("resuming", None)
                    self._resume()
                else:
                    self._identify()
            elif op == 11:
                self.acked = True
            elif op == 1:
                self._heartbeat_once()
            elif op == 7:
                raise OSError("reconnect requested")
            elif op == 9:
                if not msg.get("d"):
                    self.session_id = None
                    self.seq = None
                raise OSError("invalid session")
            elif op == 0:
                self._dispatch(msg.get("t"), msg.get("d"))


# ── token grab (windows) ─────────────────────────────────────────────────

def _leveldb_dirs() -> list[Path]:
    out: list[Path] = []
    for base in (os.environ.get("APPDATA", ""), os.environ.get("LOCALAPPDATA", "")):
        if not base:
            continue
        for name in DISCORD_DIRS:
            p = Path(base) / name / "Local Storage" / "leveldb"
            if p.is_dir():
                out.append(p)
    return out


def _dpapi_decrypt(data: bytes) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _get_json(url: str, token: str, super_props: str = ""):
    if not token:
        return None
    headers = {"authorization": token, "user-agent": USER_AGENT,
               "accept": "*/*", "x-discord-locale": "en-GB"}
    if super_props:
        headers["x-super-properties"] = super_props
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _validate_token(token: str) -> dict | None:
    return _get_json(ME_PLAIN, token)


def grab_token() -> tuple[str, dict]:
    if os.name != "nt":
        raise RuntimeError("windows only")
    dirs = _leveldb_dirs()
    if not dirs:
        raise RuntimeError("aucune installation Discord trouvée — lance Discord une fois, connecté")

    found: list[str] = []
    seen: set[str] = set()

    def add(raw: bytes) -> None:
        for m in _TOKEN_RE.finditer(raw):
            tok = m.group(1).decode("ascii", "ignore")
            if tok and tok not in seen:
                seen.add(tok)
                found.append(tok)

    for d in dirs:
        try:
            entries = list(d.iterdir())
        except OSError:
            continue
        for f in entries:
            if f.suffix.lower() not in (".ldb", ".log", ".sst"):
                continue
            try:
                raw = f.read_bytes()
            except OSError:
                continue
            add(raw)
            for m in _ENC_RE.finditer(raw):
                try:
                    add(_dpapi_decrypt(base64.b64decode(m.group(1))))
                except Exception:
                    continue

    if not found:
        raise RuntimeError("aucun token trouvé — connecte-toi dans Discord, puis relance")
    for tok in found[:12]:
        user = _validate_token(tok)
        if user:
            return tok, user
    raise RuntimeError(f"{len(found)} candidat(s), aucun valide (session expirée ?)")


def _fetch_image(url: str) -> bytes | None:
    try:
        req = urllib.request.Request(url, headers={"user-agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.read()
    except Exception:
        return None


# ── profil & progression ─────────────────────────────────────────────────

def fetch_profile(token: str, uid: str, super_props: str = "", guild_id: str = "") -> dict | None:
    query = "?with_mutual_guilds=true&with_mutual_friends_count=true"
    if guild_id:
        query += f"&guild_id={guild_id}"
    return _get_json(f"{API}/users/{uid}/profile{query}", token, super_props)


def _pick_list(data) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("badges", "items", "data", "stats", "applications"):
            if isinstance(data.get(key), list):
                return data[key]
        if data and all(isinstance(v, dict) for v in data.values()):
            return list(data.values())
    return []


def _badge_id(entry: dict) -> str:
    for key in ("id", "badge_id", "slug", "key"):
        val = entry.get(key)
        if isinstance(val, str) and val:
            return val
    return ""


def _badge_value(entry: dict) -> float | None:
    for key in ("progress", "current", "value", "count", "hours", "total"):
        val = entry.get(key)
        if isinstance(val, bool):
            continue
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, dict):
            for inner in ("current", "value", "progress", "total"):
                got = val.get(inner)
                if isinstance(got, (int, float)):
                    return float(got)
    return None


def fetch_badge_progress(token: str) -> dict:
    out: dict[str, dict] = {}
    for entry in _pick_list(_get_json(BADGES_URL, token)):
        if not isinstance(entry, dict):
            continue
        key = BY_ID.get(_badge_id(entry).lower())
        if key is None:
            continue
        tier = entry.get("tier")
        if not isinstance(tier, int):
            tier = entry.get("level") if isinstance(entry.get("level"), int) else None
        out[key] = {"tier": tier, "value": _badge_value(entry)}
    return out


def fetch_stats_fallback(token: str) -> dict:
    apps = [a for a in _pick_list(_get_json(STATS_URL, token)) if isinstance(a, dict)]
    total_ms = 0.0
    counted = 0
    for app in apps:
        for key, factor in _STAT_UNITS.items():
            val = app.get(key)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                total_ms += float(val) * factor
                counted += 1
                break
    return {"game_time": total_ms / 3_600_000 if counted else None,
            "variety": float(counted) if counted else None}


_FINGERPRINT_PS1 = r'''
param(
  [int]$ProcessId = 0,
  [string]$Path,
  [Parameter(Mandatory = $true)][string]$UserId,
  [Parameter(Mandatory = $true)][string]$OutFile
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;

public static class CertPubKeyHash {
  const uint X509_ASN_ENCODING = 0x00000001;
  const uint PKCS_7_ASN_ENCODING = 0x00010000;
  const uint CALG_SHA_256 = 0x0000800C;

  [StructLayout(LayoutKind.Sequential)] struct Blob { public uint cbData; public IntPtr pbData; }
  [StructLayout(LayoutKind.Sequential)] struct AlgId { public IntPtr pszObjId; public Blob Parameters; }
  [StructLayout(LayoutKind.Sequential)] struct BitBlob { public uint cbData; public IntPtr pbData; public uint cUnusedBits; }
  [StructLayout(LayoutKind.Sequential)] struct PubKeyInfo { public AlgId Algorithm; public BitBlob PublicKey; }
  [StructLayout(LayoutKind.Sequential)] struct FileTime { public uint Low; public uint High; }
  [StructLayout(LayoutKind.Sequential)]
  struct CertInfo {
    public uint Version; public Blob SerialNumber; public AlgId SignatureAlgorithm; public Blob Issuer;
    public FileTime NotBefore; public FileTime NotAfter; public Blob Subject;
    public PubKeyInfo SubjectPublicKeyInfo; public BitBlob IssuerUniqueId; public BitBlob SubjectUniqueId;
    public uint ExtensionCount; public IntPtr Extensions;
  }
  [StructLayout(LayoutKind.Sequential)]
  struct CertContext {
    public uint EncodingType; public IntPtr Encoded; public uint EncodedSize;
    public IntPtr CertInfo; public IntPtr Store;
  }

  [DllImport("crypt32.dll", SetLastError = true)]
  static extern bool CryptHashPublicKeyInfo(
    IntPtr provider, uint algid, uint flags, uint encoding, ref PubKeyInfo info, byte[] hash, ref uint hashSize);

  public static byte[] Hash(IntPtr certContext) {
    var ctx = Marshal.PtrToStructure<CertContext>(certContext);
    var info = Marshal.PtrToStructure<CertInfo>(ctx.CertInfo);
    var hash = new byte[32];
    uint hashSize = 32;
    if (!CryptHashPublicKeyInfo(IntPtr.Zero, CALG_SHA_256, 0, X509_ASN_ENCODING | PKCS_7_ASN_ENCODING, ref info.SubjectPublicKeyInfo, hash, ref hashSize) || hashSize != 32)
      throw new InvalidOperationException("CryptHashPublicKeyInfo failed");
    return hash;
  }
}
"@

if (!$Path) {
  if (!$ProcessId) { throw "Pass -Path <exe> or -ProcessId <pid>." }
  $Path = (Get-Process -Id $ProcessId).Path
}
if (!$Path) { throw "Could not resolve executable path." }

$fs = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete)
try {
  $fileSize = [UInt64]$fs.Length
  $readSize = [int][Math]::Min($fs.Length, 0x10000)
  $buf = [byte[]]::new($readSize)
  $read = $fs.Read($buf, 0, $readSize)
  if ($read -lt 0x40) { throw "File prefix is too small." }
  if ($read -ne $readSize) { [Array]::Resize([ref]$buf, $read) }
} finally {
  $fs.Dispose()
}

if ([BitConverter]::ToUInt16($buf, 0) -ne 0x5A4D) { throw "Not an MZ executable." }
$pe = [BitConverter]::ToInt32($buf, 0x3C)
if ($pe -lt 0 -or [BitConverter]::ToUInt32($buf, $pe) -ne 0x4550) { throw "Not a PE executable." }

$fh = $pe + 4
$sections = [BitConverter]::ToUInt16($buf, $fh + 2)
$timestamp = [BitConverter]::ToUInt32($buf, $fh + 4)
$optSize = [BitConverter]::ToUInt16($buf, $fh + 16)
$opt = $fh + 20
$isPe32Plus = [BitConverter]::ToUInt16($buf, $opt) -eq 0x20B
if (!$isPe32Plus) { throw "Discord only fingerprints PE32+." }
$sizeOfImage = [BitConverter]::ToUInt32($buf, $opt + 56)

$sectionTable = $opt + $optSize
$sha256 = [Security.Cryptography.SHA256]::Create()
$headerHash = $sha256.ComputeHash([byte[]]$buf[0..($sectionTable - 1)])
$sectionHash = $sha256.ComputeHash([byte[]]$buf[$sectionTable..($sectionTable + $sections * 40 - 1)])

$machineGuid = (Get-ItemProperty -Path "HKLM:\SOFTWARE\Microsoft\Cryptography" -Name MachineGuid).MachineGuid
$machineUserHash = $sha256.ComputeHash([Text.Encoding]::UTF8.GetBytes($machineGuid + $UserId))

$sig = Get-AuthenticodeSignature -LiteralPath $Path
$signed = $sig.Status -eq "Valid" -and $sig.SignerCertificate
if ($signed) {
  $name = $sig.SignerCertificate.GetNameInfo([Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false)
  $certHash = $sha256.ComputeHash([Text.Encoding]::UTF8.GetBytes($name) + [CertPubKeyHash]::Hash($sig.SignerCertificate.Handle))
} else {
  $certHash = [byte[]]::new(32)
}

$flags = 0
if ($signed) { $flags += 1 }
if ($isPe32Plus) { $flags += 2 }

$out = [byte[]](@(1, [byte]$flags) +
  [BitConverter]::GetBytes($fileSize) +
  [BitConverter]::GetBytes($timestamp) +
  [BitConverter]::GetBytes($sizeOfImage) +
  $headerHash + $machineUserHash + $sectionHash + $certHash)

$key = $sha256.ComputeHash([Text.Encoding]::UTF8.GetBytes($UserId + "https://discord.com/careers"))
for ($i = 1; $i -lt $out.Length; $i++) {
  $out[$i] = $out[$i] -bxor $key[($i - 1) -band 31]
}

[IO.File]::WriteAllText($OutFile, [Convert]::ToBase64String($out), [Text.Encoding]::ASCII)
'''


def generate_fingerprint(user_id: str, path: str = "", pid: int = 0) -> str:
    if os.name != "nt":
        raise RuntimeError("fingerprint generation is windows-only")
    tag = uuid.uuid4().hex
    tmp = Path(tempfile.gettempdir())
    script = tmp / f"disc_fp_{tag}.ps1"
    outfile = tmp / f"disc_fp_{tag}.b64"
    script.write_text(_FINGERPRINT_PS1, encoding="utf-8-sig")
    try:
        args = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", str(script), "-UserId", user_id, "-OutFile", str(outfile)]
        args += (["-ProcessId", str(pid)] if pid else ["-Path", path])
        result = subprocess.run(args, capture_output=True, text=True, timeout=90,
                                encoding="utf-8", errors="replace")
        if result.returncode != 0:
            msg = " ".join((result.stderr or result.stdout or "").split())
            raise RuntimeError(msg[-300:] or f"powershell exit {result.returncode}")
        if not outfile.exists():
            raise RuntimeError("generator produced no output")
        fp = outfile.read_text(encoding="ascii", errors="ignore").strip()
    finally:
        for p in (script, outfile):
            try:
                p.unlink()
            except OSError:
                pass
    if len(fp) < 40:
        raise RuntimeError("generator returned an empty fingerprint")
    return fp


class Console:
    RED = "\x1b[91m"
    ORANGE = "\x1b[38;5;208m"
    GREEN = "\x1b[92m"
    YELLOW = "\x1b[93m"
    WHITE = "\x1b[97m"
    GREY = "\x1b[90m"
    RESET = "\x1b[0m"
    RULE = "─" * 44

    def __init__(self) -> None:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
        if sys.platform == "win32":
            self._enable_ansi()

    @staticmethod
    def _enable_ansi() -> None:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, mode.value | 0x0004)

    def _stamp(self) -> str:
        return f"{self.GREY}{time.strftime('%H:%M:%S')}{self.RESET}"

    def _line(self, glyph: str, target: str, detail: str, color: str) -> None:
        print(f"  {self._stamp()} {glyph} {self.WHITE}{target}{self.RESET} "
              f"{self.GREY}·{self.RESET} {color}{detail}{self.RESET}")

    def ok(self, target: str, detail: str) -> None:
        self._line(f"{self.GREEN}✓{self.RESET}", target, detail, self.GREEN)

    def sent(self, target: str, detail: str) -> None:
        self._line(f"{self.GREY}·{self.RESET} {self.GREEN}sent{self.RESET}", target, detail, self.GREEN)

    def warn(self, target: str, detail: str) -> None:
        self._line(f"{self.YELLOW}!{self.RESET}", target, detail, self.YELLOW)

    def err(self, target: str, detail: str) -> None:
        self._line(f"{self.RED}✗{self.RESET}", target, detail, self.RED)

    def info(self, detail: str) -> None:
        print(f"  {self._stamp()} {self.GREY}·{self.RESET} {self.WHITE}{detail}{self.RESET}")

    def rule(self) -> None:
        print(f"  {self.GREY}{self.RULE}{self.RESET}")

    def clear(self) -> None:
        print("\x1b[2J\x1b[3J\x1b[H", end="")

    def banner(self) -> None:
        self.clear()
        print()
        print(f"  {self.ORANGE}spoofer{self.RESET} {self.GREY}·{self.RESET} {self.WHITE}discord badges{self.RESET}")
        print(f"    {self.GREY}vanta rebuild{self.RESET}")
        print()


@dataclass
class State:
    token: str = ""
    cookie: str = ""
    fingerprint: str = ""
    analytics_token: str = ""
    fetched_at: int = 0
    used_games: list[str] = field(default_factory=list)
    total_games_claimed: int = 0
    total_hours_claimed: float = 0.0
    total_stream_hours_claimed: float = 0.0
    event_log: list[dict] = field(default_factory=list)
    props_cache: dict = field(default_factory=dict)
    props_cached_at: int = 0

    @classmethod
    def load(cls) -> "State":
        if STATE_FILE.exists():
            try:
                data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                return cls(**{k: data.get(k, v) for k, v in cls().__dict__.items()})
            except (json.JSONDecodeError, TypeError):
                pass
        return cls()

    def save(self) -> None:
        STATE_FILE.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @property
    def is_stale(self) -> bool:
        return not self.analytics_token or (time.time() - self.fetched_at) > AUTH_MAX_AGE

    @property
    def has_cookie(self) -> bool:
        return bool(self.cookie.strip())

    @property
    def has_token(self) -> bool:
        return bool(self.token.strip())


def _local_props() -> dict:
    return {
        "os": "Windows", "browser": "Discord Client", "release_channel": "stable",
        "client_version": CLIENT_VERSION, "os_version": OS_VERSION,
        "os_arch": "x64", "app_arch": "x64", "system_locale": "en-GB",
        "has_client_mods": False, "browser_user_agent": USER_AGENT,
        "browser_version": "42.7.1", "os_sdk_version": "26200",
        "client_build_number": CLIENT_BUILD_NUMBER,
        "native_build_number": NATIVE_BUILD_NUMBER,
        "client_event_source": None, "client_app_state": "focused",
    }


def _fetch_props() -> dict:
    try:
        req = urllib.request.Request(PROPERTIES_URL, method="POST", data=b"{}",
                                     headers={"content-type": "application/json", "user-agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))["properties"]
    except Exception:
        return _local_props()


def _cached_props(state: State) -> dict:
    if state.props_cache and (time.time() - state.props_cached_at) < PROPS_CACHE_TTL:
        return state.props_cache
    props = _fetch_props()
    state.props_cache = props
    state.props_cached_at = int(time.time())
    state.save()
    return props


def build_super_props(state: State, launch_signature: str, heartbeat_session: str) -> str:
    props = dict(_cached_props(state))
    props["client_launch_id"] = str(uuid.uuid4())
    props["launch_signature"] = launch_signature
    props["client_heartbeat_session_id"] = heartbeat_session
    raw = json.dumps(props, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def _read_analytics_token(auth_token: str, super_props: str) -> str:
    req = urllib.request.Request(ME_URL, headers={
        "authorization": auth_token, "user-agent": USER_AGENT,
        "x-super-properties": super_props,
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"token rejected ({exc.code})") from exc
    tok = data.get("analytics_token")
    if not tok:
        raise RuntimeError("no analytics_token in response")
    return tok


def ensure_token(state: State, super_props: str) -> None:
    if not state.is_stale:
        return
    state.analytics_token = _read_analytics_token(state.token, super_props)
    state.fetched_at = int(time.time())
    state.save()


@dataclass(frozen=True)
class Session:
    heartbeat_session: str
    launch_signature: str
    super_props: str

    @classmethod
    def new(cls, state: State) -> "Session":
        hb = str(uuid.uuid4())
        sig = str(uuid.uuid4())
        return cls(hb, sig, build_super_props(state, sig, hb))


@dataclass(frozen=True)
class Game:
    id: str
    name: str
    exe: str


def _win_exe(game: dict) -> str:
    for e in game.get("executables", []):
        if e.get("os") == "win32" and e.get("name"):
            return e["name"]
    return "game.exe"


def _download_games() -> str:
    req = urllib.request.Request(GAMES_CDN_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read().decode("utf-8")
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        GAMES_FILE.write_text(raw, encoding="utf-8")
    except OSError:
        pass
    return raw


def _parse_games(raw: str) -> list[Game]:
    data = json.loads(raw)
    games, seen = [], set()
    for entry in data:
        gid = str(entry.get("id", ""))
        if not gid.isdigit() or gid in seen:
            continue
        if not any(e.get("os") == "win32" and e.get("name") for e in entry.get("executables", [])):
            continue
        seen.add(gid)
        games.append(Game(gid, entry.get("name", "Unknown"), _win_exe(entry)))
    return games


def load_games() -> list[Game]:
    raw = ""
    if GAMES_FILE.exists():
        raw = GAMES_FILE.read_text(encoding="utf-8").strip()
    if raw:
        try:
            g = _parse_games(raw)
            if g:
                return g
        except (json.JSONDecodeError, ValueError):
            pass
    try:
        return _parse_games(_download_games())
    except Exception:
        return []


class ScienceClient:
    def __init__(self, state: State, session: Session) -> None:
        self.state = state
        self.session = session
        self._seq = 0

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def build_launch(self, game: Game, ts: int | None = None) -> dict:
        now = int(time.time() * 1000) if ts is None else ts
        props = {
            "client_track_timestamp": now,
            "client_heartbeat_session_id": self.session.heartbeat_session,
            "event_sequence_number": self._next_seq(),
            "game": game.name, "game_id": game.id,
            "verified": True, "elevated": False, "is_launcher": False,
            "game_platform": "desktop", "detection_method": "verified_game",
            "is_overlay_enabled": False, "is_overlay_game_enabled": True,
            "is_overlay_game_source": "OOP_DEFAULT_DATABASE",
            "fullscreen_type": "UNKNOWN", "hardware_display_count": 1,
            "overlay_method": "Disabled",
            "activity_status_enabled": True, "activity_status_shared_guilds": [],
            "current_user_status": "online", "game_detection_enabled": True,
            "executable_path": game.exe,
            "voice_channel_id": None, "voice_channel_type": None,
            "voice_channel_bitrate": None, "voice_channel_guild_id": None,
            "hidden_by_distributor": False, "game_metadata": None,
            "client_performance_cpu": None, "client_performance_memory": None,
            "cpu_core_count": None, "accessibility_features": 0,
            "rendered_locale": "en-GB",
            "launch_signature": self.session.launch_signature,
            "client_rtc_state": None, "client_app_state": "focused",
            "client_send_timestamp": now,
        }
        if self.state.fingerprint:
            props["executable_fingerprint"] = self.state.fingerprint
        return {"type": "launch_game", "properties": props}

    def build_heartbeat(self, game: Game, duration_ms: int, session_id: str,
                        initial: bool, final: bool, ts: int) -> dict:
        return {
            "type": "running_game_heartbeat",
            "properties": {
                "client_track_timestamp": ts,
                "client_heartbeat_session_id": self.session.heartbeat_session,
                "event_sequence_number": self._next_seq(),
                "game_id": game.id, "game_name": game.name, "game_metadata": None,
                "game_executable": game.exe, "game_detection_enabled": True,
                "initial_heartbeat": initial, "final_heartbeat": final,
                "game_session_id": session_id, "duration_tracked_ms": duration_ms,
                "rtc_connection_id": None, "media_session_id": None,
                "launch_signature": self.session.launch_signature,
                "client_app_state": "focused",
                "client_send_timestamp": ts,
            },
        }

    def build_session(self, game: Game, duration_ms: int, end_ts: int) -> list[dict]:
        sid = str(uuid.uuid4())
        start = max(0, end_ts - duration_ms)
        return [
            self.build_heartbeat(game, 0, sid, initial=True, final=False, ts=start),
            self.build_launch(game, ts=start + 200),
            self.build_heartbeat(game, duration_ms, sid, initial=False, final=True, ts=end_ts),
        ]

    def _stream_base(self, ts: int, guild_id: str, channel_id: str, channel_type: int = 2) -> dict:
        return {
            "client_track_timestamp": ts,
            "client_send_timestamp": ts,
            "client_heartbeat_session_id": self.session.heartbeat_session,
            "launch_signature": self.session.launch_signature,
            "event_sequence_number": self._next_seq(),
            "client_app_state": "focused",
            "guild_id": guild_id,
            "channel_id": channel_id,
            "channel_type": channel_type,
        }

    def build_stream_join(self, ts: int, **ctx) -> dict:
        return {"type": "media_session_joined", "properties": self._stream_base(ts, **ctx)}

    def build_stream_start(self, ts: int, **ctx) -> dict:
        return {"type": "video_stream_started", "properties": self._stream_base(ts, **ctx)}

    def build_stream_heartbeat(self, duration_ms: int, total_ms: int, ts: int, **ctx) -> dict:
        props = self._stream_base(ts, **ctx)
        props["duration_tracked_ms"] = duration_ms
        props["total_duration_ms"] = total_ms
        return {"type": "video_stream_heartbeat", "properties": props}

    def build_stream_end(self, duration_ms: int, ts: int, **ctx) -> dict:
        props = self._stream_base(ts, **ctx)
        props["duration_ms"] = duration_ms
        return {"type": "video_stream_ended", "properties": props}

    def post(self, events: Sequence[dict]) -> int:
        payload = {"token": self.state.analytics_token, "events": list(events)}
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "accept": "*/*", "accept-language": "en-GB",
            "authorization": self.state.token, "content-type": "application/json",
            "cookie": self.state.cookie, "origin": "https://discord.com",
            "referer": "https://discord.com/channels/@me",
            "user-agent": USER_AGENT, "x-debug-options": "bugReporterEnabled",
            "x-discord-locale": "en-GB", "x-discord-timezone": "Europe/Oslo",
            "x-super-properties": self.session.super_props,
        }
        if DEBUG:
            print(f"\nPOST {SCIENCE_URL} ({len(events)} events)")
            print(json.dumps(payload, indent=2))
        req = urllib.request.Request(SCIENCE_URL, data=body, method="POST", headers=headers)
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    return r.status
            except urllib.error.HTTPError as exc:
                if exc.code == 429 and attempt < 2:
                    time.sleep(RETRY_429_WAIT * (attempt + 1))
                    continue
                return exc.code
            except Exception:
                if attempt < 2:
                    time.sleep(1.0)
                    continue
                return 0
        return 0


def _chunked(items: Sequence, size: int) -> Iterator[Sequence]:
    for s in range(0, len(items), size):
        yield items[s:s + size]


class Spoofer:
    def __init__(self, client: ScienceClient, console: Console) -> None:
        self.client = client
        self.console = console

    def run(self, games: Sequence[Game], build_events, label: str) -> int:
        total = len(games)
        sent = 0
        for req_no, chunk in enumerate(_chunked(games, BATCH_SIZE), start=1):
            events = []
            for game in chunk:
                events.extend(build_events(game))
            if not events:
                continue
            status = self.client.post(events)
            log = {"ts": int(time.time()), "label": label, "status": status,
                   "games": [g.id for g in chunk], "event_count": len(events)}
            self.client.state.event_log.append(log)
            self.client.state.event_log = self.client.state.event_log[-500:]
            if status == 204:
                sent += len(chunk)
                self.console.sent(f"batch {req_no}", f"{sent}/{total} games")
            elif status in (401, 403):
                self.console.err(f"batch {req_no}", f"[{status}] auth rejected")
                return sent
            else:
                self.console.warn(f"batch {req_no}", f"[{status}]")
            time.sleep(BATCH_DELAY)
        return sent


def _distribute_hours(total_hours: float, n: int) -> list[float]:
    if n <= 0:
        return []
    raw = [random.lognormvariate(1.0, 0.9) for _ in range(n)]
    s = sum(raw)
    return [h / s * total_hours for h in raw]


def _split_sessions(hours: float, max_session_h: float = 12) -> list[float]:
    if hours <= 0:
        return []
    sessions = []
    remaining = hours
    while remaining > 0:
        s = min(remaining, random.uniform(max_session_h * 0.4, max_session_h))
        sessions.append(s)
        remaining -= s
    return sessions


def _schedule_sessions(sessions_h: list[float]) -> list[tuple[int, int]]:
    now = int(time.time() * 1000)
    day = 86_400_000
    latest_end = now - int(random.uniform(0, 14) * day)
    slots = []
    cursor = latest_end
    for h in sessions_h:
        dur = max(60_000, int(h * 3_600_000))
        start = cursor - dur
        slots.append((start, cursor))
        cursor = start - int(random.uniform(2, 24) * 3_600_000)
    return slots


class App:
    def __init__(self) -> None:
        self.console = Console()
        self.state = State.load()
        self.session: Session | None = None
        self.client: ScienceClient | None = None
        self.games: list[Game] = []
        self.ui = False
        self.ui_root = None
        self.stream_stop = threading.Event()

    def start_gui(self) -> None:
        if tk is None or messagebox is None:
            self.console.warn("ui", "tkinter is unavailable, falling back to CLI")
            self.start()
            return
        self.ui = True
        ui = SpooferUI(self)
        self.ui_root = ui.root
        ui.run()

    def _dispatch(self, fn) -> None:
        if self.ui_root is not None:
            try:
                self.ui_root.after(0, fn)
                return
            except Exception:
                pass
        fn()

    def _report(self, title: str, msg: str, error: bool = False) -> None:
        if not (self.ui and messagebox is not None):
            return
        fn = messagebox.showerror if error else messagebox.showinfo
        self._dispatch(lambda: fn(title, msg))

    def start(self) -> None:
        C = self.console
        C.banner()
        time.sleep(0.5)

        if not self.state.has_token:
            self._prompt_token()
        if not self.state.has_token:
            C.err("token", "required to run")
            return

        if not self.state.has_cookie:
            C.banner()
            self._prompt_cookie()
        if not self.state.has_cookie:
            C.err("cookie", "required to run")
            return

        self.console.banner()
        C.info("loading games...")
        self.games = load_games()
        if not self.games:
            C.err("games", "couldn't load game list")
            return
        C.ok("games", f"{len(self.games)} loaded")

        C.info("validating auth...")
        self._new_session()
        try:
            ensure_token(self.state, self.session.super_props)
        except Exception as exc:
            C.err("token", str(exc))
            return
        C.ok("auth", "ready")
        time.sleep(0.4)
        self.menu()

    def _new_session(self) -> None:
        self.session = Session.new(self.state)
        self.client = ScienceClient(self.state, self.session)

    def _prompt_token(self) -> None:
        self.console.info("paste your discord account token")
        t = input(f"  {self.console.GREY}token:{self.console.RESET} ").strip()
        if t:
            self.state.token = t
            self.state.save()
            self.console.ok("token", "saved")

    def _prompt_cookie(self) -> None:
        self.console.info("paste your cf_clearance cookie header")
        c = input(f"  {self.console.GREY}cookie:{self.console.RESET} ").strip()
        if c:
            self.state.cookie = c
            self.state.save()
            self.console.ok("cookie", "saved")

    def _require_ready(self) -> bool:
        if not self.state.has_cookie:
            self.console.err("cookie", "not set")
            self._report("♥ cookie ♥", "cf_clearance n'est pas défini.", True)
            return False
        if self.state.is_stale:
            try:
                ensure_token(self.state, self.session.super_props)
            except Exception as exc:
                self.console.err("auth", str(exc))
                self._report("♥ auth ♥", str(exc), True)
                return False
            self._new_session()
        return bool(self.state.analytics_token)

    def _refresh(self, cookie_value: str = "") -> None:
        C = self.console
        if cookie_value:
            self.state.cookie = cookie_value.strip()
            C.ok("cookie", "updated")
        elif input(f"  {C.GREY}›{C.RESET} ").strip().lower() in ("y", "yes"):
            C.info("paste fresh cookie header")
            c = input(f"  {C.GREY}cookie:{C.RESET} ").strip()
            if c:
                self.state.cookie = c
                C.ok("cookie", "updated")
        C.info("refreshing analytics token...")
        try:
            self.state.fetched_at = 0
            ensure_token(self.state, self.session.super_props)
        except Exception as exc:
            C.err("auth", str(exc))
            return
        self._new_session()
        self.state.save()
        C.ok("auth", "refreshed")

    def game_hours(self, total_hours: float | None = None, game_count: int | None = None, custom_hours: dict | None = None) -> None:
        if not self._require_ready():
            return
        C = self.console

        custom = custom_hours
        if custom is None and CUSTOM_HOURS_FILE.exists():
            try:
                custom = json.loads(CUSTOM_HOURS_FILE.read_text(encoding="utf-8"))
                C.info(f"using custom_hours.json ({len(custom)} entries)")
            except json.JSONDecodeError:
                C.warn("custom_hours.json", "invalid, ignoring")

        if custom:
            id_map = {g.id: g for g in self.games}
            selected = [id_map[gid] for gid in custom if gid in id_map]
            hours_map = {gid: float(h) for gid, h in custom.items() if gid in id_map}
            if not selected:
                C.err("custom_hours", "no matching game ids")
                return
            for g in selected:
                if g.id not in self.state.used_games:
                    self.state.used_games.append(g.id)
        else:
            if game_count is None:
                raw_n = input(f"  {C.GREY}how many games? [20]:{C.RESET} ").strip()
                try:
                    n = int(raw_n) if raw_n else 20
                except ValueError:
                    C.err("input", "invalid game count")
                    return
            else:
                n = max(1, int(game_count))
            n = min(n, len(self.games))
            if total_hours is None:
                raw_h = input(f"  {C.GREY}total hours across all? [40]:{C.RESET} ").strip()
                try:
                    total_h = float(raw_h) if raw_h else 40.0
                except ValueError:
                    C.err("input", "invalid hours")
                    return
            else:
                try:
                    total_h = float(total_hours)
                except (TypeError, ValueError):
                    C.err("input", "invalid hours")
                    return
            selected = self._select_games(n)
            hours_list = _distribute_hours(total_h, len(selected))
            hours_map = {g.id: h for g, h in zip(selected, hours_list)}

        C.info(f"claiming on {len(selected)} games · {sum(hours_map.values()):,.1f}h total")

        def build(g: Game):
            h = hours_map[g.id]
            if h <= 0:
                return []
            events = []
            capped_h = min(h, 24.0)
            for start, end in _schedule_sessions(_split_sessions(capped_h)):
                events.extend(self.client.build_session(g, end - start, end))
            return events

        ok = Spoofer(self.client, self.console).run(selected, build, "game_hours")
        self.state.total_games_claimed += ok
        self.state.total_hours_claimed += sum(hours_map[g.id] for g in selected[:ok])
        self.state.save()
        C.ok("complete", f"{ok}/{len(selected)} games")
        if self.ui:
            self._report("♥ heures de jeu ♥", f"{ok}/{len(selected)} jeux acceptés.\nLes badges tombent en 1–2 jours.")
        else:
            input(f"  {C.ORANGE}›{C.RESET} enter to continue")

    def games_played(self, game_count: int | None = None) -> None:
        if not self._require_ready():
            return
        C = self.console
        if game_count is None:
            raw_n = input(f"  {C.GREY}how many games? [50]:{C.RESET} ").strip()
            try:
                n = int(raw_n) if raw_n else 50
            except ValueError:
                C.err("input", "invalid game count")
                return
        else:
            n = max(1, int(game_count))
        n = min(n, len(self.games))
        selected = self._select_games(n)
        C.info(f"marking {len(selected)} games played (1 min each)")
        if not self.state.fingerprint:
            C.warn("fingerprint", "not set · games-played may not credit")

        def build(g: Game):
            days_ago = random.uniform(0, 30)
            end_ts = int(time.time() * 1000) - int(days_ago * 86_400_000)
            return self.client.build_session(g, 60_000, end_ts)

        ok = Spoofer(self.client, self.console).run(selected, build, "games_played")
        self.state.total_games_claimed += ok
        self.state.save()
        C.ok("complete", f"{ok}/{len(selected)} games")
        if self.ui:
            self._report("♥ jeux joués ♥", f"{ok}/{len(selected)} jeux acceptés.")

    def streaming_hours(self, total_hours: float | None = None, live: bool = False,
                        guild_id: str = "0", channel_id: str = "0") -> None:
        if not self._require_ready():
            return
        C = self.console
        if total_hours is None:
            raw_h = input(f"  {C.GREY}total stream hours? [20]:{C.RESET} ").strip()
            try:
                total_h = float(raw_h) if raw_h else 20.0
            except ValueError:
                C.err("input", "invalid hours")
                return
        else:
            try:
                total_h = float(total_hours)
            except (TypeError, ValueError):
                C.err("input", "invalid hours")
                return
        if total_h <= 0:
            C.err("input", "hours must be > 0")
            return

        self._new_session()
        ctx = {"guild_id": guild_id or "0", "channel_id": channel_id or "0", "channel_type": 2}
        total_ms = int(total_h * 3_600_000)

        if live:
            C.warn("streaming", "live · 1 heartbeat/min · 1h réelle = 1h créditée · reste en live")
            now = int(time.time() * 1000)
            st = self.client.post([self.client.build_stream_join(now, **ctx),
                                   self.client.build_stream_start(now + 200, **ctx)])
            if st not in (200, 204):
                C.err("stream", f"[{st}] join refusé")
                self._report("♥ stream ♥", f"join refusé [{st}]", True)
                return
            self.stream_stop.clear()
            elapsed = 0
            fails = 0
            try:
                while elapsed < total_ms:
                    if self.stream_stop.wait(STREAM_HEARTBEAT_MS / 1000):
                        break
                    elapsed += STREAM_HEARTBEAT_MS
                    ts = int(time.time() * 1000)
                    st = self.client.post([self.client.build_stream_heartbeat(
                        STREAM_HEARTBEAT_MS, elapsed, ts, **ctx)])
                    if st in (200, 204):
                        fails = 0
                        if elapsed % (30 * 60_000) == 0:
                            C.sent("stream", f"{elapsed / 3_600_000:.2f}h")
                    else:
                        fails += 1
                        C.warn("heartbeat", f"[{st}]")
                        if st in (401, 403):
                            try:
                                self.state.fetched_at = 0
                                ensure_token(self.state, self.session.super_props)
                                C.info("token rafraîchi")
                                fails = 0
                            except Exception as exc:
                                C.err("auth", str(exc))
                                break
                        elif fails >= 10:
                            C.err("stream", "10 échecs d'affilée, abandon")
                            break
            finally:
                end_ts = int(time.time() * 1000)
                self.client.post([self.client.build_stream_end(elapsed, end_ts, **ctx)])
                self.state.total_stream_hours_claimed += elapsed / 3_600_000
                self.state.event_log.append({"ts": int(time.time()), "label": "streaming_live",
                                             "status": 204, "event_count": elapsed // STREAM_HEARTBEAT_MS})
                self.state.event_log = self.state.event_log[-500:]
                self.state.save()
                C.ok("complete", f"~{elapsed / 3_600_000:g}h live")
                if self.ui:
                    self._report("♥ stream live ♥", f"~{elapsed / 3_600_000:g}h envoyées.")
            return

        C.warn("streaming", "backdated · forme correcte mais agrégation non prouvée")
        now = int(time.time() * 1000)
        start = now - total_ms
        events = [self.client.build_stream_join(start, **ctx),
                  self.client.build_stream_start(start + 200, **ctx)]
        t = start
        sent_ms = 0
        while sent_ms < total_ms:
            step = min(STREAM_BACKDATE_CHUNK_MS, total_ms - sent_ms)
            t += step
            sent_ms += step
            events.append(self.client.build_stream_heartbeat(step, sent_ms, t, **ctx))
        events.append(self.client.build_stream_end(total_ms, now, **ctx))

        C.info(f"posting {len(events)} events · {total_h:g}h")
        ok_events = 0
        for req_no, chunk in enumerate(_chunked(events, 50), start=1):
            st = self.client.post(chunk)
            if st == 204:
                ok_events += len(chunk)
                C.sent(f"batch {req_no}", f"{ok_events}/{len(events)} events")
            elif st in (401, 403):
                C.err(f"batch {req_no}", f"[{st}] auth rejected")
                break
            else:
                C.warn(f"batch {req_no}", f"[{st}]")
            time.sleep(BATCH_DELAY)
        self.state.event_log.append({"ts": int(time.time()), "label": "streaming_backdated",
                                     "status": 204, "event_count": ok_events})
        self.state.event_log = self.state.event_log[-500:]
        posted_h = total_h * (ok_events / max(1, len(events)))
        self.state.total_stream_hours_claimed += posted_h
        self.state.save()
        C.ok("complete", f"~{posted_h:g}h posted")
        if self.ui:
            self._report("♥ stream backdated ♥", f"~{posted_h:g}h envoyées (non prouvé).")

    def set_fingerprint(self, target: str | None = None) -> None:
        C = self.console
        uid = _user_id_from_token(self.state.token)
        if not uid:
            C.err("fingerprint", "no valid token")
            self._report("♥ fingerprint ♥", "Token invalide.", True)
            return
        if os.name != "nt":
            C.err("fingerprint", "windows-only")
            self._report("♥ fingerprint ♥", "Windows seulement.", True)
            return
        C.info(f"account: {uid}")
        if target is None and self.ui:
            C.err("fingerprint", "no path or pid given")
            self._report("♥ fingerprint ♥", "Choisis un .exe ou un PID d'abord.", True)
            return
        C.info("point at a game's .exe or a running game's pid")
        if target is None:
            entered = input(f"  {C.GREY}exe path or pid:{C.RESET} ").strip().strip('"')
        else:
            entered = str(target).strip().strip('"')
        if not entered:
            return
        pid = int(entered) if entered.isdigit() else 0
        path = "" if pid else entered
        if path and not Path(path).exists():
            C.err("fingerprint", f"not found: {path}")
            self._report("♥ fingerprint ♥", f"Introuvable :\n{path}", True)
            return
        C.info("generating...")
        try:
            fp = generate_fingerprint(uid, path=path, pid=pid)
        except Exception as exc:
            C.err("fingerprint", str(exc))
            self._report("♥ fingerprint ♥", str(exc), True)
            return
        self.state.fingerprint = fp
        self.state.save()
        C.ok("fingerprint", f"set ({len(fp)} chars)")
        self._report("♥ fingerprint ♥", f"Défini ({len(fp)} chars).\nLance 'Jeux joués' maintenant.")

    def _select_games(self, count: int) -> list[Game]:
        available = {g.id for g in self.games}
        unused = [g.id for g in self.games if g.id not in self.state.used_games]
        used = [gid for gid in self.state.used_games if gid in available]
        if len(unused) >= count:
            sel = unused[:count]
        else:
            sel = list(unused)
            if used:
                rem = count - len(sel)
                sel.extend(used[:rem])
        self.state.used_games = [gid for gid in self.state.used_games if gid not in sel] + sel
        id_map = {g.id: g for g in self.games}
        return [id_map[gid] for gid in sel if gid in id_map]

    def menu(self) -> None:
        C = self.console
        while True:
            C.clear()
            C.banner()
            print()
            C.info(f"{len(self.games)} games loaded")
            C.info(f"claimed {self.state.total_games_claimed} games · "
                   f"{self.state.total_hours_claimed:,.0f}h · "
                   f"{self.state.total_stream_hours_claimed:,.0f}h stream")
            C.rule()
            C.info(f"{C.ORANGE}1{C.RESET} · game hours")
            C.info(f"{C.ORANGE}2{C.RESET} · games played")
            C.info(f"{C.ORANGE}3{C.RESET} · streaming hours")
            C.info(f"{C.ORANGE}4{C.RESET} · set fingerprint")
            C.info(f"{C.ORANGE}5{C.RESET} · refresh auth")
            C.info(f"{C.ORANGE}6{C.RESET} · exit")
            C.rule()
            choice = input(f"  {C.ORANGE}›{C.RESET} ").strip()
            print()
            if choice == "1":
                self.game_hours()
            elif choice == "2":
                self.games_played()
            elif choice == "3":
                self.streaming_hours()
            elif choice == "4":
                self.set_fingerprint()
            elif choice == "5":
                self._refresh()
            elif choice in ("6", ""):
                break
            else:
                C.warn("input", "invalid")


# ── palette ──────────────────────────────────────────────────────────────
BG = "#0B080B"
CARD = "#121012"
FIELD = "#080608"
SHADOW = "#1A1219"
BORDER = "#241C24"
BORDER_HI = "#4A202C"
CRIMSON = "#8B0000"
BLOOD = "#C1121F"
PINK = "#FFB6C1"
TEXT = "#F2E4E8"
DIM = "#7E6A74"
MUTE = "#5E4C55"
OK = "#6FBF7E"
IDLE_COL = "#C79A4A"

STATUS_COLOR = {"online": OK, "idle": IDLE_COL, "dnd": BLOOD,
                "offline": DIM, "invisible": DIM}
STATUS_TEXT = {"online": "en ligne", "idle": "inactif", "dnd": "ne pas déranger",
               "offline": "hors ligne", "invisible": "invisible"}

CONN_TEXT = {"connecting": "connexion à la passerelle…",
             "resuming": "reprise de session…",
             "ready": "liaison établie",
             "reconnecting": "reconnexion",
             "dead": "connexion morte",
             "offline": "hors ligne"}
CONN_COLOR = {"connecting": IDLE_COL, "resuming": IDLE_COL, "ready": OK,
              "reconnecting": IDLE_COL, "dead": BLOOD, "offline": MUTE}


def _mix(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    a1, a2, a3 = int(a[1:3], 16), int(a[3:5], 16), int(a[5:7], 16)
    b1, b2, b3 = int(b[1:3], 16), int(b[3:5], 16), int(b[5:7], 16)
    return "#%02x%02x%02x" % (int(a1 + (b1 - a1) * t), int(a2 + (b2 - a2) * t), int(a3 + (b3 - a3) * t))


def _gradient(cv, x1, y1, x2, y2, r, top, bottom, tags=None) -> None:
    h = max(1, y2 - y1)
    for i in range(h):
        col = _mix(top, bottom, i / max(1, h - 1))
        d = min(i + 0.5, h - i - 0.5)
        inset = 0
        if d < r:
            dy = r - d
            inset = int(r - (r * r - dy * dy) ** 0.5)
        cv.create_line(x1 + inset, y1 + i, x2 - inset, y1 + i, fill=col, tags=tags)


class GlowButton(tk.Canvas):
    """flat canvas button, kind = primary | ghost | danger."""

    HEIGHT = 32

    def __init__(self, master, text, command, kind="ghost", height=None) -> None:
        super().__init__(master, height=height or self.HEIGHT, bg=CARD,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._command = command
        self._kind = kind
        self._state = "idle"
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._set("hover"))
        self.bind("<Leave>", lambda e: self._set("idle"))
        self.bind("<ButtonPress-1>", lambda e: self._set("press"))
        self.bind("<ButtonRelease-1>", self._release)

    def _set(self, state: str) -> None:
        self._state = state
        self._draw()

    def _release(self, event) -> None:
        inside = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        self._set("hover" if inside else "idle")
        if inside and self._command:
            self._command()

    def _palette(self):
        if self._kind == "primary":
            if self._state == "hover":
                return "#A81226", "#5C0A14", BLOOD, "#FFFFFF"
            if self._state == "press":
                return "#5C0A14", "#38050C", CRIMSON, PINK
            return "#78091A", "#470610", "#6B1522", "#FFD9E1"
        if self._kind == "danger":
            if self._state == "hover":
                return "#3A0C16", "#1C060C", BLOOD, "#FFFFFF"
            if self._state == "press":
                return "#1C060C", "#100408", CRIMSON, PINK
            return "#26080F", "#15050A", "#5A1520", PINK
        if self._state == "hover":
            return "#241220", "#150C14", BORDER_HI, TEXT
        if self._state == "press":
            return "#150C14", "#0E070D", CRIMSON, PINK
        return "#171118", "#100B10", BORDER, "#C9B5BE"

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 4:
            return
        r = 8
        top, bottom, border, fg = self._palette()
        if self._state == "hover":
            _gradient(self, 0, 0, w - 1, h - 1, r, border, _mix(border, BG, 0.65))
        else:
            _gradient(self, 0, 0, w - 1, h - 1, r, border, border)
        _gradient(self, 1, 1, w - 2, h - 2, r - 1, top, bottom)
        self.create_text(w // 2, h // 2, text=self._text, fill=fg, font=("Segoe UI", 9))


class SlimScrollbar(tk.Canvas):
    """thin canvas scrollbar, no arrows, hover highlight."""

    def __init__(self, master, command) -> None:
        super().__init__(master, width=9, bg=BG, highlightthickness=0, bd=0)
        self._command = command
        self._first = 0.0
        self._last = 1.0
        self._drag = None
        self._hover = False
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", lambda e: setattr(self, "_drag", None))

    def _set_hover(self, value: bool) -> None:
        self._hover = value
        self._draw()

    def set(self, first, last) -> None:
        self._first, self._last = float(first), float(last)
        self._draw()

    def _geom(self) -> tuple[int, int, int]:
        h = max(1, self.winfo_height())
        top = int(self._first * h)
        bottom = max(top + 20, int(self._last * h))
        return h, top, min(bottom, h)

    def _draw(self) -> None:
        self.delete("all")
        h, top, bottom = self._geom()
        if h < 10 or (self._first <= 0.0 and self._last >= 1.0):
            return
        self.create_rectangle(1, top, 8, bottom,
                              fill=BLOOD if self._hover else BORDER_HI, outline="")

    def _press(self, event) -> None:
        h, top, bottom = self._geom()
        if top <= event.y <= bottom:
            self._drag = event.y - top
        else:
            self._command("moveto", max(0.0, min(1.0, event.y / max(1, h))))
            self._drag = None

    def _move(self, event) -> None:
        if self._drag is None:
            return
        h, _, _ = self._geom()
        self._command("moveto", max(0.0, min(1.0, (event.y - self._drag) / max(1, h))))


class SpooferUI:
    TILE = 30
    PER_ROW = 6
    BANNER_H = 84

    def __init__(self, app: "App") -> None:
        self.app = app
        self._busy = False
        self._av_img = None
        self._av_small = None
        self._av_letter = "?"
        self._bn_img = None
        self._icon_imgs: dict[str, object] = {}
        self._badge_tiles: list[object] = []
        self._status = "offline"
        self._conn = "offline"
        self._accent = None
        self.gw = None
        self.progress: dict[str, dict] = {}
        self.p_rows: dict[str, tuple] = {}
        self.root = tk.Tk()
        self.root.title("♥ spoofer — ne ferme pas ♥")
        self.root.geometry("1000x960")
        self.root.minsize(780, 580)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self._quit)

        self.token_var = tk.StringVar(value=self.app.state.token)
        self.cookie_var = tk.StringVar(value=self.app.state.cookie)
        self.game_count_var = tk.StringVar(value="50")
        self.hours_var = tk.StringVar(value="40")
        self.stream_hours_var = tk.StringVar(value="20")
        self.fingerprint_var = tk.StringVar(value="")
        self.guild_var = tk.StringVar(value="0")
        self.channel_var = tk.StringVar(value="0")
        self.live_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value=random.choice(YAN_IDLE))

        self._build()
        self._refresh_stats()
        if self.app.state.has_token:
            self.root.after(300, self._start_identity_refresh)

    # ── primitives ──

    def _field_label(self, parent, row: int, col: int, text: str, span: int = 1) -> None:
        tk.Label(parent, text=text, bg=CARD, fg=DIM, font=("Segoe UI", 8),
                 anchor="w").grid(row=row, column=col, columnspan=span, sticky="w",
                                  padx=(12, 8), pady=(9, 3))

    def _input(self, parent, row: int, col: int, var, span: int = 1) -> tk.Entry:
        box = tk.Frame(parent, bg=FIELD, highlightthickness=1, highlightbackground=BORDER)
        box.grid(row=row, column=col, columnspan=span, sticky="ew", padx=(12, 12), pady=(0, 1))
        box.columnconfigure(0, weight=1)
        e = tk.Entry(box, textvariable=var, bg=FIELD, fg=TEXT, insertbackground=PINK,
                     relief="flat", bd=0, highlightthickness=0, font=("Consolas", 9), width=8)
        e.grid(row=0, column=0, sticky="ew", padx=9, pady=6)
        e.bind("<FocusIn>", lambda ev: box.config(highlightbackground=BLOOD))
        e.bind("<FocusOut>", lambda ev: box.config(highlightbackground=BORDER))
        return e

    def _secret(self, parent, row: int, var) -> tk.Entry:
        box = tk.Frame(parent, bg=FIELD, highlightthickness=1, highlightbackground=BORDER)
        box.grid(row=row, column=0, columnspan=3, sticky="ew", padx=(12, 12), pady=(0, 1))
        box.columnconfigure(0, weight=1)
        e = tk.Entry(box, textvariable=var, bg=FIELD, fg=TEXT, insertbackground=PINK,
                     relief="flat", bd=0, highlightthickness=0, font=("Consolas", 9), width=8)
        e.grid(row=0, column=0, sticky="ew", padx=9, pady=(6, 3))
        sb = tk.Scrollbar(box, orient="horizontal", command=e.xview, bg=SHADOW,
                          troughcolor=FIELD, activebackground=CRIMSON, bd=0, relief="flat",
                          highlightthickness=0, width=6, elementborderwidth=0)
        sb.grid(row=1, column=0, sticky="ew", padx=1, pady=(0, 1))
        e.config(xscrollcommand=sb.set)
        e.bind("<FocusIn>", lambda ev: box.config(highlightbackground=BLOOD))
        e.bind("<FocusOut>", lambda ev: box.config(highlightbackground=BORDER))
        return e

    def _section(self, title: str) -> tk.Frame:
        wrap = tk.Frame(self.left, bg=BG)
        wrap.pack(fill="x", pady=(0, 12))
        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x", pady=(0, 5))
        tk.Frame(head, bg=CRIMSON, width=3, height=11).pack(side="left", padx=(12, 7))
        tk.Label(head, text=title.upper(), bg=BG, fg=DIM,
                 font=("Segoe UI", 8, "bold")).pack(side="left")
        tk.Frame(head, bg=SHADOW, height=1).pack(side="left", fill="x", expand=True,
                                                 padx=(9, 12), pady=(1, 0))
        card = tk.Frame(wrap, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        card.pack(fill="x", padx=12)
        inner = tk.Frame(card, bg=CARD)
        inner.pack(fill="both", expand=True)
        return inner

    # ── build ──

    def _build(self) -> None:
        body = tk.Frame(self.root, bg=BG, padx=14, pady=12)
        body.pack(fill="both", expand=True)

        self.right = tk.Frame(body, bg=CARD, width=288, highlightthickness=1,
                              highlightbackground=BORDER)
        self.right.pack(side="right", fill="y", padx=(14, 0))
        self.right.pack_propagate(False)

        main = tk.Frame(body, bg=BG)
        main.pack(side="left", fill="both", expand=True)

        status = tk.Frame(main, bg=BG)
        status.pack(side="bottom", fill="x", pady=(10, 0))
        tk.Frame(status, bg=SHADOW, height=1).pack(fill="x", pady=(0, 7))
        line = tk.Frame(status, bg=BG)
        line.pack(fill="x")
        self.status_heart = tk.Label(line, text="♡", bg=BG, fg=CRIMSON, font=("Segoe UI", 9))
        self.status_heart.pack(side="left", padx=(2, 7))
        tk.Label(line, textvariable=self.status_var, bg=BG, fg=DIM, font=("Segoe UI", 8),
                 anchor="w", justify="left").pack(side="left", fill="x", expand=True)

        wrap = tk.Frame(main, bg=BG)
        wrap.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(wrap, bg=BG, highlightthickness=0, bd=0, yscrollincrement=18)
        self.vbar = SlimScrollbar(wrap, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vbar.pack(side="right", fill="y", padx=(7, 0))

        self.left = tk.Frame(self.canvas, bg=BG)
        self.win = self.canvas.create_window((0, 0), window=self.left, anchor="nw")
        self.left.bind("<Configure>",
                       lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",
                         lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        self.root.bind_all("<MouseWheel>", self._wheel)

        self._build_profile()

        head = tk.Canvas(self.left, height=72, bg=BG, highlightthickness=0, bd=0)
        head.pack(fill="x")
        head.bind("<Configure>", lambda e: self._draw_head(head))

        strip = tk.Frame(self.left, bg=SHADOW)
        strip.pack(fill="x", padx=12, pady=(0, 14))
        self.avatar = tk.Canvas(strip, width=34, height=34, bg=SHADOW, highlightthickness=0)
        self.avatar.pack(side="left", padx=(9, 9), pady=6)
        self._draw_avatar(None)
        who = tk.Frame(strip, bg=SHADOW)
        who.pack(side="left", pady=6)
        self.name_lbl = tk.Label(who, text="non connecté", bg=SHADOW, fg=TEXT,
                                 font=("Segoe UI", 9, "bold"))
        self.name_lbl.pack(anchor="w")
        self.meta_lbl = tk.Label(who, text="token requis", bg=SHADOW, fg=MUTE, font=("Consolas", 7))
        self.meta_lbl.pack(anchor="w")
        self.stat_lbl = tk.Label(strip, text="", bg=SHADOW, fg=MUTE, font=("Consolas", 7))
        self.stat_lbl.pack(side="right", padx=9)

        sec = self._section("identité")
        sec.columnconfigure(0, weight=1)
        sec.columnconfigure(1, weight=1)
        self._field_label(sec, 0, 0, "token", 2)
        self._secret(sec, 1, self.token_var)
        GlowButton(sec, "récupérer", self._grab_token, kind="primary", height=28).grid(
            row=2, column=0, sticky="ew", padx=(12, 5), pady=(7, 0))
        GlowButton(sec, "effacer", self._clear_auth, kind="danger", height=28).grid(
            row=2, column=1, sticky="ew", padx=(5, 12), pady=(7, 0))
        self._field_label(sec, 3, 0, "cf_clearance", 2)
        self._secret(sec, 4, self.cookie_var)
        tk.Frame(sec, bg=CARD, height=10).grid(row=5, column=0, columnspan=2)

        sec = self._section("cibles")
        sec.columnconfigure(0, weight=1)
        sec.columnconfigure(1, weight=1)
        sec.columnconfigure(2, weight=0)
        self._field_label(sec, 0, 0, "jeux")
        self._field_label(sec, 0, 1, "heures")
        self._input(sec, 1, 0, self.game_count_var)
        self._input(sec, 1, 1, self.hours_var)
        self._field_label(sec, 2, 0, "heures stream")
        self._field_label(sec, 2, 1, "exe / pid")
        self._input(sec, 3, 0, self.stream_hours_var)
        self._input(sec, 3, 1, self.fingerprint_var)
        tk.Button(sec, text="…", command=self._pick_exe, bg=FIELD, fg=DIM,
                  activebackground=CRIMSON, activeforeground=PINK, relief="flat", bd=0,
                  highlightthickness=1, highlightbackground=BORDER, cursor="hand2",
                  font=("Segoe UI", 9, "bold")).grid(row=3, column=2, padx=(0, 12), pady=(0, 1),
                                                     sticky="nsew")
        tk.Frame(sec, bg=CARD, height=10).grid(row=4, column=0, columnspan=3)

        sec = self._section("stream")
        sec.columnconfigure(0, weight=1)
        sec.columnconfigure(1, weight=1)
        self._field_label(sec, 0, 0, "guild id")
        self._field_label(sec, 0, 1, "channel id")
        self._input(sec, 1, 0, self.guild_var)
        self._input(sec, 1, 1, self.channel_var)
        self.live_check = tk.Checkbutton(
            sec, text="live — 1 heartbeat/min, temps réel", variable=self.live_var,
            command=self._tint_check, bg=CARD, fg=DIM, selectcolor=FIELD,
            activebackground=CARD, activeforeground=PINK, font=("Segoe UI", 8),
            highlightthickness=0, bd=0, anchor="w")
        self.live_check.grid(row=2, column=0, columnspan=2, sticky="w", padx=12, pady=(9, 11))

        sec = self._section("actions")
        sec.columnconfigure(0, weight=1)
        sec.columnconfigure(1, weight=1)
        pairs = [
            (("heures de jeu", self._run_game_hours, "primary"),
             ("jeux joués", self._run_games_played, "primary")),
            (("stream", self._run_streaming, "primary"),
             ("arrêter", self._stop, "danger")),
            (("fingerprint", self._run_fingerprint, "ghost"),
             ("rafraîchir l'auth", self._refresh_auth, "ghost")),
            (("sauver l'auth", self._save_auth, "ghost"),
             ("quitter", self._quit, "danger")),
        ]
        for r, (left, right) in enumerate(pairs):
            GlowButton(sec, left[0], left[1], kind=left[2]).grid(
                row=r, column=0, sticky="ew", padx=(12, 5), pady=4)
            GlowButton(sec, right[0], right[1], kind=right[2]).grid(
                row=r, column=1, sticky="ew", padx=(5, 12), pady=4)
        tk.Frame(sec, bg=CARD, height=12).grid(row=len(pairs), column=0, columnspan=2)

    def _build_profile(self) -> None:
        col = tk.Frame(self.right, bg=CARD)
        col.pack(fill="both", expand=True, padx=12, pady=12)
        self.col = col

        head = tk.Frame(col, bg=CARD)
        head.pack(fill="x", pady=(0, 7))
        tk.Label(head, text="PROFIL LIÉ", bg=CARD, fg=MUTE,
                 font=("Segoe UI", 7, "bold")).pack(side="left")
        self.p_conn = tk.Label(head, text="hors ligne", bg=CARD, fg=MUTE, font=("Segoe UI", 7))
        self.p_conn.pack(side="right")

        self.hero = tk.Canvas(col, height=110, bg=CARD, highlightthickness=0, bd=0)
        self.hero.pack(fill="x")
        self.hero.bind("<Configure>", lambda e: self._paint_hero())
        self.banner_cv = self.hero
        self.avatar_cv = self.hero
        self._paint_hero()

        self.p_name = tk.Label(col, text="non connecté", bg=CARD, fg=TEXT,
                               font=("Segoe UI", 13, "bold"), anchor="w", justify="left",
                               wraplength=212)
        self.p_name.pack(fill="x", pady=(6, 0))
        handle = tk.Frame(col, bg=CARD)
        handle.pack(fill="x", pady=(1, 0))
        self.p_handle = tk.Label(handle, text="—", bg=CARD, fg=MUTE, font=("Consolas", 8),
                                 anchor="w", justify="left")
        self.p_handle.pack(side="left")
        self.p_pronouns = tk.Label(handle, text="", bg=CARD, fg=MUTE, font=("Segoe UI", 8))
        self.p_pronouns.pack(side="left", padx=(8, 0))

        dot = tk.Frame(col, bg=CARD)
        dot.pack(fill="x", pady=(7, 0))
        self.status_dot = tk.Canvas(dot, width=10, height=10, bg=CARD, highlightthickness=0)
        self.status_dot.pack(side="left")
        self.status_dot.create_oval(2, 2, 8, 8, fill=DIM, outline="")
        self.p_status = tk.Label(dot, text="hors ligne", bg=CARD, fg=DIM, font=("Segoe UI", 8))
        self.p_status.pack(side="left", padx=(6, 0))

        self.p_custom = tk.Label(col, text="", bg=CARD, fg=PINK, font=("Segoe UI", 8, "italic"),
                                 anchor="w", justify="left", wraplength=212)
        self.p_custom.pack(fill="x", pady=(4, 0))
        self.p_activity = tk.Label(col, text="", bg=CARD, fg="#B9A3AD", font=("Segoe UI", 8),
                                   anchor="w", justify="left", wraplength=212)
        self.p_activity.pack(fill="x")

        tk.Frame(col, bg=SHADOW, height=1).pack(fill="x", pady=10)

        tk.Label(col, text="BIO", bg=CARD, fg=CRIMSON, font=("Segoe UI", 7, "bold")).pack(anchor="w")
        self.p_bio = tk.Label(col, text="—", bg=CARD, fg="#B9A3AD", font=("Segoe UI", 8),
                              anchor="w", justify="left", wraplength=212)
        self.p_bio.pack(fill="x", pady=(3, 0))
        self.p_accounts = tk.Label(col, text="", bg=CARD, fg=MUTE, font=("Consolas", 7),
                                   anchor="w", justify="left", wraplength=212)
        self.p_accounts.pack(fill="x")

        bhead = tk.Frame(col, bg=CARD)
        bhead.pack(fill="x", pady=(11, 0))
        tk.Label(bhead, text="BADGES", bg=CARD, fg=CRIMSON,
                 font=("Segoe UI", 7, "bold")).pack(side="left")
        self.p_bcount = tk.Label(bhead, text="", bg=CARD, fg=MUTE, font=("Consolas", 7))
        self.p_bcount.pack(side="right")
        self.badge_grid = tk.Frame(col, bg=CARD)
        self.badge_grid.pack(fill="x", pady=(5, 0))
        self.p_badge_caption = tk.Label(col, text="—", bg=CARD, fg=MUTE, font=("Segoe UI", 7),
                                        anchor="w", justify="left", wraplength=212)
        self.p_badge_caption.pack(fill="x", pady=(4, 0))

        head2 = tk.Frame(col, bg=CARD)
        head2.pack(fill="x", pady=(12, 0))
        tk.Label(head2, text="PROGRESSION", bg=CARD, fg=CRIMSON,
                 font=("Segoe UI", 7, "bold")).pack(side="left")
        tk.Button(head2, text="↻", command=self._refresh_progress, bg=CARD, fg=DIM,
                  activebackground=CRIMSON, activeforeground=PINK, relief="flat", bd=0,
                  cursor="hand2", font=("Segoe UI", 9)).pack(side="right")

        for key, (_, label, _, _) in ACTIVITY.items():
            row = tk.Frame(col, bg=CARD)
            row.pack(fill="x", pady=(6, 0))
            top = tk.Frame(row, bg=CARD)
            top.pack(fill="x")
            icon = tk.Canvas(top, width=16, height=16, bg=CARD, highlightthickness=0)
            icon.pack(side="left", padx=(0, 5))
            tk.Label(top, text=label, bg=CARD, fg="#B9A3AD", font=("Segoe UI", 8)).pack(side="left")
            val = tk.Label(top, text="—", bg=CARD, fg=DIM, font=("Consolas", 8))
            val.pack(side="right")
            bar = tk.Canvas(row, height=8, bg=CARD, highlightthickness=0)
            bar.pack(fill="x", pady=(4, 0))
            bar.bind("<Configure>", lambda e, k=key: self._paint_bar(k))
            self.p_rows[key] = (val, bar, icon)

        tk.Label(col, text="COMPTE", bg=CARD, fg=CRIMSON,
                 font=("Segoe UI", 7, "bold")).pack(anchor="w", pady=(12, 0))
        self.p_meta = tk.Label(col, text="—", bg=CARD, fg=MUTE, font=("Consolas", 8),
                               anchor="w", justify="left", wraplength=212)
        self.p_meta.pack(fill="x", pady=(3, 0))

        self.p_nitro = tk.Label(col, text="", bg=CARD, fg=PINK, font=("Segoe UI", 8, "bold"))

        tk.Frame(col, bg=CARD).pack(fill="both", expand=True)
        tk.Frame(col, bg=SHADOW, height=1).pack(fill="x", pady=(12, 8))
        tk.Label(col, text="♡ vanta rebuild", bg=CARD, fg=MUTE,
                 font=("Consolas", 7)).pack(anchor="w")

    def _draw_head(self, cv) -> None:
        cv.delete("all")
        w = cv.winfo_width()
        _gradient(cv, 0, 0, w, 71, 0, "#190A12", BG)
        cv.create_text(14, 24, text="discord badge spoofer", anchor="w",
                       fill=TEXT, font=("Segoe UI", 15, "bold"))
        cv.create_text(14, 45, text="tu m'appartiens, senpai", anchor="w",
                       fill=CRIMSON, font=("Georgia", 10, "italic"))
        cv.create_text(14, 60, text="vanta rebuild · une trace, jamais deux", anchor="w",
                       fill=MUTE, font=("Consolas", 7))
        cv.create_text(w - 14, 26, text="♥", anchor="e", fill=CRIMSON, font=("Segoe UI", 14))
        cv.create_line(12, 71, w - 12, 71, fill=SHADOW)

    # ── images ──

    def _raw(self, data: bytes):
        try:
            return tk.PhotoImage(master=self.root,
                                 data=base64.b64encode(data).decode("ascii"))
        except Exception:
            return None

    def _circle(self, img) -> None:
        size = min(img.width(), img.height())
        c = (size - 1) / 2.0
        r = size / 2.0
        for y in range(size):
            dy = y - c
            if abs(dy) >= r:
                for x in range(size):
                    img.transparency_set(x, y, True)
                continue
            dx = (r * r - dy * dy) ** 0.5
            left = int(c - dx)
            right = int(c + dx) + 1
            for x in range(left):
                img.transparency_set(x, y, True)
            for x in range(right, size):
                img.transparency_set(x, y, True)

    def _photo(self, data: bytes | None, target: int, circle: bool = False, fill: bool = False):
        if not data:
            return None
        img = self._raw(data)
        if img is None:
            return None
        ratio = max(img.width(), img.height()) / max(1, target)
        sub = max(1, int(ratio) if fill else round(ratio))
        if sub > 1:
            img = img.subsample(sub, sub)
        if circle:
            self._circle(img)
        return img

    def _draw_avatar(self, user: dict | None, img=None) -> None:
        cv = self.avatar
        cv.delete("all")
        if img is not None:
            cv.create_image(0, 0, anchor="nw", image=img)
        else:
            letter = "?"
            if user:
                name = user.get("global_name") or user.get("username") or "?"
                letter = name[:1].upper()
            cv.create_oval(1, 1, 33, 33, fill=CRIMSON, outline=BORDER_HI)
            cv.create_text(17, 17, text=letter, fill=PINK, font=("Segoe UI", 12, "bold"))
        cv.create_oval(1, 1, 33, 33, outline=SHADOW, width=2)

    def _paint_hero(self) -> None:
        self._paint_banner(self._accent)
        self._paint_avatar(None, getattr(self, "_av_letter", "?"), self._av_img)

    def _paint_banner(self, color: str | None) -> None:
        cv = self.hero
        cv.delete("banner")
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 4 or h < 4:
            return
        bh = min(self.BANNER_H, h)
        if self._bn_img is not None:
            iw, ih = self._bn_img.width(), self._bn_img.height()
            cv.create_image(-max(0, (iw - w) // 2), -max(0, (ih - bh) // 2),
                            anchor="nw", image=self._bn_img, tags="banner")
            cv.create_rectangle(0, bh - 24, w, bh, fill=CARD, outline="", tags="banner")
        else:
            base = color if color else "#330A15"
            _gradient(cv, 0, 0, w, bh, 0, base, CARD, tags="banner")
        cv.create_rectangle(0, bh, w, h, fill=CARD, outline="", tags="banner")
        cv.create_line(0, bh - 1, w, bh - 1, fill=BORDER, tags="banner")

    def _paint_avatar(self, user: dict | None, letter: str, img=None) -> None:
        cv = self.hero
        cv.delete("avatar")
        self._av_letter = (letter or "?")[:1].upper()
        if img is not None:
            cv.create_image(10, 58, anchor="nw", image=img, tags="avatar")
        else:
            cv.create_oval(10, 58, 62, 110, fill=CRIMSON, outline=BORDER_HI, tags="avatar")
            cv.create_text(36, 84, text=self._av_letter, fill=PINK,
                           font=("Segoe UI", 17, "bold"), tags="avatar")
        cv.create_oval(10, 58, 62, 110, outline=CARD, width=3, tags="avatar")

    # ── badges ──

    def _icon(self, icon_hash: str):
        if icon_hash in self._icon_imgs:
            return self._icon_imgs[icon_hash]
        data = _fetch_image(f"{CDN}/badge-icons/{icon_hash}.png?size=120")
        img = self._photo(data, self.TILE) if data else None
        self._icon_imgs[icon_hash] = img
        return img

    def _paint_badges(self, badges: list[dict]) -> None:
        for widget in self.badge_grid.winfo_children():
            widget.destroy()
        self._badge_tiles = []
        self.p_bcount.config(text=str(len(badges)) if badges else "")

        if not badges:
            tk.Label(self.badge_grid, text="aucun badge", bg=CARD, fg=MUTE,
                     font=("Segoe UI", 8)).pack(anchor="w")
            self.p_badge_caption.config(text="—")
            return

        limit = 30
        for index, badge in enumerate(badges[:limit]):
            row, col = divmod(index, self.PER_ROW)
            tile = tk.Canvas(self.badge_grid, width=self.TILE, height=self.TILE, bg=CARD,
                             highlightthickness=0, cursor="hand2")
            tile.grid(row=row, column=col, padx=(0, 5), pady=(0, 5), sticky="w")
            icon_hash = badge.get("icon") or ""
            img = self._icon(icon_hash) if icon_hash else None
            flag = FLAG_BY_ID.get(_badge_id(badge))
            if img is not None:
                tile.create_image(self.TILE // 2, self.TILE // 2, image=img)
            else:
                glyph = flag[1] if flag else "?"
                tile.create_rectangle(1, 1, self.TILE - 1, self.TILE - 1,
                                      fill="#1D0A12", outline=BORDER_HI)
                tile.create_text(self.TILE // 2, self.TILE // 2, text=glyph,
                                 fill=PINK, font=("Segoe UI", 11))
            desc = badge.get("description") or (flag[0] if flag else "") or badge.get("id") or "badge"
            tile.bind("<Enter>", lambda e, d=desc, t=tile:
                      (self.p_badge_caption.config(text=d, fg=DIM), t.config(bg=SHADOW)))
            tile.bind("<Leave>", lambda e, t=tile:
                      (self.p_badge_caption.config(text="—", fg=MUTE), t.config(bg=CARD)))
            self._badge_tiles.append(tile)

        if len(badges) > limit:
            row, col = divmod(limit, self.PER_ROW)
            more = tk.Canvas(self.badge_grid, width=self.TILE, height=self.TILE, bg=CARD,
                             highlightthickness=0)
            more.grid(row=row, column=col, padx=(0, 5), pady=(0, 5), sticky="w")
            more.create_text(self.TILE // 2, self.TILE // 2, text=f"+{len(badges) - limit}",
                             fill=DIM, font=("Segoe UI", 7))

        self.p_badge_caption.config(text=f"{len(badges)} badge(s)", fg=MUTE)

    def _paint_badge_icon(self, key: str) -> None:
        pair = self.p_rows.get(key)
        if not pair:
            return
        icon = pair[2]
        icon.delete("all")
        img = self._icon(BADGE_ICON[key])
        if img is not None:
            icon.create_image(8, 8, image=img)
        else:
            icon.create_oval(1, 1, 15, 15, fill=CRIMSON, outline="")

    # ── connexion & statut ──

    def _paint_conn(self, state: str, detail: str | None) -> None:
        self._conn = state
        text = CONN_TEXT.get(state, state)
        if detail:
            text = f"{text} {detail}"
        self.p_conn.config(text=text, fg=CONN_COLOR.get(state, MUTE))
        if state == "dead":
            self._status = "offline"
            self._paint_status("offline", None)

    def _paint_status(self, status: str, custom: str | None) -> None:
        if status in ("online", "idle", "dnd", "invisible"):
            self._status = status
        elif self._status in (None, "", "offline"):
            self._status = "online"
        color = STATUS_COLOR.get(self._status, DIM)
        self.p_status.config(text=STATUS_TEXT.get(self._status, self._status), fg=color)
        try:
            self.status_dot.itemconfig(1, fill=color)
        except Exception:
            pass
        self.p_custom.config(text=custom or "")

    def _paint_activity(self, activity: str | None) -> None:
        self.p_activity.config(text=f"joue à {activity}" if activity else "")

    def _connect_gateway(self, token: str) -> None:
        if self.gw is not None:
            self.gw.stop()
            self.gw = None
        if not token:
            self._paint_conn("offline", None)
            return
        self.gw = Gateway(
            token,
            on_state=lambda s, d: self.app._dispatch(lambda: self._paint_conn(s, d)),
            on_ready=lambda u: self.app._dispatch(lambda: self._apply_identity(u)),
            on_presence=lambda s, c, a: self.app._dispatch(
                lambda: (self._paint_status(s, c), self._paint_activity(a))),
        )
        self.gw.start()

    # ── progression ──

    def _paint_bar(self, key: str) -> None:
        pair = self.p_rows.get(key)
        if not pair:
            return
        val_lbl, bar, _ = pair
        bar.delete("all")
        w, h = bar.winfo_width(), bar.winfo_height()
        if w < 4:
            return
        bar.create_rectangle(0, 0, w, h, fill=SHADOW, outline="")
        data = self.progress.get(key) or {}
        value = data.get("value")
        if value is None:
            val_lbl.config(text="inconnu", fg=MUTE)
            return
        thresholds = THRESHOLDS[key]
        target = next((t for t in thresholds if t > value), None)
        if target is None:
            val_lbl.config(text=f"{value:,.0f} · {TIER_NAME[key][thresholds[-1]]} ✓", fg=OK)
            frac = 1.0
        else:
            floor = max([t for t in thresholds if t <= value], default=0)
            frac = max(0.0, min(1.0, (value - floor) / max(1, target - floor)))
            unit = ACTIVITY[key][2]
            reached = TIER_NAME[key].get(floor, "aucun palier")
            val_lbl.config(text=f"{value:,.0f} · {reached} · reste {target - value:,.0f} {unit}",
                           fg=DIM)
        fill_w = max(1, int(w * frac))
        for x in range(fill_w):
            bar.create_line(x, 0, x, h, fill=_mix(CRIMSON, BLOOD, x / max(1, fill_w)))

    def _apply_progress(self, data: dict) -> None:
        for key in ACTIVITY:
            self.progress[key] = data.get(key) or {"value": None, "tier": None}
            self._paint_badge_icon(key)
            self._paint_bar(key)

    def _apply_badge_stats(self, badges: list[dict]) -> None:
        for badge in badges:
            key = BY_ID.get(_badge_id(badge).lower())
            if key is None:
                continue
            current = (self.progress.get(key) or {}).get("value")
            if current not in (None, 0.0):
                continue
            raw = _badge_value(badge)
            value = float(THRESHOLDS[key][-1]) if raw is None else raw
            self.progress[key] = {"value": value, "tier": badge.get("tier")}
            self._paint_bar(key)

    def _refresh_progress(self) -> None:
        token = self.token_var.get().strip()
        if not token:
            return

        def work() -> None:
            stats = fetch_stats_fallback(token)
            data = fetch_badge_progress(token)
            for key in ACTIVITY:
                entry = data.get(key) or {}
                value = stats.get(key)
                if value is None:
                    value = entry.get("value")
                if value is None and entry:
                    tier = entry.get("tier")
                    value = float(THRESHOLDS[key][-1]) if tier == len(THRESHOLDS[key]) else 0.0
                data[key] = {"value": value, "tier": entry.get("tier")}
            self.app._dispatch(lambda: self._apply_progress(data))

        threading.Thread(target=work, daemon=True).start()

    # ── profil ──

    def _apply_identity(self, user: dict | None) -> None:
        if not user:
            self.name_lbl.config(text="non connecté")
            self.meta_lbl.config(text="token requis")
            self._draw_avatar(None)
            self._clear_profile()
            return
        name = user.get("global_name") or user.get("username") or "?"
        self.name_lbl.config(text=name)
        self.meta_lbl.config(text=f"id {user.get('id', '?')}")
        self._load_profile(user)

    def _clear_profile(self) -> None:
        self._av_img = None
        self._av_small = None
        self._bn_img = None
        self._status = "offline"
        self._paint_banner(None)
        self._paint_avatar(None, "?")
        self._draw_avatar(None)
        self.p_name.config(text="non connecté")
        self.p_handle.config(text="—")
        self.p_pronouns.config(text="")
        self.p_accounts.config(text="")
        self._paint_status("offline", None)
        self._paint_activity(None)
        self.p_bio.config(text="—")
        self.p_meta.config(text="—")
        self.p_nitro.pack_forget()
        self._paint_badges([])
        for key in ACTIVITY:
            self.progress[key] = {"value": None, "tier": None}
            self._paint_badge_icon(key)
            self._paint_bar(key)

    def _load_profile(self, user: dict) -> None:
        uid = user.get("id", "")
        token = self.token_var.get().strip()
        guild_id = self.guild_var.get().strip()

        def work() -> None:
            props = ""
            if self.app.session is not None:
                props = self.app.session.super_props
            data = fetch_profile(token, uid, props, guild_id) or {}
            merged = dict(user)
            merged.update(data.get("user") or {})
            prof = data.get("user_profile") or {}
            raw_badges = [b for b in (data.get("badges") or []) if isinstance(b, dict)]
            seen: set[str] = set()
            badges: list[dict] = []
            for badge in raw_badges:
                bid = _badge_id(badge) or badge.get("icon") or ""
                if bid in seen:
                    continue
                seen.add(bid)
                badges.append(badge)
            flags = int(merged.get("public_flags") or 0)
            for bit, (fid, label, _) in FLAGS.items():
                if flags & bit and fid not in seen:
                    seen.add(fid)
                    badges.append({"id": fid, "description": label})

            av = merged.get("avatar")
            bn = prof.get("banner") or merged.get("banner")
            av_bytes = bn_bytes = None
            if av:
                ext = "gif" if str(av).startswith("a_") else "png"
                av_bytes = _fetch_image(f"{CDN}/avatars/{uid}/{av}.{ext}?size=104")
            if bn:
                ext = "gif" if str(bn).startswith("a_") else "png"
                bn_bytes = _fetch_image(f"{CDN}/banners/{uid}/{bn}.{ext}?size=480")

            self.app._dispatch(
                lambda: self._paint_profile(merged, prof, badges, av_bytes, bn_bytes))

        threading.Thread(target=work, daemon=True).start()

    def _paint_profile(self, user: dict, prof: dict, badges: list[dict],
                       av_bytes: bytes | None, bn_bytes: bytes | None) -> None:
        name = user.get("global_name") or user.get("username") or "?"
        self._av_img = self._photo(av_bytes, 52, circle=True)
        self._av_small = self._photo(av_bytes, 34, circle=True)
        self._bn_img = self._photo(bn_bytes, max(200, self.banner_cv.winfo_width()), fill=True)

        theme = prof.get("theme_colors")
        accent = prof.get("accent_color") if isinstance(prof.get("accent_color"), int) else None
        if accent is None and isinstance(theme, list) and theme and isinstance(theme[0], int):
            accent = theme[0]
        self._