# -*- coding: utf-8 -*-
"""Portable Hermes title policy. Uses the active agent with zero extra model calls.

Cross-platform (Windows msvcrt + macOS/Linux fcntl file locking via title_config),
configurable categories & timezone from config.json, and automatic Orca tab mirroring.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import orca_title  # noqa: E402
import title_config  # noqa: E402

LOG = logging.getLogger(__name__)
TIMEZONE = title_config.get_timezone()
TOOL_NAME = "set_date_topic_title"


def initial_desktop_title(message):
    """Match desktop first-message fallback, conservatively."""
    text = re.sub(r"[#*_`~\[\]()]", "", str(message).strip())
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= 50:
        return text
    title = ""
    for word in text.split(" "):
        candidate = (title + " " + word).strip()
        if len(candidate) > 45:
            break
        title = candidate
    return title or text[:45] + "..."


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def default_sync(title):
    try:
        orca_title.sync_orca_title(title)
    except Exception:
        LOG.warning("Orca title sync skipped")


class TitlePolicy:
    def __init__(self, home, enabled_since, now=None, sync=None, cfg=None, db_factory=None, session_env_fn=None):
        self.home = Path(home)
        self.enabled_since = enabled_since
        self.cfg = cfg or title_config.load_config()
        self.tz = title_config.get_timezone(self.cfg)
        self.max_round = int(self.cfg.get("max_review_round", 10))
        self.now = now or (lambda: datetime.now(self.tz))
        self.sync = default_sync if sync is None else sync
        self._db_factory = db_factory
        self._session_env_fn = session_env_fn
        self.state_path = self.home / "date-topic-title" / "state.json"
        self.cache_path = self.home / "desktop" / "sessions.json"

    def publish(self, title):
        if not self.sync or not title:
            return
        try:
            self.sync(title)
        except Exception:
            LOG.warning("Orca title sync skipped")

    def current_day(self):
        return self.now().date().isoformat()

    def refresh_stale_title(self, db, session_id, title, entry=None):
        """Replace a title date before today. Keep the topic and do not create naming state."""
        match = re.match(r"^(\d{4}-\d{2}-\d{2})\s+(\S.*)$", (title or "").strip())
        if not match:
            return title or ""
        today = self.current_day()
        if match.group(1) >= today:
            if entry is not None and entry.get("date", today) < today:
                entry["date"] = today
            self.publish(title)
            return title
        topic = match.group(2).strip()
        new_title = f"{today} {topic}"
        conflict = db.get_session_by_title(new_title)
        if conflict is not None and conflict["id"] != session_id:
            new_title = f"{new_title} {hashlib.sha256(session_id.encode()).hexdigest()[:6]}"
        saved_expected = entry.get("expected_title") if entry else None
        saved_cache = entry.get("expected_cache") if entry else None
        holder = entry if entry is not None else {"manual": False}
        holder["expected_title"] = title
        holder["expected_cache"] = saved_cache or title
        if not db.set_session_title(session_id, new_title):
            return title
        result = self.update_cache(session_id, holder, new_title)
        if result == "manual_cache_title_preserved":
            db.set_session_title(session_id, title)
            if entry is not None:
                entry["manual"] = True
                entry["expected_title"] = saved_expected
                entry["expected_cache"] = saved_cache
            return title
        if entry is not None:
            entry["date"] = today
            entry["expected_title"] = new_title
            if result == "updated":
                entry["expected_cache"] = new_title
        self.publish(new_title)
        return new_title

    @contextmanager
    def locked_state(self):
        with title_config.file_lock(self.state_path.with_suffix(".lock"), timeout=5.0):
            state = {}
            if self.state_path.exists():
                state = json.loads(self.state_path.read_text(encoding="utf-8"))
            yield state
            write_json(self.state_path, state)

    def database(self):
        if self._db_factory is not None:
            return self._db_factory(self.home / "state.db")
        from hermes_state import SessionDB

        return SessionDB(self.home / "state.db")

    def current_session_id(self):
        if self._session_env_fn is not None:
            return self._session_env_fn("HERMES_SESSION_ID")
        from gateway.session_context import get_session_env

        return get_session_env("HERMES_SESSION_ID")

    def cache(self):
        if not self.cache_path.exists():
            return None, {"sessions": [], "lastSync": 0}
        raw = self.cache_path.read_bytes()
        return raw, json.loads(raw.decode("utf-8-sig"))

    @staticmethod
    def cached_entry(cache, session_id):
        return next((row for row in cache["sessions"] if row["id"] == session_id), None)

    def unchanged(self, db, session_id, entry):
        if db.get_session_title(session_id) != entry["expected_title"]:
            return False
        _, cache = self.cache()
        cached = self.cached_entry(cache, session_id)
        return cached is None or cached["title"] in {
            entry["expected_title"],
            entry["expected_cache"],
        }

    def finish_pending(self, db, session_id, entry):
        """Recover a committed native rename after a cache failure or crash."""
        title = entry.get("pending_title")
        if not title:
            return "none"
        actual = db.get_session_title(session_id)
        if actual != title:
            if actual == entry["expected_title"]:
                entry.pop("pending_title", None)
                return "not_committed"
            entry["manual"] = True
            return "manual_title_preserved"
        result = self.update_cache(session_id, entry, title)
        if result in {"updated", "database_will_supply_first_cache"}:
            entry["expected_title"] = title
            entry["reviewed"] = entry.get("pending_round", entry["round"])
            entry.pop("pending_title", None)
        return result

    def before_turn(self, session_id, user_message, conversation_history,
                    is_first_turn=False, platform="", **kwargs):
        if not session_id or not str(user_message).strip():
            return None
        if platform in {"tool", "cron", "subagent", "delegate"}:
            return None
        db = self.database()
        try:
            row = db.get_session(session_id)
            if not row or row["source"] in {"tool", "cron", "subagent", "delegate"}:
                return None
            with self.locked_state() as state:
                entry = state.get(session_id)
                if entry is None:
                    parent = db.get_session(row["parent_session_id"]) if row["parent_session_id"] else None
                    previous = state.get(row["parent_session_id"])
                    if parent and parent["end_reason"] == "compression" and previous:
                        entry = dict(previous)
                        entry["expected_title"] = row["title"]
                        entry["expected_cache"] = row["title"]
                        entry["ticket"] = ""
                    elif parent or not is_first_turn or row["started_at"] < self.enabled_since or row["title"]:
                        self.refresh_stale_title(db, session_id, row["title"] or "", None)
                        return None
                    else:
                        _, cache = self.cache()
                        cached = self.cached_entry(cache, session_id)
                        initial_titles = {None, "", "New conversation", "新对话", "新会话", initial_desktop_title(user_message)}
                        if cached and cached["title"] not in initial_titles:
                            return None
                        entry = {
                            "date": datetime.fromtimestamp(row["started_at"], self.tz).date().isoformat(),
                            "round": 0,
                            "fingerprint": "",
                            "reviewed": 0,
                            "expected_title": None,
                            "expected_cache": cached["title"] if cached else None,
                            "ticket": "",
                            "manual": False,
                        }
                    state[session_id] = entry
                if row["title"]:
                    self.refresh_stale_title(db, session_id, row["title"], entry)
                if entry["manual"] or entry["round"] > self.max_round:
                    return None
                recovery = self.finish_pending(db, session_id, entry)
                if recovery == "busy_retry_next_turn":
                    LOG.warning("Date title cache remains busy; pending update retained")
                    return None
                if not self.unchanged(db, session_id, entry):
                    entry["manual"] = True
                    return None
                user_history = [m.get("content") for m in conversation_history if m.get("role") == "user"]
                fingerprint = hashlib.sha256(json.dumps(
                    [session_id, user_history, user_message], ensure_ascii=False, sort_keys=True
                ).encode("utf-8")).hexdigest()
                if fingerprint != entry["fingerprint"]:
                    entry["round"] += 1
                    entry["fingerprint"] = fingerprint
                    entry["ticket"] = uuid.uuid4().hex
                turn = entry["round"]
                if turn > self.max_round or entry["reviewed"] == turn:
                    return None
                if turn == 2 and not (entry["expected_title"] or "").endswith(("新话题待展开", "待明确主题")):
                    return None

                sep = self.cfg.get("separator") or "｜"
                cats_text = "、".join(self.cfg["categories"])
                abbrs = "/".join(self.cfg.get("keep_abbreviations") or [])
                abbr_hint = f"保留常见英文缩写如{abbrs}" if abbrs else "保留常见英文缩写"
                return {"context": (
                    f"[本机会话标题规则] 这是第{turn}轮真实用户消息。回复前必须调用 {TOOL_NAME}，"
                    f"ticket={entry['ticket']}。按「大分类{sep}细分任务」（分隔符{sep}，{abbr_hint}）归纳简短主题。"
                    f"大分类只能从以下固定短词选一：{cats_text}。"
                    f"topic 参数只填「大分类{sep}细分任务」，程序自动加当天日期并同步Orca标签。标题已准确就传原主题完成复核。"
                    "只有问候时可用‘新话题待展开’。避免私人信息和未取得的结果。"
                    f"首次拟暂名，第3轮及4至{self.max_round}轮修正匹配度，第{self.max_round}轮后停止自动修改主题。"
                    "继续使用时，早于今天的日期会改成今天，主题保持不变。"
                    f"今天的日期为{entry['date']}，当前标题为{entry['expected_title'] or '尚未命名'}。"
                )}
        finally:
            db.close()

    def set_title(self, args, **kwargs):
        topic = args.get("topic", "")
        ticket = args.get("ticket", "")
        if not isinstance(topic, str):
            return json.dumps({"ok": False, "error": "主题必须是字符串"}, ensure_ascii=False)
        topic = topic.strip()
        topic = re.sub(r"^\d{4}-\d{2}-\d{2}\s+", "", topic)
        if not re.search(r"[\u3400-\u9fffA-Za-z0-9]", topic) or len(topic) > 60 or "\n" in topic or "\r" in topic:
            return json.dumps({"ok": False, "error": "主题须为1至60字的单行短标题"}, ensure_ascii=False)
        db = self.database()
        try:
            with self.locked_state() as state:
                found = [(sid, e) for sid, e in state.items() if e["ticket"] == ticket and ticket]
                if len(found) != 1:
                    return json.dumps({"ok": False, "error": "当前轮次的标题凭证无效"}, ensure_ascii=False)
                session_id, entry = found[0]
                if self.current_session_id() != session_id:
                    return json.dumps({"ok": False, "error": "当前Agent会话与标题凭证不匹配"}, ensure_ascii=False)
                recovery = self.finish_pending(db, session_id, entry)
                if recovery == "busy_retry_next_turn":
                    return json.dumps({"ok": False, "error": "缓存忙，保留同一ticket重试"}, ensure_ascii=False)
                if entry["manual"] or entry["round"] > self.max_round or not self.unchanged(db, session_id, entry):
                    entry["manual"] = True
                    return json.dumps({"ok": False, "error": "标题已由用户接管或自动复核已结束"}, ensure_ascii=False)
                entry["date"] = self.current_day()
                base_title = f"{entry['date']} {topic}"
                if entry["reviewed"] == entry["round"]:
                    return json.dumps({"ok": True, "title": entry["expected_title"], "status": "already_reviewed"}, ensure_ascii=False)
                title = base_title
                digest = hashlib.sha256(session_id.encode()).hexdigest()
                for length in (6, 12, 16):
                    conflict = db.get_session_by_title(title)
                    if conflict is None or conflict["id"] == session_id:
                        break
                    title = base_title + " " + digest[:length]
                entry["pending_title"] = title
                entry["pending_round"] = entry["round"]
                write_json(self.state_path, state)
                if not db.set_session_title(session_id, title):
                    return json.dumps({"ok": False, "error": "会话不存在"}, ensure_ascii=False)
                cache_updated = self.finish_pending(db, session_id, entry)
                if not entry.get("pending_title") and not entry["manual"]:
                    self.publish(title)
                return json.dumps({
                    "ok": not entry.get("pending_title") and not entry["manual"],
                    "title": title,
                    "round": entry["round"],
                    "desktop_cache": cache_updated,
                    "display": "桌面会话列表重新进入后读取缓存",
                }, ensure_ascii=False)
        finally:
            db.close()

    def update_cache(self, session_id, entry, title):
        for _ in range(3):
            raw, cache = self.cache()
            cached = self.cached_entry(cache, session_id)
            if cached is None:
                return "database_will_supply_first_cache"
            if cached["title"] not in {entry["expected_cache"], entry["expected_title"], title}:
                entry["manual"] = True
                return "manual_cache_title_preserved"
            cached["title"] = title
            if self.cache_path.read_bytes() != raw:
                continue
            write_json(self.cache_path, cache)
            entry["expected_cache"] = title
            return "updated"
        return "busy_retry_next_turn"


def register_policy(ctx, home, enabled_since):
    policy = TitlePolicy(home, enabled_since)

    def before_turn(**kwargs):
        try:
            return policy.before_turn(**kwargs)
        except Exception as error:
            LOG.warning("Date title hook skipped (%s)", type(error).__name__)
            return None

    ctx.register_hook("pre_llm_call", before_turn)
    ctx.register_tool(
        name=TOOL_NAME,
        toolset="date_topic_title",
        schema={
            "name": TOOL_NAME,
            "description": "按本轮统一分类规则（大分类｜细分任务，不含日期）更新或确认当前会话标题，使用本轮注入的ticket。",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "minLength": 1, "maxLength": 60},
                    "ticket": {"type": "string", "pattern": "^[a-f0-9]{32}$"},
                },
                "required": ["topic", "ticket"],
                "additionalProperties": False,
            },
        },
        handler=policy.set_title,
    )
