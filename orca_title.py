# -*- coding: utf-8 -*-
"""Sync the current AI agent's dated title onto its running Orca tab.

Cross-platform (Windows / macOS / Linux), zero third-party dependencies,
zero hardcoded personal paths. Reads optional config.json via title_config.py.
If not running inside Orca, safely returns {"status": "skipped"}.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import title_config  # noqa: E402

DATED = title_config.ANY_DATED_RE
CREATE_NO_WINDOW = 0x08000000


def orca_executable(cfg: dict | None = None) -> str | None:
    return title_config.detect_orca_cli(cfg)


def command_for(title: str | None, cfg: dict | None = None) -> list[str] | None:
    """Return the Orca rename command, or None when this process is not inside Orca."""
    if os.environ.get("ORCA_TITLE_SYNC") == "0":
        return None
    c = cfg or title_config.load_config()
    if c.get("enable_orca_sync") is False:
        return None
    clean_title = (title or "").strip()
    if not clean_title or any(ch in clean_title for ch in "\r\n\x00"):
        return None
    orca = orca_executable(c)
    if not orca:
        return None
    handle = (os.environ.get("ORCA_TERMINAL_HANDLE") or "").strip()
    if handle:
        return [orca, "terminal", "rename", "--terminal", handle, "--title", clean_title, "--json"]
    if os.environ.get("ORCA_AGENT_LAUNCH") or os.environ.get("ORCA_TAB_ID"):
        return [orca, "chat", "rename", "--name", clean_title, "--json"]
    return None


def sync_orca_title(title: str | None, runner=None, cfg: dict | None = None) -> dict:
    c = cfg or title_config.load_config()
    command = command_for(title, cfg=c)
    if command is None:
        return {"status": "skipped"}
    run = runner or subprocess.run
    env = os.environ.copy()
    existing_np = env.get("NO_PROXY") or env.get("no_proxy") or ""
    if "127.0.0.1" not in existing_np:
        np_val = ",".join(x for x in [existing_np, "127.0.0.1", "localhost"] if x)
        env["NO_PROXY"] = np_val
        env["no_proxy"] = np_val
    kwargs: dict = {
        "capture_output": True,
        "text": True,
        "timeout": 8,
        "encoding": "utf-8",
        "errors": "replace",
        "env": env,
    }
    if os.name == "nt":
        kwargs["creationflags"] = CREATE_NO_WINDOW
    try:
        completed = run(command, **kwargs)
    except Exception as error:
        title_config.log_event("orca_title", f"error ({title}): {error}", cfg=c)
        return {"status": "error", "message": str(error)}
    if getattr(completed, "returncode", 1) != 0:
        detail = (getattr(completed, "stderr", "") or getattr(completed, "stdout", "") or "").strip()
        title_config.log_event("orca_title", f"nonzero ({title}): {detail[:200]}", cfg=c)
        return {"status": "error", "message": detail[:300]}
    return {"status": "renamed", "title": (title or "").strip()}


def codex_title(cfg: dict | None = None) -> str | None:
    """Read the current Codex thread's dated title from any detected Codex state DB."""
    thread = (os.environ.get("CODEX_THREAD_ID") or "").strip()
    if not thread:
        return None
    c = cfg or title_config.load_config()
    homes = title_config.detect_codex_homes(c)
    for home_dir in homes:
        db = home_dir / "state_5.sqlite"
        if not db.is_file():
            continue
        uri = f"file:{db.as_posix()}?mode=ro"
        try:
            connection = sqlite3.connect(uri, uri=True)
            try:
                row = connection.execute(
                    "SELECT title, name FROM threads WHERE id = ?",
                    (thread,),
                ).fetchone()
            finally:
                connection.close()
        except sqlite3.Error:
            continue
        if not row:
            continue
        for value in row:
            text = (value or "").strip()
            if DATED.match(text):
                return text
    return None


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Sync dated agent session title to Orca tab.")
    parser.add_argument("--title", help="Explicit dated title to push to Orca")
    parser.add_argument("--from-codex", action="store_true", help="Read title from Codex state DB")
    parser.add_argument("--config", help="Optional path to config.json")
    args = parser.parse_args(argv)
    cfg = title_config.load_config(args.config)
    title = codex_title(cfg=cfg) if args.from_codex else args.title
    print(json.dumps(sync_orca_title(title, cfg=cfg), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
