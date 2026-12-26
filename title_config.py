# -*- coding: utf-8 -*-
"""Cross-platform configuration, path auto-detection, locking, and rule rendering.

Zero third-party dependencies (Python 3.9+ stdlib only).
Zero hardcoded user/machine paths: reads optional config.json or SESSION_TITLES_CONFIG
and falls back to config.example.json / built-in generic defaults.
"""
from __future__ import annotations

import contextlib
import json
import os
import platform
import re
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
START_MARKER = "<!-- dated-session-title:start -->"
END_MARKER = "<!-- dated-session-title:end -->"
ANY_DATED_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+(\S.*)$")

DEFAULT_CONFIG: dict[str, Any] = {
    "timezone_offset_hours": 8,
    "separator": "｜",
    "categories": [
        "开发",
        "运维",
        "产品设计",
        "文案视频",
        "电商运营",
        "工具插件",
        "AI工具",
        "知识库",
        "学习求职",
        "日常",
    ],
    "category_hints": {
        "开发": "代码、接口、前后端、修 Bug、测试",
        "运维": "服务器、部署、域名、网络与代理排查",
        "产品设计": "需求、原型、UI/审美、交互改版",
        "文案视频": "写作、剪辑、动效、字幕配音、生图",
        "电商运营": "独立站、店铺、选品、数据、客服",
        "工具插件": "浏览器插件、效率脚本、自动化小工具",
        "AI工具": "模型配置、Skill、MCP、各类智能体与 Orca",
        "知识库": "笔记整理、归档、备份、同步规则",
        "学习求职": "简历、面试、论文、课程学习",
        "日常": "生活、理财、账号安全、杂项",
    },
    "max_review_round": 10,
    "keep_abbreviations": ["VPS", "Bot", "API", "MCP", "AI", "UI", "Git", "Docker"],
    "enable_orca_sync": True,
    "orca_cli": "",
    "orca_db_path": "",
    "codex_homes": [],
    "core_projects": [],
    "audit_worktree_roots": [],
    "log_file": "",
}


