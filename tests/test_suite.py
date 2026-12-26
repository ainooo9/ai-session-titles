# -*- coding: utf-8 -*-
"""Comprehensive standalone unit & clean-room integration test suite.

Runs on Windows, macOS, and Linux with Python 3.9+ standard library only.
Usage:
  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import agy_date_topic_title  # noqa: E402
import claude_title_sync  # noqa: E402
import doctor  # noqa: E402
import hermes_title  # noqa: E402
import install  # noqa: E402
import orca_audit  # noqa: E402
import orca_title  # noqa: E402
import title_config  # noqa: E402


class _FakeHermesDB:
    """In-memory mock of Hermes SessionDB for cross-platform standalone testing."""

    def __init__(self, store: dict):
        self.store = store

    def get_session(self, sid: str):
        return self.store.get(sid)

    def get_session_title(self, sid: str):
        row = self.store.get(sid)
        return row["title"] if row else None

    def get_session_by_title(self, title: str):
        for row in self.store.values():
            if row.get("title") == title:
                return row
        return None

    def set_session_title(self, sid: str, title: str) -> bool:
        if sid not in self.store:
            return False
        self.store[sid]["title"] = title
        return True

    def close(self):
        pass


class SessionTitlesSuiteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="session-titles-test-")
        self.tmp_path = Path(self.tmp.name)
        self._env_backup = {
            k: os.environ.get(k)
            for k in (
                "ORCA_TITLE_SYNC",
                "ORCA_CLI_COMMAND",
                "ORCA_TERMINAL_HANDLE",
                "ORCA_AGENT_LAUNCH",
                "ORCA_TAB_ID",
                "CODEX_THREAD_ID",
                "CODEX_HOME",
                "ANTIGRAVITY_CONVERSATION_ID",
                "ANTIGRAVITY_LS_ADDRESS",
                "ANTIGRAVITY_CSRF_TOKEN",
                "SESSION_TITLES_CONFIG",
                "ANTIGRAVITY_HOME",
                "CLAUDE_CONFIG_DIR",
                "HERMES_HOME",
                "GROK_HOME",
            )
        }
        for k in self._env_backup:
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def test_01_config_loading_and_rule_rendering(self):
        custom_cfg_path = self.tmp_path / "custom.json"
        custom_cfg_path.write_text(
            json.dumps(
                {
                    "timezone_offset_hours": 9,
                    "separator": "｜",
                    "categories": ["后端", "前端", "杂项"],
                    "category_hints": {"后端": "接口与数据库"},
                    "max_review_round": 8,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        cfg = title_config.load_config(custom_cfg_path)
        self.assertEqual(cfg["categories"], ["后端", "前端", "杂项"])
        self.assertEqual(title_config.tz_label(cfg), "UTC+9")
        regex = title_config.build_category_dated_regex(cfg)
        self.assertIsNotNone(regex.match("2026-12-26 后端｜订单接口排查"))
        self.assertIsNone(regex.match("2026-12-26 未知｜订单接口排查"))

        block = title_config.render_rule_block(cfg, install_dir=self.tmp_path)
        self.assertIn(title_config.START_MARKER, block)
        self.assertIn(title_config.END_MARKER, block)
        self.assertIn("`后端`（接口与数据库）", block)
        self.assertIn("第 4–8 轮", block)

    def test_02_orca_title_command_and_no_proxy(self):
        fake_orca = self.tmp_path / ("orca.exe" if os.name == "nt" else "orca")
        fake_orca.write_text("stub", encoding="utf-8")
        os.environ["ORCA_CLI_COMMAND"] = str(fake_orca)
        os.environ["ORCA_TERMINAL_HANDLE"] = "term-123"

        seen = {}

        def fake_runner(cmd, **kwargs):
            seen["cmd"] = cmd
            seen["env"] = kwargs.get("env", {})
            return SimpleNamespace(returncode=0, stdout="{}", stderr="")

        res = orca_title.sync_orca_title("2026-12-26 开发｜测试标题", runner=fake_runner)
        self.assertEqual(res["status"], "renamed")
        self.assertIn("--terminal", seen["cmd"])
        self.assertIn("127.0.0.1", seen["env"].get("NO_PROXY", ""))

        os.environ["ORCA_TITLE_SYNC"] = "0"
        self.assertEqual(orca_title.sync_orca_title("2026-12-26 开发｜跳过", runner=fake_runner)["status"], "skipped")

    def test_03_codex_title_sqlite_lookup(self):
        codex_dir = self.tmp_path / "codex_home"
        codex_dir.mkdir()
        db = codex_dir / "state_5.sqlite"
        con = sqlite3.connect(str(db))
        con.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, title TEXT, name TEXT)")
        con.execute("INSERT INTO threads VALUES (?, ?, ?)", ("thr-999", "2026-12-26 开发｜Codex自动同步", ""))
        con.commit()
        con.close()

        os.environ["CODEX_HOME"] = str(codex_dir)
        os.environ["CODEX_THREAD_ID"] = "thr-999"
        self.assertEqual(orca_title.codex_title(), "2026-12-26 开发｜Codex自动同步")

    def test_04_claude_title_sync_reads_latest_custom_title(self):
        jsonl = self.tmp_path / "transcript.jsonl"
        jsonl.write_text(
            "\n".join([
                json.dumps({"type": "user", "text": "hello"}),
                json.dumps({"type": "custom-title", "customTitle": "2026-12-25 开发｜旧标题"}, ensure_ascii=False),
                "{bad json line",
                json.dumps({"type": "custom-title", "customTitle": "2026-12-26 工具插件｜最新标题"}, ensure_ascii=False),
            ]),
            encoding="utf-8",
        )
        synced = []
        res = claude_title_sync.process_event(
            {"transcript_path": str(jsonl)},
            sync_fn=lambda t: (synced.append(t) or {"status": "renamed", "title": t}),
        )
        self.assertEqual(res["status"], "renamed")
        self.assertEqual(synced, ["2026-12-26 工具插件｜最新标题"])

    def test_05_antigravity_hook_date_rollover_and_preservation(self):
        self.assertEqual(
            agy_date_topic_title.refreshed_title("2026-12-20 开发｜旧日期话题", "2026-12-26"),
            "2026-12-26 开发｜旧日期话题",
        )
        self.assertIsNone(agy_date_topic_title.refreshed_title("2026-12-26 开发｜今天话题", "2026-12-26"))
        self.assertIsNone(agy_date_topic_title.refreshed_title("手动无日期标题", "2026-12-26"))

        os.environ["ANTIGRAVITY_CONVERSATION_ID"] = "conv-1"
        os.environ["ANTIGRAVITY_LS_ADDRESS"] = "127.0.0.1:9999"
        os.environ["ANTIGRAVITY_CSRF_TOKEN"] = "tok"

        calls = []
        synced = []

        def fake_post(addr, tok, method, payload):
            calls.append((method, payload))
            if method == "GetConversation":
                return {"annotations": {"title": "2026-12-24 运维｜网络排查"}}
            return {}

        res = agy_date_topic_title.handle_hook(
            {"hookEventName": "PreInvocation"},
            post_fn=fake_post,
            sync_fn=lambda t: (synced.append(t) or {"status": "renamed", "title": t}),
            today="2026-12-26",
        )
        self.assertTrue(res["rolled"])
        self.assertEqual(res["title"], "2026-12-26 运维｜网络排查")
        self.assertEqual(synced, ["2026-12-26 运维｜网络排查"])
        self.assertEqual(calls[1][0], "UpdateConversation")

    def test_06_hermes_policy_cross_platform_rounds_and_manual_protection(self):
        store = {
            "s1": {"id": "s1", "source": "cli", "parent_session_id": None, "end_reason": None, "started_at": 1798243200, "title": None},
        }
        cfg = title_config.load_config(ROOT / "config.example.json")
        now_dt = datetime(2026, 12, 26, 12, 0, tzinfo=title_config.get_timezone(cfg))
        published = []
        active_sid = ["s1"]
        policy = hermes_title.TitlePolicy(
            self.tmp_path / "hermes_home",
            enabled_since=0,
            now=lambda: now_dt,
            sync=published.append,
            cfg=cfg,
            db_factory=lambda _p: _FakeHermesDB(store),
            session_env_fn=lambda _k: active_sid[0],
        )
        ctx = policy.before_turn("s1", "帮我写个脚本", [{"role": "user", "content": "帮我写个脚本"}], is_first_turn=True, platform="cli")
        self.assertIsNotNone(ctx)
        state = json.loads(policy.state_path.read_text(encoding="utf-8"))
        ticket = state["s1"]["ticket"]
        out = json.loads(policy.set_title({"topic": "工具插件｜自动脚本", "ticket": ticket}))
        self.assertTrue(out["ok"])
        self.assertEqual(store["s1"]["title"], "2026-12-26 工具插件｜自动脚本")
        self.assertEqual(published[-1], "2026-12-26 工具插件｜自动脚本")

        # Manual rename must stop auto-rename
        store["s1"]["title"] = "用户亲手改的标题"
        self.assertIsNone(policy.before_turn("s1", "继续", [{"role": "user", "content": "继续"}], is_first_turn=False, platform="cli"))

    def test_07_orca_audit_reads_mock_db_cleanly(self):
        from datetime import timedelta

        cfg = title_config.load_config(ROOT / "config.example.json")
        tz = title_config.get_timezone(cfg)
        today_dt = datetime.now(tz).date()
        today_s = today_dt.isoformat()
        stale_s = (today_dt - timedelta(days=5)).isoformat()

        db = self.tmp_path / "profile-state.db"
        con = sqlite3.connect(str(db))
        con.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT)")
        con.execute("CREATE TABLE profile_state_document_parts (domain TEXT, part_key TEXT, payload TEXT)")
        con.execute("INSERT INTO profile_state_documents VALUES ('settings', ?)", (json.dumps({"tabAutoGenerateTitle": False}),))
        con.execute("INSERT INTO profile_state_documents VALUES ('repos', '[]')")
        con.execute("INSERT INTO profile_state_documents VALUES ('folderWorkspaces', '[]')")
        tabs = [
            {"customTitle": f"{today_s} 开发｜合规标签"},
            {"customTitle": f"{stale_s} 运维｜旧日期标签"},
            {"title": "Untitled Chat"},
        ]
        con.execute(
            "INSERT INTO profile_state_document_parts VALUES ('workspaceSession', ?, ?)",
            ('["tabsByWorktree","repo1::main"]', json.dumps(tabs, ensure_ascii=False)),
        )
        con.commit()
        con.close()

        rep = orca_audit.build_report(cfg=cfg, db_override=db)
        self.assertFalse(rep["tab_auto_generate_title"])
        self.assertEqual(rep["total_open_tabs"], 3)
        self.assertEqual(rep["standard_title_tabs"], 2)
        self.assertEqual(len(rep["non_standard_tabs"]), 1)
        self.assertEqual(len(rep["stale_date_tabs"]), 1)

    def test_08_clean_room_doctor_install_idempotent_and_uninstall(self):
        fake_home = self.tmp_path / "clean_home"
        for sub in (".gemini/config", ".claude", ".codex", ".hermes", ".grok"):
            (fake_home / sub).mkdir(parents=True, exist_ok=True)
        # Pre-populate a user rule + a legacy date-topic-title block to verify migration leaves zero duplicates
        (fake_home / ".claude" / "CLAUDE.md").write_text(
            "# My Existing Rule\nKeep me intact.\n\n<!-- date-topic-title:start -->\nold block\n<!-- date-topic-title:end -->\n",
            encoding="utf-8",
        )

        doc = doctor.run_doctor(home=fake_home, config_path=str(ROOT / "config.example.json"))
        self.assertTrue(doc["ok"])
        self.assertEqual(set(doc["detected_agents"]), {"antigravity", "claude", "codex", "hermes", "grok"})

        res1 = install.run_install(home=fake_home, agents_arg="auto", config_path=str(ROOT / "config.example.json"))
        self.assertTrue(res1["ok"])
        claude_md = (fake_home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("My Existing Rule", claude_md)
        self.assertEqual(claude_md.count(title_config.START_MARKER), 1)
        self.assertNotIn("<!-- date-topic-title:start -->", claude_md)
        self.assertIn("--from-codex", (fake_home / ".codex" / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertNotIn("ConversationService", (fake_home / ".codex" / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertTrue((fake_home / ".gemini" / "config" / "hooks.json").is_file())
        self.assertTrue((fake_home / ".claude" / "settings.json").is_file())
        self.assertTrue((fake_home / ".claude" / "skills" / "dated-session-title" / "SKILL.md").is_file())
        self.assertTrue((fake_home / ".hermes" / "plugins" / "date-topic-title" / "__init__.py").is_file())

        # Post-install doctor MUST report fully_installed=True for every agent
        doc_after = doctor.run_doctor(home=fake_home, config_path=str(ROOT / "config.example.json"))
        for ag in ("antigravity", "claude", "codex", "hermes", "grok"):
            self.assertTrue(doc_after["agents"][ag]["fully_installed"], f"{ag} not fully installed")

        # Malformed hooks.json must fail safely WITHOUT wiping the file
        bad_hooks = fake_home / ".gemini" / "config" / "hooks.json"
        bad_hooks.write_text("{broken json", encoding="utf-8")
        bad_res = install.run_install(home=fake_home, agents_arg="antigravity", config_path=str(ROOT / "config.example.json"))
        self.assertFalse(bad_res["ok"])
        self.assertEqual(bad_hooks.read_text(encoding="utf-8"), "{broken json")
        bad_hooks.write_text("{}", encoding="utf-8")

        # Re-run install: must remain idempotent (still exactly 1 marker block)
        res2 = install.run_install(home=fake_home, agents_arg="auto", config_path=str(ROOT / "config.example.json"))
        self.assertTrue(res2["ok"])
        claude_md2 = (fake_home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertEqual(claude_md2.count(title_config.START_MARKER), 1)

        # Uninstall must remove markers & hooks while keeping user's existing rule intact
        unres = install.run_uninstall(home=fake_home, agents_arg="all", config_path=str(ROOT / "config.example.json"))
        self.assertTrue(unres["ok"])
        claude_md3 = (fake_home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("My Existing Rule", claude_md3)
        self.assertNotIn(title_config.START_MARKER, claude_md3)
        self.assertFalse((fake_home / ".claude" / "skills" / "dated-session-title" / "SKILL.md").exists())
        self.assertFalse((fake_home / ".hermes" / "plugins" / "date-topic-title").exists())

    def test_09_shareable_files_have_zero_hardcoded_personal_paths(self):
        import re

        shareable_files = [
            "title_config.py",
            "orca_title.py",
            "claude_title_sync.py",
            "agy_date_topic_title.py",
            "hermes_title.py",
            "orca_audit.py",
            "doctor.py",
            "install.py",
            "config.example.json",
            ".env.example",
            "README.md",
            "AI-INSTALL.md",
            "INSTALL-GUIDE.html",
            "AGENTS.md",
            "CLAUDE.md",
            "GEMINI.md",
        ]
        bad_patterns = [
            re.compile(r"[A-Za-z]:[/\\](?:Users[/\\][^/\\\s]+|AIagent|Claude_Base|CodexData|Antigravity|Grok|hermes-agent)", re.I),
            re.compile(r"/Users/[A-Za-z0-9_.-]+/", re.I),
        ]
        for rel in shareable_files:
            p = ROOT / rel
            if not p.is_file():
                continue
            txt = p.read_text(encoding="utf-8")
            for pat in bad_patterns:
                m = pat.search(txt)
                if m is not None:
                    self.fail(f"Found hardcoded local path {m.group(0)!r} in {rel}")


if __name__ == "__main__":
    unittest.main()
