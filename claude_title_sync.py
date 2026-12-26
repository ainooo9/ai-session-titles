# -*- coding: utf-8 -*-
"""Sync Claude Code session custom-title to the current Orca tab.

Triggered by Claude Code hooks (SessionStart / Stop). Reads hook JSON from stdin,
finds the latest {"type": "custom-title", "customTitle": "..."} record in
transcript_path, and mirrors dated titles to Orca via orca_title.sync_orca_title().
Never modifies Claude's transcript file and never raises to block Claude turns.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import orca_title  # noqa: E402
import title_config  # noqa: E402

DATED = title_config.ANY_DATED_RE


def extract_latest_custom_title(transcript_path: str) -> str | None:
    if not transcript_path or not os.path.isfile(transcript_path):
        return None
    latest = None
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if "custom-title" not in line and "customTitle" not in line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if obj.get("type") == "custom-title":
                    val = (obj.get("customTitle") or "").strip()
                    if val:
                        latest = val
    except OSError:
        return None
    return latest


def process_event(event: dict, *, sync_fn=None) -> dict:
    transcript_path = (event.get("transcript_path") or event.get("transcriptPath") or "").strip()
    title = extract_latest_custom_title(transcript_path)
    if not title or not DATED.match(title):
        return {"status": "skipped", "reason": "no_dated_custom_title"}
    fn = sync_fn or orca_title.sync_orca_title
    return fn(title)


def main() -> int:
    try:
        raw = sys.stdin.read()
        event = json.loads(raw) if raw.strip() else {}
        if isinstance(event, dict):
            process_event(event)
    except Exception as err:
        title_config.log_event("claude_title_sync", f"hook error: {err}")
    print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
