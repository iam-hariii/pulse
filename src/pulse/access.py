"""Account and request controls for a single Pulse server process."""

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from collections import OrderedDict
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.@-]{1,100}$")]


class Account(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    role: Literal["viewer", "reviewer", "producer"]
    digest: str = Field(pattern="^[a-f0-9]{64}$")


def accounts():
    path = os.environ.get("PULSE_ACCOUNTS_FILE")
    if path is None and os.environ.get("PULSE_LOCAL_DEMO") == "1":
        return None
    if not path:
        raise RuntimeError("Set PULSE_ACCOUNTS_FILE or explicitly enable PULSE_LOCAL_DEMO=1")
    users = TypeAdapter(dict[Name, Account]).validate_json(Path(path).read_bytes())
    if not users:
        raise ValueError("No accounts configured")
    return users


def authenticate(header, users):
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "basic" or len(value) > 512:
        return None
    try:
        name, token = base64.b64decode(value, validate=True).decode("ascii").split(":", 1)
    except ValueError:
        return None
    account = users.get(name)
    matches = hmac.compare_digest(
        hashlib.sha256(token.encode()).hexdigest(), account.digest if account else "0" * 64
    )
    return name if matches and account and len(token) >= 32 else None


def permitted(role, method, path):
    if method == "GET":
        return role in ("viewer", "reviewer") and path in (
            "/",
            "/api/session",
            "/api/reviews",
            "/api/windows",
        )
    return method == "POST" and (role, path) in (
        ("reviewer", "/api/reviews"),
        ("producer", "/api/events"),
    )


class Limits:
    def __init__(self):
        self.buckets = OrderedDict()

    def allow(self, key, limit):
        now = time.monotonic()
        start, count = self.buckets.pop(key, (now, 0))
        if now - start >= 60:
            start, count = now, 0
        self.buckets[key] = (start, count + 1)
        if len(self.buckets) > 4096:
            self.buckets.popitem(last=False)
        return count < limit


def main():
    parser = argparse.ArgumentParser(description="Generate a random Pulse account token once.")
    parser.add_argument("name")
    parser.add_argument("role", choices=["viewer", "reviewer", "producer"])
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    name = TypeAdapter(Name).validate_python(args.name)
    users = json.loads(args.file.read_bytes()) if args.file.exists() else {}
    TypeAdapter(dict[Name, Account]).validate_python(users)
    if name in users:
        parser.error("Account already exists")
    token = secrets.token_urlsafe(32)
    users[name] = {"role": args.role, "digest": hashlib.sha256(token.encode()).hexdigest()}
    temp = args.file.with_suffix(".tmp-" + secrets.token_hex(6))
    with temp.open("x", encoding="utf8") as out:
        json.dump(users, out, indent=2)
    temp.replace(args.file)
    print("Save this token in your password manager. It will not be shown again.")
    print(token)


if __name__ == "__main__":
    main()
