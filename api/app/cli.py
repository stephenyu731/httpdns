import argparse
import datetime
import hashlib
import json
import os
import secrets
import sys

from . import config


def _load() -> dict:
    if not config.CLIENTS_FILE.exists():
        return {"clients": []}
    return json.loads(config.CLIENTS_FILE.read_text(encoding="utf-8"))


def _save(data: dict) -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = config.CLIENTS_FILE.with_name(config.CLIENTS_FILE.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, config.CLIENTS_FILE)


def _new_token() -> str:
    return "hdns_" + secrets.token_urlsafe(32)


def _find(data: dict, name: str):
    for item in data["clients"]:
        if item.get("name") == name:
            return item
    return None


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)

    add = sub.add_parser("add-client", help="create a client and print its token once")
    add.add_argument("--name", required=True)
    add.add_argument("--note", default="")

    lst = sub.add_parser("list", help="list clients")
    lst.add_argument("--json", action="store_true", dest="as_json")

    for command, help_text in (
        ("disable", "disable a client"),
        ("enable", "enable a client"),
        ("rotate", "rotate a client token and print the new token once"),
    ):
        p = sub.add_parser(command, help=help_text)
        p.add_argument("--name", required=True)

    args = parser.parse_args(argv)
    data = _load()

    if args.cmd == "add-client":
        if _find(data, args.name):
            sys.exit(f"client already exists: {args.name}")
        token = _new_token()
        data["clients"].append(
            {
                "name": args.name,
                "token_sha256": hashlib.sha256(token.encode("utf-8")).hexdigest(),
                "enabled": True,
                "note": args.note,
                "created_at": datetime.datetime.now(
                    datetime.timezone.utc
                ).isoformat(timespec="seconds"),
            }
        )
        _save(data)
        print(token)
        return

    if args.cmd == "list":
        if args.as_json:
            safe = [
                {k: v for k, v in item.items() if k != "token_sha256"}
                for item in data["clients"]
            ]
            print(json.dumps(safe, indent=2, ensure_ascii=False))
        else:
            for item in data["clients"]:
                print(
                    f"{item['name']}\tenabled={item.get('enabled', True)}\t"
                    f"created={item.get('created_at', '')}"
                )
        return

    client = _find(data, args.name)
    if client is None:
        sys.exit(f"client not found: {args.name}")

    if args.cmd == "enable":
        client["enabled"] = True
        _save(data)
        print(f"enabled: {client['name']}")
    elif args.cmd == "disable":
        client["enabled"] = False
        _save(data)
        print(f"disabled: {client['name']}")
    elif args.cmd == "rotate":
        token = _new_token()
        client["token_sha256"] = hashlib.sha256(token.encode("utf-8")).hexdigest()
        client["enabled"] = True
        _save(data)
        print(token)


if __name__ == "__main__":
    main()
