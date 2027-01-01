import hashlib
import json
import threading
from pathlib import Path

from fastapi import Header, HTTPException

from . import config

_lock = threading.Lock()
_cache = {"mtime_ns": None, "clients": {}}


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def load_clients(path: Path) -> dict:
    """回傳 token_sha256 -> client 物件的映射；檔案變更時自動重讀。"""
    with _lock:
        mtime = path.stat().st_mtime_ns
        if _cache["mtime_ns"] != mtime:
            raw = json.loads(path.read_text(encoding="utf-8"))
            clients = {}
            for item in raw.get("clients", []):
                if item.get("enabled", True) and item.get("token_sha256"):
                    clients[item["token_sha256"]] = item
            _cache["clients"] = clients
            _cache["mtime_ns"] = mtime
        return _cache["clients"]


def require_client(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=401,
            detail="missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = authorization[7:].strip()
    try:
        clients = load_clients(config.CLIENTS_FILE)
    except FileNotFoundError:
        raise HTTPException(status_code=503, detail="token store not initialised")
    except Exception:
        raise HTTPException(status_code=503, detail="token store unavailable")

    client = clients.get(token_hash(token))
    if client is None:
        raise HTTPException(
            status_code=401,
            detail="invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return client
