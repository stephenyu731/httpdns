import logging
import threading
import time
from collections import defaultdict

from fastapi import Depends, FastAPI, HTTPException, Query, Request

from . import config
from .auth import require_client
from .dns_lookup import (
    LookupResult,
    lookup,
    normalize_client_ip,
    normalize_dns_server,
    normalize_host,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("hdns")

# 不暴露 /docs、/redoc、openapi.json
app = FastAPI(title="hdns", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


_rate_lock = threading.Lock()
_rate_hits: dict[str, list[float]] = defaultdict(list)
_RATE_WINDOW = 60.0


def _enforce_rate_limit(client: dict) -> None:
    if config.RATE_LIMIT_PER_MIN <= 0:
        return
    now = time.monotonic()
    with _rate_lock:
        hits = _rate_hits[client["name"]]
        cutoff = now - _RATE_WINDOW
        while hits and hits[0] <= cutoff:
            hits.pop(0)
        if len(hits) >= config.RATE_LIMIT_PER_MIN:
            raise HTTPException(
                status_code=429,
                detail="rate limit exceeded",
                headers={"Retry-After": "60"},
            )
        hits.append(now)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/v1/resolve")
def resolve(
    host: str = Query(..., max_length=253),
    qtype: str = Query("A", alias="type", max_length=8),
    client_ip: str | None = Query(None, max_length=45),
    dns: str | None = Query(None, max_length=45),
    client: dict = Depends(require_client),
):
    started = time.monotonic()
    _enforce_rate_limit(client)

    rdtype = qtype.upper()
    if rdtype not in config.ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail="unsupported record type")

    try:
        qname = normalize_host(host)
        src_ip = normalize_client_ip(client_ip)
        dns_server = normalize_dns_server(dns)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    dns_label = dns_server or "default"

    try:
        result: LookupResult = lookup(qname, rdtype, src_ip, dns_server)
    except TimeoutError:
        log.warning(
            "upstream timeout client=%s host=%s type=%s dns=%s",
            client["name"], qname, rdtype, dns_label,
        )
        raise HTTPException(status_code=504, detail="upstream timeout")
    except RuntimeError:
        log.exception(
            "upstream error client=%s host=%s type=%s dns=%s",
            client["name"], qname, rdtype, dns_label,
        )
        raise HTTPException(status_code=502, detail="upstream failure")

    if result.rcode not in ("NOERROR", "NXDOMAIN"):
        log.error(
            "upstream rcode=%s client=%s host=%s dns=%s",
            result.rcode, client["name"], qname, dns_label,
        )
        raise HTTPException(status_code=502, detail="upstream failure")

    elapsed_ms = round((time.monotonic() - started) * 1000, 1)
    log.info(
        "resolve client=%s host=%s type=%s dns=%s rcode=%s ttl=%s ips=%d ecs=%s ms=%s",
        client["name"], qname, rdtype, dns_label, result.rcode, result.ttl,
        len(result.ips), bool(src_ip), elapsed_ms,
    )

    return {
        "host": qname,
        "type": rdtype,
        "rcode": result.rcode,
        "ttl": result.ttl,
        "ips": result.ips,
        "records": result.records,
    }
