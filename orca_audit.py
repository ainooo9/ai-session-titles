# -*- coding: utf-8 -*-
"""Read-only health audit for Orca tabs, dated session titles, and workspace conflicts.

100% read-only: never modifies Orca SQLite DB, never deletes worktrees, never alters history.
Cross-platform (Windows / macOS / Linux) and fully config-driven via config.json.

Usage:
  python orca_audit.py
  python orca_audit.py --json
  python orca_audit.py --config /path/to/config.json
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import title_config  # noqa: E402


def norm_path(p: str) -> str:
    return os.path.normcase(os.path.normpath((p or "").strip()))


def read_orca_state(cfg: dict, db_override: str | Path | None = None) -> dict:
    db_path = Path(db_override).expanduser() if db_override else title_config.detect_orca_db(cfg)
    if not db_path or not db_path.is_file():
        return {"error": "未检测到 Orca 数据库（profile-state.db）；若未使用 Orca 可忽略本巡检。"}
    uri = f"file:{db_path.as_posix()}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        docs: dict = {"_db_path": str(db_path)}
        for dom in ("settings", "repos", "projects", "folderWorkspaces", "projectGroups"):
            row = con.execute("SELECT payload FROM profile_state_documents WHERE domain = ?", (dom,)).fetchone()
            docs[dom] = json.loads(row[0]) if row else None

        tabs_by_wt = {}
        rows = con.execute(
            "SELECT part_key, payload FROM profile_state_document_parts "
            "WHERE domain = 'workspaceSession' AND part_key LIKE '[\"tabsByWorktree\",%'"
        ).fetchall()
        for pk, pl in rows:
            try:
                key_arr = json.loads(pk)
                wt_id = key_arr[1] if isinstance(key_arr, list) and len(key_arr) >= 2 else pk
                tabs_by_wt[wt_id] = json.loads(pl)
            except Exception:
                continue
        docs["tabsByWorktree"] = tabs_by_wt
        return docs
    finally:
        con.close()


def git_worktree_safety(path: Path) -> dict:
    if not path.exists():
        return {"exists": False}
    br = subprocess.run(["git", "-C", str(path), "branch", "--show-current"], capture_output=True, text=True, encoding="utf-8", errors="ignore")
    ahead = subprocess.run(["git", "-C", str(path), "log", "main..HEAD", "--oneline"], capture_output=True, text=True, encoding="utf-8", errors="ignore")
    st = subprocess.run(["git", "-C", str(path), "status", "--short"], capture_output=True, text=True, encoding="utf-8", errors="ignore")
    ahead_lines = [x for x in ahead.stdout.splitlines() if x.strip()]
    dirty_lines = [x for x in st.stdout.splitlines() if x.strip()]
    non_lock_dirty = [x for x in dirty_lines if not x.strip().endswith("package-lock.json")]
    return {
        "exists": True,
        "branch": br.stdout.strip(),
        "ahead_commits": len(ahead_lines),
        "dirty_total": len(dirty_lines),
        "dirty_non_lock": non_lock_dirty,
    }


def build_report(cfg: dict | None = None, db_override: str | Path | None = None) -> dict:
    c = cfg or title_config.load_config()
    tz = title_config.get_timezone(c)
    today = title_config.today_str(c)
    dated_re = title_config.build_category_dated_regex(c)
    any_dated_re = title_config.ANY_DATED_RE

    state = read_orca_state(c, db_override=db_override)
    if "error" in state:
        return state

    settings = state.get("settings") or {}
    repos = state.get("repos") or []
    folders = state.get("folderWorkspaces") or []
    tabs_by_wt = state.get("tabsByWorktree") or {}

    repo_paths = {norm_path(r.get("path", "")): r for r in repos if isinstance(r, dict)}
    folder_map = {f"folder:{f.get('id')}": f for f in folders if isinstance(f, dict)}
    repo_map = {r.get("id"): r for r in repos if isinstance(r, dict)}

    # 1. Optional core projects check (configured in user's private config.json)
    core_status = []
    for item in (c.get("core_projects") or []):
        if not isinstance(item, dict) or not item.get("path"):
            continue
        p = Path(str(item["path"])).expanduser()
        np = norm_path(str(p))
        in_orca = np in repo_paths
        has_card = (p / "PROJECT-STATUS.md").is_file()
        core_status.append({
            "label": str(item.get("label") or p.name),
            "path": str(p),
            "in_orca": in_orca,
            "orca_name": repo_paths[np].get("displayName") if in_orca else None,
            "has_status_card": has_card,
        })

    # 2. Shared folder path collisions
    by_folder_path = defaultdict(list)
    for f in folders:
        if isinstance(f, dict):
            fp = norm_path(f.get("folderPath") or "")
            if fp:
                by_folder_path[fp].append(f.get("name") or f.get("id"))
    shared_dummy_folders = [
        {"path": fp, "workspaces": names}
        for fp, names in by_folder_path.items()
        if len(names) > 1
    ]

    # 3. Open tabs & title compliance
    def wt_label(wt_id: str) -> str:
        if wt_id in folder_map:
            f = folder_map[wt_id]
            return f"{f.get('name')} (文件夹->{f.get('folderPath')})"
        if "::" in wt_id:
            parts = wt_id.split("::")
            rid = parts[0]
            rname = repo_map.get(rid, {}).get("displayName", rid[:8])
            return f"{rname} :: {parts[-1]}"
        return wt_id

    tabs_summary = []
    missing_title = []
    stale_date = []
    multi_tab_warnings = []

    for wt_id, tabs in tabs_by_wt.items():
        if not isinstance(tabs, list) or not tabs:
            continue
        label = wt_label(wt_id)
        if len(tabs) >= 2:
            multi_tab_warnings.append({"workspace": label, "tab_count": len(tabs)})
        for t in tabs:
            if not isinstance(t, dict):
                continue
            title = (t.get("customTitle") or t.get("title") or "").strip()
            is_standard = bool(dated_re.match(title))
            m_any = any_dated_re.match(title)
            rec = {
                "workspace": label,
                "title": title or "(空标题)",
                "standard": is_standard,
                "date": m_any.group(1) if m_any else None,
            }
            tabs_summary.append(rec)
            if not is_standard:
                missing_title.append(rec)
            elif m_any and m_any.group(1) < today:
                stale_date.append(rec)

    # 4. Optional worktree safety scan (configured in private config.json)
    misplaced_worktrees = []
    for root_str in (c.get("audit_worktree_roots") or []):
        wt_root = Path(str(root_str)).expanduser()
        if not wt_root.is_dir():
            continue
        for child in sorted(wt_root.iterdir()):
            if not child.is_dir():
                continue
            safety = git_worktree_safety(child)
            open_tabs = sum(
                len(tabs) for wt_id, tabs in tabs_by_wt.items()
                if child.name in wt_id and isinstance(tabs, list)
            )
            safe_to_remove = (
                safety.get("ahead_commits", 0) == 0
                and len(safety.get("dirty_non_lock", [])) == 0
            )
            misplaced_worktrees.append({
                "name": child.name,
                "path": str(child),
                "open_tabs": open_tabs,
                "safe_no_unique_code": safe_to_remove,
                **safety,
            })

    # 5. Recent sync error logs
    log_errors = []
    sync_log = title_config.get_log_path(c)
    if sync_log.is_file():
        log_errors = [ln for ln in sync_log.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()][-10:]

    return {
        "checked_at": datetime.now(tz).strftime(f"%Y-%m-%d %H:%M:%S ({title_config.tz_label(c)})"),
        "orca_db": state.get("_db_path"),
        "categories": c["categories"],
        "tab_auto_generate_title": settings.get("tabAutoGenerateTitle"),
        "sync_log_recent_errors": log_errors,
        "core_projects": core_status,
        "total_open_tabs": len(tabs_summary),
        "standard_title_tabs": len(tabs_summary) - len(missing_title),
        "non_standard_tabs": missing_title,
        "stale_date_tabs": stale_date,
        "shared_dummy_folders": shared_dummy_folders,
        "multi_tab_workspaces": multi_tab_warnings,
        "misplaced_worktrees": misplaced_worktrees,
    }


def print_human(rep: dict) -> None:
    if "error" in rep:
        print("[提示]", rep["error"])
        return
    print(f"=== Orca 会话与标题健康巡检 ({rep['checked_at']}) ===")
    auto_val = rep["tab_auto_generate_title"]
    if auto_val is False:
        auto_note = "正常：已关闭，不会和脚本打架"
    elif auto_val is True:
        auto_note = "注意：已开启，建议在 Orca 设置中关闭防覆盖"
    else:
        auto_note = "未显式设置（默认为关闭或未初始化）"
    print(f"1. 自动改标题冲突检查：tabAutoGenerateTitle = {auto_val} ({auto_note})")
    print(f"   标题同步错误日志：{len(rep['sync_log_recent_errors'])} 条")

    if rep["core_projects"]:
        print("\n2. 固定项目抽屉 & 状态接续卡：")
        for p in rep["core_projects"]:
            ok_o = "已在Orca" if p["in_orca"] else "未导入"
            ok_c = "有状态卡" if p["has_status_card"] else "缺状态卡"
            print(f"   - {p['label']:28s} | {ok_o} | {ok_c} | {p['path']}")

    print(f"\n3. 当前打开标签标题合规度：{rep['standard_title_tabs']} / {rep['total_open_tabs']} 合规")
    if rep["non_standard_tabs"]:
        print("   未按统一日期分类命名的打开标签：")
        for t in rep["non_standard_tabs"]:
            print(f"   - [{t['workspace']}] -> {t['title']}")
    if rep["stale_date_tabs"]:
        print("   日期早于今天的打开标签（续聊时会自动滚动为今天）：")
        for t in rep["stale_date_tabs"]:
            print(f"   - [{t['workspace']}] -> {t['title']}")

    if rep["shared_dummy_folders"]:
        print("\n4. [目录撞车提醒] 多个 Orca 文件夹共享同一个物理目录：")
        for s in rep["shared_dummy_folders"]:
            print(f"   - {s['path']} 被 {len(s['workspaces'])} 个工作区共用：{', '.join(s['workspaces'])}")

    if rep["multi_tab_workspaces"]:
        print("\n5. [并发防冲突提醒] 同时打开 >=2 个标签的工作区：")
        for m in rep["multi_tab_workspaces"]:
            print(f"   - {m['workspace']}（{m['tab_count']} 个标签）")

    if rep["misplaced_worktrees"]:
        print("\n6. [工作树安全评估] 待核查 worktree：")
        for w in rep["misplaced_worktrees"]:
            code_tag = "无独有代码改动" if w["safe_no_unique_code"] else f"有未提交/独有改动({w['ahead_commits']}提交, {w['dirty_non_lock']})"
            print(f"   - {w['name']} | 打开标签={w['open_tabs']} | {code_tag}")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Read-only audit for Orca tabs and dated session titles.")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    parser.add_argument("--config", help="Optional path to config.json")
    parser.add_argument("--orca-db", help="Optional path to Orca profile-state.db")
    args = parser.parse_args(argv)
    cfg = title_config.load_config(args.config)
    rep = build_report(cfg=cfg, db_override=args.orca_db)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print_human(rep)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
