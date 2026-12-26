# -*- coding: utf-8 -*-
"""Cross-platform, idempotent installer & uninstaller for AI session-titles.

Features:
- Always checks environment first (--check / doctor.py).
- Never overwrites user's existing config.json.
- Always creates timestamped backups before modifying any agent rule/hook file.
- Only touches the marked <!-- dated-session-title:start/end --> block and its own hook entries.
- Supports --home <dir> for zero-risk isolated testing.

Usage:
  python install.py --check
  python install.py --install --agents auto --yes
  python install.py --install --agents antigravity,claude,codex --yes
  python install.py --uninstall --agents all --yes
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import doctor  # noqa: E402
import title_config  # noqa: E402

ALL_AGENTS = ("antigravity", "claude", "codex", "hermes", "grok")
LEGACY_MARKERS = (
    (title_config.START_MARKER, title_config.END_MARKER),
    ("<!-- date-topic-title:start -->", "<!-- date-topic-title:end -->"),
)


def _strip_all_marked_blocks(txt: str) -> tuple[str, bool]:
    changed = False
    cur = txt
    for start, end in LEGACY_MARKERS:
        while start in cur and end in cur:
            i = cur.index(start)
            j = cur.index(end, i) + len(end)
            pre = cur[:i].rstrip()
            post = cur[j:].lstrip()
            cur = (pre + ("\n\n" + post if post else "")) if pre else post
            changed = True
    return cur, changed


def _load_json_strict(path: Path) -> dict:
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8-sig")
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"配置文件不是合法 JSON，已中止写入以防覆盖原配置：{path} ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"配置文件顶层不是 JSON 对象，已中止写入：{path}")
    return data


def _backup_file(path: Path, stamp: str) -> Path | None:
    if not path.is_file():
        return None
    bak = path.with_name(f"{path.name}.bak-session-titles-{stamp}")
    shutil.copy2(path, bak)
    return bak


def upsert_rule_block(path: Path, block: str, stamp: str, dry_run: bool = False) -> str:
    start = title_config.START_MARKER
    end = title_config.END_MARKER
    if path.is_file():
        raw = path.read_bytes()
        eol = "\r\n" if b"\r\n" in raw else "\n"
        txt = raw.decode("utf-8-sig")
    else:
        eol = "\r\n" if sys.platform.startswith("win") else "\n"
        txt = ""

    norm_block = block.replace("\r\n", "\n").replace("\n", eol)
    if start in txt and end in txt and "<!-- date-topic-title:start -->" not in txt:
        pre = txt[: txt.index(start)]
        post = txt[txt.index(end) + len(end) :]
        new_txt = pre + norm_block + post
        action = "updated"
    else:
        cleaned, had_legacy = _strip_all_marked_blocks(txt)
        cleaned = cleaned.replace("\r\n", "\n").replace("\n", eol)
        if not cleaned.strip():
            new_txt = norm_block + eol
        else:
            new_txt = cleaned.rstrip("\r\n") + eol * 2 + norm_block + eol
        action = "migrated" if had_legacy else ("created" if not path.is_file() else "appended")

    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        _backup_file(path, stamp)
        path.write_bytes(new_txt.encode("utf-8"))
    return action


def remove_rule_block(path: Path, stamp: str, dry_run: bool = False) -> str:
    if not path.is_file():
        return "absent"
    txt = path.read_text(encoding="utf-8-sig")
    cleaned, changed = _strip_all_marked_blocks(txt)
    if not changed:
        return "not_present"
    new_txt = (cleaned.rstrip("\r\n") + "\n") if cleaned.strip() else ""
    if not dry_run:
        _backup_file(path, stamp)
        path.write_text(new_txt, encoding="utf-8")
    return "removed"


def _quote_cmd(exe: str, script: Path) -> str:
    def q(s: str) -> str:
        return f'"{s}"' if " " in s else s
    return f"{q(exe)} {q(str(script))}"


def wire_antigravity_hook(hooks_file: Path, stamp: str, dry_run: bool = False) -> str:
    data = _load_json_strict(hooks_file)
    script = title_config.PACKAGE_DIR / "agy_date_topic_title.py"
    data["date-topic-title"] = {
        "PreInvocation": [
            {
                "type": "command",
                "command": _quote_cmd(sys.executable, script),
                "timeout": 12,
            }
        ]
    }
    if not dry_run:
        hooks_file.parent.mkdir(parents=True, exist_ok=True)
        _backup_file(hooks_file, stamp)
        hooks_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return "configured"


def unwire_antigravity_hook(hooks_file: Path, stamp: str, dry_run: bool = False) -> str:
    if not hooks_file.is_file():
        return "absent"
    data = _load_json_strict(hooks_file)
    if "date-topic-title" not in data:
        return "not_present"
    del data["date-topic-title"]
    if not dry_run:
        _backup_file(hooks_file, stamp)
        hooks_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return "removed"


def wire_claude_hooks(settings_file: Path, skill_file: Path, cfg: dict, stamp: str, dry_run: bool = False) -> dict:
    data = _load_json_strict(settings_file)
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        hooks = {}
        data["hooks"] = hooks

    script = title_config.PACKAGE_DIR / "claude_title_sync.py"
    cmd_str = _quote_cmd(sys.executable, script)
    entry = {"hooks": [{"type": "command", "command": cmd_str, "timeout": 10}]}

    for ev in ("SessionStart", "Stop"):
        arr = hooks.get(ev)
        if not isinstance(arr, list):
            arr = []
        # Replace existing claude_title_sync entry if present, keep all other user hooks untouched
        cleaned = []
        for item in arr:
            raw_item = json.dumps(item, ensure_ascii=False)
            if "claude_title_sync.py" not in raw_item:
                cleaned.append(item)
        cleaned.insert(0, entry)
        hooks[ev] = cleaned

    skill_md = title_config.render_claude_skill(cfg)
    if not dry_run:
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        _backup_file(settings_file, stamp)
        settings_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        skill_file.parent.mkdir(parents=True, exist_ok=True)
        _backup_file(skill_file, stamp)
        skill_file.write_text(skill_md, encoding="utf-8")
    return {"settings": "configured", "skill": "configured"}


def unwire_claude_hooks(settings_file: Path, skill_file: Path, stamp: str, dry_run: bool = False) -> dict:
    res = {"settings": "not_present", "skill": "absent"}
    if settings_file.is_file():
        data = _load_json_strict(settings_file)
        if isinstance(data.get("hooks"), dict):
            changed = False
            for ev in ("SessionStart", "Stop"):
                arr = data["hooks"].get(ev)
                if isinstance(arr, list):
                    kept = [x for x in arr if "claude_title_sync.py" not in json.dumps(x, ensure_ascii=False)]
                    if len(kept) != len(arr):
                        data["hooks"][ev] = kept
                        changed = True
            if changed:
                if not dry_run:
                    _backup_file(settings_file, stamp)
                    settings_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                res["settings"] = "removed"
    if skill_file.is_file():
        if not dry_run:
            _backup_file(skill_file, stamp)
            skill_file.unlink()
        res["skill"] = "removed"
    return res


def wire_hermes_plugin(plugin_dir: Path, stamp: str, dry_run: bool = False) -> str:
    pkg_dir = title_config.PACKAGE_DIR.as_posix()
    init_py = (
        "from pathlib import Path\n"
        "import sys\n"
        f'sys.path.insert(0, "{pkg_dir}")\n'
        "from hermes_title import register_policy\n\n"
        "def register(ctx):\n"
        f"    register_policy(ctx, Path(__file__).resolve().parents[2], {time.time():.3f})\n"
    )
    plugin_yaml = (
        "name: date-topic-title\n"
        "version: 2.0.0\n"
        'description: "日期加分类主题，首轮与第3至10轮复核，保护手动标题，支持Orca同步"\n'
    )
    if not dry_run:
        plugin_dir.mkdir(parents=True, exist_ok=True)
        _backup_file(plugin_dir / "__init__.py", stamp)
        (plugin_dir / "__init__.py").write_text(init_py, encoding="utf-8")
        (plugin_dir / "plugin.yaml").write_text(plugin_yaml, encoding="utf-8")
    return "configured"


def unwire_hermes_plugin(plugin_dir: Path, dry_run: bool = False) -> str:
    if not plugin_dir.is_dir():
        return "absent"
    if not dry_run:
        shutil.rmtree(plugin_dir, ignore_errors=True)
    return "removed"


def ensure_local_config(dry_run: bool = False) -> str:
    local_cfg = title_config.PACKAGE_DIR / "config.json"
    example_cfg = title_config.PACKAGE_DIR / "config.example.json"
    if local_cfg.is_file():
        return "existing_preserved"
    if example_cfg.is_file():
        if not dry_run:
            shutil.copy2(example_cfg, local_cfg)
        return "created_from_example"
    if not dry_run:
        local_cfg.write_text(json.dumps(title_config.DEFAULT_CONFIG, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return "created_from_defaults"


def parse_agents_arg(agents_arg: str, detected: list[str]) -> list[str]:
    text = (agents_arg or "auto").strip().lower()
    if text == "auto":
        return list(detected)
    if text == "all":
        return list(ALL_AGENTS)
    chosen = [x.strip() for x in text.split(",") if x.strip()]
    invalid = [x for x in chosen if x not in ALL_AGENTS]
    if invalid:
        raise ValueError(f"不支持的智能体名称：{', '.join(invalid)}（可选：{', '.join(ALL_AGENTS)} / auto / all）")
    return chosen


def run_install(
    *,
    home: Path | None = None,
    agents_arg: str = "auto",
    config_path: str | None = None,
    dry_run: bool = False,
) -> dict:
    doc = doctor.run_doctor(home=home, config_path=config_path)
    if not doc["ok"]:
        return {"ok": False, "error": "环境体检未通过", "doctor": doc}

    targets = parse_agents_arg(agents_arg, doc["detected_agents"])
    if not targets:
        return {
            "ok": False,
            "error": "未自动检测到任何已安装智能体目录。请指定 --agents antigravity,claude,codex,hermes,grok 或 --agents all。",
            "doctor": doc,
        }

    cfg_status = "explicit_config" if config_path else ensure_local_config(dry_run=dry_run)
    cfg = title_config.load_config(config_path)
    if cfg.get("_config_error"):
        return {"ok": False, "error": cfg["_config_error"], "doctor": doc}

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    py_cmd = "python3" if not sys.platform.startswith("win") else "python"
    results: dict[str, dict] = {}

    try:
        for agent in targets:
            info = doc["agents"][agent]
            rule_path = Path(info["rule_file"])
            block = title_config.render_rule_block(
                cfg, install_dir=title_config.PACKAGE_DIR, python_cmd=py_cmd, agent=agent
            )
            res: dict = {"rule_file": str(rule_path)}
            res["rule_action"] = upsert_rule_block(rule_path, block, stamp, dry_run=dry_run)
            if agent == "antigravity":
                res["hooks_action"] = wire_antigravity_hook(Path(info["hooks_file"]), stamp, dry_run=dry_run)
            elif agent == "claude":
                res["claude_hooks"] = wire_claude_hooks(
                    Path(info["settings_file"]), Path(info["skill_file"]), cfg, stamp, dry_run=dry_run
                )
            elif agent == "hermes":
                res["hermes_plugin"] = wire_hermes_plugin(Path(info["plugin_dir"]), stamp, dry_run=dry_run)
            results[agent] = res
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "details": results}

    return {
        "ok": True,
        "dry_run": dry_run,
        "config_status": cfg_status,
        "installed_agents": targets,
        "details": results,
    }


def run_uninstall(
    *,
    home: Path | None = None,
    agents_arg: str = "all",
    config_path: str | None = None,
    dry_run: bool = False,
) -> dict:
    doc = doctor.run_doctor(home=home, config_path=config_path)
    targets = parse_agents_arg(agents_arg, doc["detected_agents"])
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    results: dict[str, dict] = {}
    for agent in targets:
        info = doc["agents"][agent]
        res: dict = {"rule_action": remove_rule_block(Path(info["rule_file"]), stamp, dry_run=dry_run)}
        if agent == "antigravity":
            res["hooks_action"] = unwire_antigravity_hook(Path(info["hooks_file"]), stamp, dry_run=dry_run)
        elif agent == "claude":
            res["claude_hooks"] = unwire_claude_hooks(
                Path(info["settings_file"]), Path(info["skill_file"]), stamp, dry_run=dry_run
            )
        elif agent == "hermes":
            res["hermes_plugin"] = unwire_hermes_plugin(Path(info["plugin_dir"]), dry_run=dry_run)
        results[agent] = res
    return {"ok": True, "dry_run": dry_run, "uninstalled_agents": targets, "details": results}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Install or uninstall AI session-titles across agents.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Run pre-install environment check only")
    mode.add_argument("--install", action="store_true", help="Install rules and hooks")
    mode.add_argument("--uninstall", action="store_true", help="Uninstall rules and hooks cleanly")
    parser.add_argument("--agents", default="auto", help="auto | all | comma list (antigravity,claude,codex,hermes,grok)")
    parser.add_argument("--home", help="Override user home directory (useful for isolated testing)")
    parser.add_argument("--config", help="Optional path to config.json")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files")
    parser.add_argument("--yes", action="store_true", help="Non-interactive confirmation flag")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args(argv)

    home = Path(args.home) if args.home else None
    if args.check:
        res = doctor.run_doctor(home=home, config_path=args.config)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            doctor.print_human(res)
        return 0 if res["ok"] else 1

    if not args.dry_run and not args.yes:
        if sys.stdin.isatty():
            verb = "安装" if args.install else "卸载"
            ans = input(f"确认执行{verb}（改动前会自动备份原文件）？[y/N] ").strip().lower()
            if ans not in ("y", "yes"):
                print("已取消。")
                return 0
        else:
            print("[提示] 非交互环境下修改文件请显式传入 --yes（或使用 --dry-run 预演）。")
            return 2

    if args.install:
        res = run_install(home=home, agents_arg=args.agents, config_path=args.config, dry_run=args.dry_run)
    else:
        res = run_uninstall(home=home, agents_arg=args.agents, config_path=args.config, dry_run=args.dry_run)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if res.get("ok"):
            verb = "预演" if args.dry_run else ("安装" if args.install else "卸载")
            print(f"[成功] {verb}完成：{', '.join(res.get('installed_agents') or res.get('uninstalled_agents') or [])}")
            for k, v in (res.get("details") or {}).items():
                print(f"  - {k}: {v}")
        else:
            print("[失败]", res.get("error"))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
