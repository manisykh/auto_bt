from __future__ import annotations

import json
import os
import urllib.request

try:
    from instance_config import current_role
except ModuleNotFoundError:
    from .instance_config import current_role


def webhook_url() -> str:
    role = current_role()
    if role == "research":
        return os.getenv("DISCORD_WEBHOOK_URL_RESEARCH") or os.getenv("DISCORD_WEBHOOK_URL", "")
    return os.getenv("DISCORD_WEBHOOK_URL_LIVE") or os.getenv("DISCORD_WEBHOOK_URL", "")


def send_discord_message(content: str) -> tuple[bool, str]:
    url = webhook_url()
    if not url:
        return False, "webhook missing"

    payload = json.dumps({"content": content}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= getattr(resp, "status", 200) < 300, f"http {getattr(resp, 'status', 200)}"
    except Exception as exc:
        return False, str(exc)
