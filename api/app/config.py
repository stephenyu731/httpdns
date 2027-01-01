import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("HDNS_DATA_DIR", "/app/data"))
CLIENTS_FILE = DATA_DIR / "clients.json"

UNBOUND_HOST = os.environ.get("HDNS_UNBOUND_HOST", "127.0.0.1")
UNBOUND_PORT = int(os.environ.get("HDNS_UNBOUND_PORT", "53"))
DNS_TIMEOUT = float(os.environ.get("HDNS_DNS_TIMEOUT", "2.0"))

RATE_LIMIT_PER_MIN = int(os.environ.get("HDNS_RATE_LIMIT_PER_MIN", "120"))
TTL_MIN = int(os.environ.get("HDNS_TTL_MIN", "30"))
TTL_MAX = int(os.environ.get("HDNS_TTL_MAX", "3600"))
ALLOW_PRIVATE_DNS = os.environ.get("HDNS_ALLOW_PRIVATE_DNS", "0").lower() in {
    "1", "true", "yes", "on",
}

ALLOWED_TYPES = {
    "A", "AAAA", "CNAME", "TXT", "MX", "NS", "SRV", "PTR", "CAA",
}
