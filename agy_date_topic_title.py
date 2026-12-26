# -*- coding: utf-8 -*-
"""Roll a stale Antigravity conversation date forward and mirror dated titles to Orca.

Cross-platform Antigravity PreInvocation / SessionStart hook:
- Reads timezone & settings from sibling config.json (or SESSION_TITLES_CONFIG).
- Always bypasses system proxy when talking to local ANTIGRAVITY_LS_ADDRESS.
- Preserves topic text verbatim; only rolls YYYY-MM-DD forward when older than today.
- Never raises or blocks Antigravity turns.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import orca_title  # noqa: E402
import title_config  # noqa: E402

DATED = title_config.ANY_DATED_RE
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def current_today(cfg: dict | None = None) -> str:
    return title_config.today_str(cfg)


def refreshed_title(title: str | None, today: str) -> str | None:
    match = DATED.match((title or "").strip())
    if not match or match.group(1) >= today:
        return None
    return f"{today} {match.group(2).strip()}"


def post(address: str, token: str, method: str, payload: dict) -> dict:
    request = urllib.request.Request(
        f"http://{address}/product.v1.ConversationService/{method}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": token,
        },
        method="POST",
    )
    with _DIRECT_OPENER.open(request, timeout=5) as response:
        body = response.read().decode("utf-8")
    return json.loads(body) if body.strip() else {}


def conversation_of(payload: dict) -> dict:
    if isinstance(payload, dict) and ("annotations" in payload or "metadata" in payload):
        return payload
    if isinstance(payload, dict):
        return payload.get("conversation") or {}
    return {}


def handle_hook(event: dict, *, post_fn=None, sync_fn=None, today: str | None = None, cfg: dict | None = None) -> dict:
    if event.get("hookEventName") not in (None, "PreInvocation", "SessionStart"):
        return {"status": "ignored"}
    conversation_id = event.get("conversationId") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID")
    address = os.environ.get("ANTIGRAVITY_LS_ADDRESS")
    token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN")
    if not conversation_id or not address or not token:
        return {"status": "missing_env"}

    c = cfg or title_config.load_config()
    do_post = post_fn or post
    do_sync = sync_fn or (lambda t: orca_title.sync_orca_title(t, cfg=c))

    payload = do_post(address, token, "GetConversation", {"conversationId": conversation_id})
    conversation = conversation_of(payload)
    title = ((conversation.get("annotations") or {}).get("title") or "").strip()
    day = today or current_today(c)
    updated = refreshed_title(title, day)
    if updated and updated != title:
        do_post(address, token, "UpdateConversation", {
            "conversationId": conversation_id,
            "annotations": {"title": updated},
        })
    shown = updated or title
    sync_res = {"status": "skipped"}
    if DATED.match(shown or ""):
        try:
            sync_res = do_sync(shown)
        except Exception as err:
            title_config.log_event("agy_date_topic_title", f"sync_orca_title failed: {err}", cfg=c)
    return {"status": "ok", "title": shown, "rolled": bool(updated and updated != title), "orca": sync_res}


def main() -> int:
    try:
        raw = sys.stdin.read()
        event = json.loads(raw) if raw.strip() else {}
        if isinstance(event, dict):
            handle_hook(event)
    except Exception as err:
        title_config.log_event("agy_date_topic_title", f"hook error: {err}")
    print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