def resolve_config_path(config_path: str | Path | None = None) -> Path | None:
    if config_path:
        p = Path(config_path).expanduser()
        return p if p.is_file() else None
    env_p = (os.environ.get("SESSION_TITLES_CONFIG") or "").strip()
    if env_p:
        p = Path(env_p).expanduser()
        if p.is_file():
            return p
    local_cfg = PACKAGE_DIR / "config.json"
    if local_cfg.is_file():
        return local_cfg
    example_cfg = PACKAGE_DIR / "config.example.json"
    if example_cfg.is_file():
        return example_cfg
    return None


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    chosen = resolve_config_path(config_path)
    config_error = None
    if chosen and chosen.is_file():
        try:
            loaded = json.loads(chosen.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                for key, val in loaded.items():
                    if key == "category_hints" and isinstance(val, dict):
                        cfg["category_hints"] = val
                    elif val is not None:
                        cfg[key] = val
            else:
                config_error = f"配置文件顶层必须为 JSON 对象：{chosen}"
        except Exception as exc:
            config_error = f"配置文件 JSON 语法错误（{chosen}）：{exc}"
    if not isinstance(cfg.get("categories"), list) or not cfg["categories"]:
        cfg["categories"] = list(DEFAULT_CONFIG["categories"])
    cfg["categories"] = [str(c).strip() for c in cfg["categories"] if str(c).strip()]
    cfg["separator"] = str(cfg.get("separator") or "｜")
    try:
        cfg["timezone_offset_hours"] = float(cfg.get("timezone_offset_hours", 8))
    except (TypeError, ValueError):
        cfg["timezone_offset_hours"] = 8.0
    try:
        cfg["max_review_round"] = max(1, int(cfg.get("max_review_round", 10)))
    except (TypeError, ValueError):
        cfg["max_review_round"] = 10
    cfg["_config_source"] = "builtin-defaults (fallback)" if config_error else (str(chosen) if chosen else "builtin-defaults")
    cfg["_config_error"] = config_error
    return cfg


def get_timezone(cfg: dict[str, Any] | None = None) -> timezone:
    c = cfg or load_config()
    return timezone(timedelta(hours=float(c.get("timezone_offset_hours", 8))))


def tz_label(cfg: dict[str, Any] | None = None) -> str:
    c = cfg or load_config()
    off = float(c.get("timezone_offset_hours", 8))
    sign = "+" if off >= 0 else "-"
    abs_off = abs(off)
    if abs_off.is_integer():
        return f"UTC{sign}{int(abs_off)}"
    return f"UTC{sign}{abs_off:g}"


def today_str(cfg: dict[str, Any] | None = None, now: datetime | None = None) -> str:
    tz = get_timezone(cfg)
    dt = now.astimezone(tz) if now is not None else datetime.now(tz)
    return dt.date().isoformat()


def build_category_dated_regex(cfg: dict[str, Any] | None = None) -> re.Pattern[str]:
    c = cfg or load_config()
    cats = "|".join(re.escape(x) for x in c["categories"])
    sep = re.escape(c.get("separator") or "｜")
    return re.compile(rf"^(\d{{4}}-\d{{2}}-\d{{2}})\s+(?:{cats}){sep}\S+")


def get_log_path(cfg: dict[str, Any] | None = None) -> Path:
    c = cfg or load_config()
    custom = str(c.get("log_file") or "").strip()
    if custom:
        return Path(custom).expanduser()
    return PACKAGE_DIR / "title-sync.log"


def log_event(source: str, message: str, cfg: dict[str, Any] | None = None) -> None:
    try:
        c = cfg or load_config()
        log_path = get_log_path(c)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(get_timezone(c)).strftime("%Y-%m-%d %H:%M:%S")
        lines: list[str] = []
        if log_path.is_file():
            lines = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()[-199:]
        lines.append(f"[{ts}] {source}: {message}")
        log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception:
        pass


@contextlib.contextmanager
def file_lock(lock_path: Path, timeout: float = 5.0):
    """Cross-platform non-blocking advisory file lock (Windows msvcrt + POSIX fcntl)."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        deadline = time.monotonic() + timeout
        if os.name == "nt":
            import msvcrt

            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Lock is busy: {lock_path}")
                    time.sleep(0.05)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            while True:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Lock is busy: {lock_path}")
                    time.sleep(0.05)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _expand_candidates(raw_paths: list[str | Path | None]) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()
    for item in raw_paths:
        if not item:
            continue
        p = Path(str(item)).expanduser()
        key = os.path.normcase(os.path.normpath(str(p)))
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def real_os_home() -> Path | None:
    """Best-effort real OS user home when a runner overrides HOME/USERPROFILE (e.g. relocated CLI home)."""
    sys_name = platform.system().lower()
    if sys_name == "windows":
        sys_drive = (os.environ.get("SystemDrive") or "C:").rstrip("\\/")
        username = (os.environ.get("USERNAME") or "").strip()
        if username:
            cand = Path(f"{sys_drive}/Users/{username}")
            if cand.is_dir():
                return cand
        return None
    try:
        import pwd

        cand = Path(pwd.getpwuid(os.getuid()).pw_dir)
        return cand if cand.is_dir() else None
    except Exception:
        return None


def _candidate_homes(home: Path | None) -> list[Path]:
    if home is not None:
        return [home.expanduser()]
    homes: list[Path | str | None] = [Path.home(), real_os_home()]
    return [p for p in _expand_candidates(homes) if p.is_dir()]


def detect_orca_cli(cfg: dict[str, Any] | None = None, home: Path | None = None) -> str | None:
    c = cfg or load_config()
    env_cmd = (os.environ.get("ORCA_CLI_COMMAND") or "").strip()
    if env_cmd:
        return env_cmd
    cfg_cmd = str(c.get("orca_cli") or "").strip()
    if cfg_cmd:
        p = Path(cfg_cmd).expanduser()
        return str(p) if p.is_file() else cfg_cmd
    found = shutil.which("orca")
    if found:
        return found

    homes = _candidate_homes(home)
    sys_name = platform.system().lower()
    candidates: list[str | Path | None] = []
    if sys_name == "windows":
        if home is None and os.environ.get("LOCALAPPDATA"):
            candidates.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" / "orca" / "resources" / "bin" / "orca.exe")
        for h in homes:
            candidates.extend([
                h / "AppData" / "Local" / "Programs" / "orca" / "resources" / "bin" / "orca.exe",
                h / "AppData" / "Local" / "orca" / "resources" / "bin" / "orca.exe",
            ])
    elif sys_name == "darwin":
        candidates.extend([
            Path("/Applications/Orca.app/Contents/Resources/bin/orca"),
            Path("/opt/homebrew/bin/orca"),
            Path("/usr/local/bin/orca"),
        ])
        for h in homes:
            candidates.append(h / "Applications" / "Orca.app" / "Contents" / "Resources" / "bin" / "orca")
    else:
        for h in homes:
            candidates.append(h / ".local" / "bin" / "orca")
        candidates.extend([Path("/usr/local/bin/orca"), Path("/usr/bin/orca")])

    for cand in _expand_candidates(candidates):
        if cand.is_file():
            return str(cand)
    return None


def detect_orca_db(cfg: dict[str, Any] | None = None, home: Path | None = None) -> Path | None:
    c = cfg or load_config()
    homes = _candidate_homes(home)
    sys_name = platform.system().lower()
    candidates: list[str | Path | None] = [
        os.environ.get("ORCA_PROFILE_DB"),
        str(c.get("orca_db_path") or "").strip() or None,
    ]
    if sys_name == "windows":
        if home is None and os.environ.get("APPDATA"):
            candidates.append(Path(os.environ["APPDATA"]) / "orca" / "profiles" / "local-default" / "profile-state.db")
        for h in homes:
            candidates.append(h / "AppData" / "Roaming" / "orca" / "profiles" / "local-default" / "profile-state.db")
    elif sys_name == "darwin":
        for h in homes:
            candidates.append(h / "Library" / "Application Support" / "orca" / "profiles" / "local-default" / "profile-state.db")
    else:
        if home is None and os.environ.get("XDG_CONFIG_HOME"):
            candidates.append(Path(os.environ["XDG_CONFIG_HOME"]) / "orca" / "profiles" / "local-default" / "profile-state.db")
        for h in homes:
            candidates.append(h / ".config" / "orca" / "profiles" / "local-default" / "profile-state.db")

    for cand in _expand_candidates(candidates):
        if cand.is_file():
            return cand
    return None


def detect_codex_homes(cfg: dict[str, Any] | None = None, home: Path | None = None) -> list[Path]:
    c = cfg or load_config()
    homes = _candidate_homes(home)
    sys_name = platform.system().lower()
    raw: list[str | Path | None] = [
        os.environ.get("CODEX_HOME"),
        os.environ.get("ORCA_CODEX_HOME"),
    ]
    if isinstance(c.get("codex_homes"), list):
        raw.extend(c["codex_homes"])
    for h in homes:
        raw.append(h / ".codex")
        if sys_name == "windows":
            raw.append(h / "AppData" / "Roaming" / "orca" / "codex-runtime-home" / "home")
        elif sys_name == "darwin":
            raw.append(h / "Library" / "Application Support" / "orca" / "codex-runtime-home" / "home")
        else:
            raw.append(h / ".config" / "orca" / "codex-runtime-home" / "home")
    if home is None and sys_name == "windows" and os.environ.get("APPDATA"):
        raw.append(Path(os.environ["APPDATA"]) / "orca" / "codex-runtime-home" / "home")
    return [p for p in _expand_candidates(raw) if p.is_dir()]


def render_rule_block(
    cfg: dict[str, Any] | None = None,
    install_dir: str | Path | None = None,
    python_cmd: str = "python",
    agent: str = "generic",
) -> str:
    """Render the standardized agent rule markdown block from config.json."""
    c = cfg or load_config()
    sep = c.get("separator") or "｜"
    cats: list[str] = list(c["categories"])
    hints: dict[str, str] = c.get("category_hints") if isinstance(c.get("category_hints"), dict) else {}
    max_round = int(c.get("max_review_round", 10))
    abbrs = "、".join(f"`{a}`" for a in (c.get("keep_abbreviations") or []))
    tz_text = tz_label(c)
    root_dir = Path(install_dir).resolve() if install_dir else PACKAGE_DIR
    orca_script = (root_dir / "orca_title.py").as_posix()
    fallback_cat = "日常" if "日常" in cats else cats[-1]

    cat_lines = []
    for cat in cats:
        hint = (hints.get(cat) or "").strip()
        if hint:
            cat_lines.append(f"  - `{cat}`（{hint}）")
        else:
            cat_lines.append(f"  - `{cat}`")
    cat_block = "\n".join(cat_lines)
    abbr_clause = f"常见英文缩写如 {abbrs} 原样保留，" if abbrs else ""

    exec_lines: list[str] = []
    if agent == "antigravity":
        exec_lines.append(
            "  - 仅当前会话主 Agent 调用本机 `ConversationService/UpdateConversation`（只改 `annotations.title`，不用正文标题代替改名）；Windows PowerShell 5.1 禁止用 `Invoke-RestMethod` 发送中文 JSON，统一用 Python/Node UTF-8 发送并回读确认无乱码。"
        )
        exec_lines.append(
            f"  - **Orca 标签同步**：本机 `PreInvocation` 钩子会自动滚动旧日期并同步 Orca；新命名后也可直接执行 `{python_cmd} \"{orca_script}\" --title \"刚写入的完整标题\"` 立即同步（不在 Orca 内会自动跳过）。"
        )
    elif agent == "codex":
        exec_lines.append(
            f"  - **Orca 标签同步**：更新会话标题后，执行 `{python_cmd} \"{orca_script}\" --from-codex`（或 `--title \"刚写入的完整标题\"`）同步到当前 Orca 标签（不在 Orca 内会自动跳过）。"
        )
    elif agent == "claude":
        exec_lines.append(
            "  - **自动钩子同步**：Claude Code 已接入 `SessionStart / Stop` 钩子，自动读取会话最新自定义标题同步至当前 Orca 标签（不在 Orca 内会自动跳过）。"
        )
    elif agent == "hermes":
        exec_lines.append(
            "  - **插件自动管理**：Hermes 已接入 `date-topic-title` 插件，按每轮注入的 `ticket` 调用 `set_date_topic_title` 工具，自动加日期、保护手动标题并同步至 Orca。"
        )
    else:
        exec_lines.append(
            f"  - **Orca 标签同步**：更新会话标题后，可调用 `{python_cmd} \"{orca_script}\" --title \"刚写入的完整标题\"` 保持 Orca 标签同名（不在 Orca 内会自动跳过）。"
        )

    lines = [
        START_MARKER,
        "# 会话日期与分类标题（统一规范）",
        "",
        f"- **统一格式**：`YYYY-MM-DD 大分类{sep}细分任务`（当天 `{tz_text}` 日期，使用分隔符 `{sep}`；{abbr_clause}中文主干方便搜索）。",
        f"- **{len(cats)} 个固定短分类**（只从以下任选其一，不另造新前缀；可在 `config.json` 中自定义）：",
        cat_block,
        "- **命名与复核时机**：",
        f"  - **新会话第 1 轮**：收到用户第一条具体任务消息后即命名（主动替换默认英文标题或仅问候时的暂名如 `{fallback_cat}{sep}新话题待展开`；第 2 轮仅在具体任务替换问候暂名时修改）。",
        f"  - **第 3 轮**重新归纳主线；**第 4–{max_round} 轮**结合最新对话复核，准确则沿用；**第 {max_round} 轮后**停止修改主题。仅统计真实用户消息，工具、系统通知、内部子代理、重试与上下文压缩不计轮数。避免私人信息及尚未取得的结果。",
        f"  - **继续使用旧日期会话**：若标题以早于今天的 `YYYY-MM-DD` 开头，只把日期改成当天 `{tz_text}`，原主题一字不改（第 {max_round} 轮后仍执行，本机钩子也会自动处理）。",
        "  - **旧无日期 / 用户手动标题**：日常复核保持不动，绝不批量重命名未打开的历史聊天；用户当轮明确要求改名时按本规范执行。",
        "- **执行与同步方式**：",
        *exec_lines,
        END_MARKER,
    ]
    return "\n".join(lines)


def render_claude_skill(cfg: dict[str, Any] | None = None) -> str:
    """Render Claude Code skill SKILL.md using the active categories from config.json."""
    c = cfg or load_config()
    sep = c.get("separator") or "｜"
    cats: list[str] = list(c["categories"])
    hints: dict[str, str] = c.get("category_hints") if isinstance(c.get("category_hints"), dict) else {}
    max_round = int(c.get("max_review_round", 10))
    tz_text = tz_label(c)
    cat_lines = []
    for cat in cats:
        hint = (hints.get(cat) or "").strip()
        cat_lines.append(f"- `{cat}`（{hint}）" if hint else f"- `{cat}`")
    example_cat = cats[0] if cats else "开发"

    return "\n".join([
        "---",
        "name: dated-session-title",
        f"description: 给 Claude Code 聊天加上当天日期与统一分类标题（YYYY-MM-DD 大分类{sep}细分任务）。继续使用旧日期会话时只更新日期。",
        "---",
        "",
        "# 日期与分类聊天标题（统一规范）",
        "",
        f"新聊天的首条真实消息使用统一格式 `YYYY-MM-DD 大分类{sep}细分任务`（当天 `{tz_text}` 日期，分隔符 `{sep}`）。"
        f"第 3 轮重新归纳，第 4–{max_round} 轮复核主题，第 {max_round} 轮后停止修改主题。"
        "继续使用标题日期早于今天的会话时，只把日期改成今天，主题保持不变。"
        "旧的无日期标题日常自动复核不动，不批量改未打开的历史聊天；用户当轮明确要求重命名时，按本规范改。",
        "",
        f"命名时主题须写为 2–40 字的 **`大分类{sep}细分任务`**（例如 `{example_cat}{sep}接口联调与自动测试`）。"
        "仅问候时可用 `新话题待展开`，收到具体任务后及时替换。",
        "",
        f"{len(cats)} 个固定短分类（只从以下任选其一，不另造新前缀）：",
        "",
        *cat_lines,
        "",
    ])
