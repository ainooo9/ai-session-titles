# -*- coding: utf-8 -*-
"""Pre-install environment & compatibility checker (read-only, zero side effects).

Checks OS, Python version, config.json readiness, detected AI agents, and Orca status
BEFORE modifying any user rule or hook files.

Usage:
  python doctor.py
  python doctor.py --json
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import title_config  # noqa: E402


def _pick_existing_dir(candidates: list[Path], fallback: Path) -> Path:
    for d in candidates:
        if d.is_dir():
            return d
    return fallback


def detect_agents(home: Path, cfg: dict, *, explicit_home: bool = False) -> dict[str, dict]:
    """Detect installed AI agents and their standard config directories."""
    homes = [home] if explicit_home else title_config._candidate_homes(None)
    if not homes:
        homes = [home]

    agy_cands: list[Path] = []
    if not explicit_home and os.environ.get("ANTIGRAVITY_HOME"):
        agy_cands.append(Path(os.environ["ANTIGRAVITY_HOME"]).expanduser() / ".gemini" / "config")
    for h in homes:
        agy_cands.append(h / ".gemini" / "config")
    agy_dir = _pick_existing_dir(agy_cands, home / ".gemini" / "config")

    claude_cands: list[Path] = []
    if not explicit_home and os.environ.get("CLAUDE_CONFIG_DIR"):
        claude_cands.append(Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser())
    # Prefer the .claude directory that actually contains CLAUDE.md / settings.json
    for h in homes:
        c = h / ".claude"
        if (c / "CLAUDE.md").is_file() or (c / "settings.json").is_file():
            claude_cands.append(c)
    for h in homes:
        claude_cands.append(h / ".claude")
    claude_dir = _pick_existing_dir(claude_cands, home / ".claude")

    codex_cands: list[Path] = []
    if not explicit_home and os.environ.get("CODEX_HOME"):
        codex_cands.append(Path(os.environ["CODEX_HOME"]).expanduser())
    for h in homes:
        codex_cands.append(h / ".codex")
    codex_dir = _pick_existing_dir(codex_cands, home / ".codex")

    hermes_cands: list[Path] = []
    if not explicit_home and os.environ.get("HERMES_HOME"):
        hermes_cands.append(Path(os.environ["HERMES_HOME"]).expanduser())
    for h in homes:
        hd = h / ".hermes"
        if (hd / "SOUL.md").is_file():
            hermes_cands.append(hd)
    for h in homes:
        hermes_cands.append(h / ".hermes")
    hermes_dir = _pick_existing_dir(hermes_cands, home / ".hermes")

    grok_cands: list[Path] = []
    if not explicit_home and os.environ.get("GROK_HOME"):
        grok_cands.append(Path(os.environ["GROK_HOME"]).expanduser())
    for h in homes:
        grok_cands.append(h / ".grok")
    grok_dir = _pick_existing_dir(grok_cands, home / ".grok")

    agy_rule_ok = _has_marker(agy_dir / "GEMINI.md")
    agy_hook_ok = _check_antigravity_hook(agy_dir / "hooks.json")
    claude_rule_ok = _has_marker(claude_dir / "CLAUDE.md")
    claude_hook_ok = _check_claude_hooks(claude_dir / "settings.json", claude_dir / "skills" / "dated-session-title" / "SKILL.md")
    codex_rule_ok = _has_marker(codex_dir / "AGENTS.md")
    hermes_rule_ok = _has_marker(hermes_dir / "SOUL.md")
    hermes_hook_ok = _check_hermes_plugin(hermes_dir / "plugins" / "date-topic-title")
    grok_rule_ok = _has_marker(grok_dir / "AGENTS.md")

    agents = {
        "antigravity": {
            "detected": agy_dir.is_dir(),
            "config_dir": str(agy_dir),
            "rule_file": str(agy_dir / "GEMINI.md"),
            "hooks_file": str(agy_dir / "hooks.json"),
            "rule_installed": agy_rule_ok,
            "hook_installed": agy_hook_ok,
            "fully_installed": agy_rule_ok and agy_hook_ok,
        },
        "claude": {
            "detected": claude_dir.is_dir(),
            "config_dir": str(claude_dir),
            "rule_file": str(claude_dir / "CLAUDE.md"),
            "settings_file": str(claude_dir / "settings.json"),
            "skill_file": str(claude_dir / "skills" / "dated-session-title" / "SKILL.md"),
            "rule_installed": claude_rule_ok,
            "hook_installed": claude_hook_ok,
            "fully_installed": claude_rule_ok and claude_hook_ok,
        },
        "codex": {
            "detected": codex_dir.is_dir(),
            "config_dir": str(codex_dir),
            "rule_file": str(codex_dir / "AGENTS.md"),
            "rule_installed": codex_rule_ok,
            "hook_installed": True,
            "fully_installed": codex_rule_ok,
        },
        "hermes": {
            "detected": hermes_dir.is_dir(),
            "config_dir": str(hermes_dir),
            "rule_file": str(hermes_dir / "SOUL.md"),
            "plugin_dir": str(hermes_dir / "plugins" / "date-topic-title"),
            "rule_installed": hermes_rule_ok,
            "hook_installed": hermes_hook_ok,
            "fully_installed": hermes_rule_ok and hermes_hook_ok,
        },
        "grok": {
            "detected": grok_dir.is_dir(),
            "config_dir": str(grok_dir),
            "rule_file": str(grok_dir / "AGENTS.md"),
            "rule_installed": grok_rule_ok,
            "hook_installed": True,
            "fully_installed": grok_rule_ok,
        },
    }
    return agents


def _check_antigravity_hook(hooks_file: Path) -> bool:
    if not hooks_file.is_file():
        return False
    try:
        data = json.loads(hooks_file.read_text(encoding="utf-8-sig"))
        pre = (data.get("date-topic-title") or {}).get("PreInvocation") or []
        raw = json.dumps(pre, ensure_ascii=False)
        return "agy_date_topic_title.py" in raw or "date-topic-title.py" in raw
    except Exception:
        return False


def _check_claude_hooks(settings_file: Path, skill_file: Path) -> bool:
    if not settings_file.is_file() or not skill_file.is_file():
        return False
    try:
        data = json.loads(settings_file.read_text(encoding="utf-8-sig"))
        hooks = data.get("hooks") or {}
        has_start = "claude_title_sync.py" in json.dumps(hooks.get("SessionStart") or [], ensure_ascii=False)
        has_stop = "claude_title_sync.py" in json.dumps(hooks.get("Stop") or [], ensure_ascii=False)
        return has_start and has_stop
    except Exception:
        return False


def _check_hermes_plugin(plugin_dir: Path) -> bool:
    init_py = plugin_dir / "__init__.py"
    yaml_f = plugin_dir / "plugin.yaml"
    if not init_py.is_file() or not yaml_f.is_file():
        return False
    try:
        return "register_policy" in init_py.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False


def _has_marker(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        txt = path.read_text(encoding="utf-8", errors="ignore")
        if title_config.START_MARKER in txt and title_config.END_MARKER in txt:
            return True
        if "<!-- date-topic-title:start -->" in txt and "<!-- date-topic-title:end -->" in txt:
            return True
        return "会话日期与分类标题" in txt
    except OSError:
        return False


def check_orca_auto_title(db_path: Path | None) -> bool | None:
    if not db_path or not db_path.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT payload FROM profile_state_documents WHERE domain = 'settings'").fetchone()
            if row:
                return json.loads(row[0]).get("tabAutoGenerateTitle")
        finally:
            con.close()
    except Exception:
        return None
    return None


def run_doctor(home: Path | None = None, config_path: str | None = None) -> dict:
    explicit_home = home is not None
    h = (home or Path.home()).expanduser()
    cfg = title_config.load_config(config_path)
    py_ver = sys.version_info
    py_ok = (py_ver.major, py_ver.minor) >= (3, 9)

    local_cfg = title_config.PACKAGE_DIR / "config.json"
    agents = detect_agents(h, cfg, explicit_home=explicit_home)
    detected_names = [k for k, v in agents.items() if v["detected"]]

    orca_cli = title_config.detect_orca_cli(cfg, home=h if explicit_home else None)
    orca_db = title_config.detect_orca_db(cfg, home=h if explicit_home else None)
    orca_auto_title = check_orca_auto_title(orca_db)

    blockers: list[str] = []
    warnings: list[str] = []
    if not py_ok:
        blockers.append(f"Python 版本过低（当前 {py_ver.major}.{py_ver.minor}，需要 >= 3.9）")
    if cfg.get("_config_error"):
        blockers.append(str(cfg["_config_error"]))
    if not detected_names:
        warnings.append("未在默认用户目录下自动检测到已安装的 AI 智能体配置目录（可用 --agents 指定要初始化的目标，或先安装任一 AI 客户端）。")
    if not local_cfg.is_file():
        warnings.append("尚未创建本地 config.json（安装时会自动从 config.example.json 复制一份，你也可以先自定义分类）。")
    if orca_auto_title is True:
        warnings.append("检测到 Orca 开启了 tabAutoGenerateTitle（自动改标题），建议在 Orca 设置中关闭，避免覆盖日期分类标题。")

    return {
        "ok": len(blockers) == 0,
        "os": platform.system(),
        "os_release": platform.release(),
        "python_version": f"{py_ver.major}.{py_ver.minor}.{py_ver.micro}",
        "python_executable": sys.executable,
        "python_ok": py_ok,
        "install_dir": str(title_config.PACKAGE_DIR),
        "config_source": cfg.get("_config_source"),
        "has_local_config": local_cfg.is_file(),
        "categories": cfg["categories"],
        "timezone": title_config.tz_label(cfg),
        "detected_agents": detected_names,
        "agents": agents,
        "orca": {
            "cli": orca_cli,
            "db": str(orca_db) if orca_db else None,
            "tab_auto_generate_title": orca_auto_title,
        },
        "blockers": blockers,
        "warnings": warnings,
    }


def print_human(res: dict) -> None:
    status = "可正常安装使用" if res["ok"] else "存在阻塞项，请先处理"
    print(f"=== AI 会话自动命名工具 · 安装前环境体检 ({status}) ===")
    print(f"- 操作系统：{res['os']} {res['os_release']}")
    print(f"- Python  ：{res['python_version']} ({'通过' if res['python_ok'] else '版本过低，需 >= 3.9'})")
    print(f"- 工具目录：{res['install_dir']}")
    print(f"- 生效配置：{res['config_source']}（时区 {res['timezone']}，共 {len(res['categories'])} 个分类）")
    print(f"- 分类列表：{' / '.join(res['categories'])}")
    print("\n检测到的 AI 智能体：")
    for name, info in res["agents"].items():
        det = "已检测到" if info["detected"] else "未检测到"
        if info["fully_installed"]:
            inst = "已完整接入"
        elif info["rule_installed"] or info["hook_installed"]:
            inst = "仅部分接入"
        else:
            inst = "未接入"
        print(f"  - {name:12s}: {det:5s} | {inst:5s} | {info['config_dir']}")
    orca = res["orca"]
    print(f"\nOrca 集成状态（可选）：CLI={'已找到' if orca['cli'] else '未找到'} | DB={'已找到' if orca['db'] else '未找到'}")
    if res["blockers"]:
        print("\n[硬阻塞]")
        for b in res["blockers"]:
            print("  -", b)
    if res["warnings"]:
        print("\n[温馨提示]")
        for w in res["warnings"]:
            print("  -", w)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Pre-install environment checker for session-titles.")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    parser.add_argument("--home", help="Override user home directory (for isolated testing)")
    parser.add_argument("--config", help="Optional path to config.json")
    args = parser.parse_args(argv)
    res = run_doctor(home=Path(args.home) if args.home else None, config_path=args.config)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print_human(res)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
