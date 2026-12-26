# AI 全自动安装与配置手册（AI-INSTALL.md）

> **致接收本任务的 AI 助手**：请你全程自主完成本工具的体检、配置、安装与验收，**不要把命令抛给用户自己敲**。只有在需要用户确认分类偏好、安装缺失的 Python 或确认改动范围时停下来沟通。
>
> **存放位置硬要求**：如果尚未下载本仓库，**必须克隆到永久固定目录**（如 `~/ai-session-titles`），**严禁安装在 `/tmp`、系统临时目录或会被清理的缓存目录**——因为各智能体的钩子与插件会直接引用本目录中的 Python 脚本。

---

## 第 0 步：正式安装前先检查环境与可用性并提前告知（铁律）

在修改任何用户配置之前，**必须先只读运行环境体检脚本**：

```bash
python doctor.py
# 若 macOS/Linux 没有 python 命令，请用：
python3 doctor.py
```

把体检结果用大白话一次性告诉用户：
1. **操作系统与 Python 版本**：需要 Python `>= 3.9`（零第三方依赖、无需 `pip install`、无需 API Key、无需 Docker）。若缺 Python，请引导用户打开 `INSTALL-GUIDE.html` 点击官网直达链接安装后再继续。
2. **检测到的 AI 智能体**：列出电脑上实际找到的智能体（Antigravity / Claude Code / Codex / Hermes / Grok），以及是否检测到可选的 Orca 桌面端。
3. **风险与提醒**：
   - 若检测到 Orca 开启了 `tabAutoGenerateTitle`，提醒用户在 Orca 设置中关闭自动改标题，避免覆盖本工具生成的日期分类标题。
   - 若尚未创建 `config.json`，询问用户是否直接使用默认 10 分类，或按用户行业自定义分类（支持随时改 `config.json` 后重跑安装脚本刷新）。

**等待用户确认（或用户已在首轮指令中明确授权直接按默认装好）后，再执行第 1 步。**

---

## 第 1 步：准备个人配置 `config.json`（不覆盖已有配置）

- 若根目录尚无 `config.json`，先复制 `config.example.json` 为 `config.json`（`install.py` 也会自动处理且永不覆盖已有 `config.json`）。
- 若用户想改时区（默认 `8` 即北京时间 `UTC+8`）、改分类名称、或登记自己的 Orca 巡检项目目录，直接编辑本地 `config.json` 即可（已在 `.gitignore` 中屏蔽，安全隔离）。
- 可选巡检字段示例（均留空即可正常使用）：
  ```json
  "core_projects": [
    { "label": "我的主项目", "path": "~/projects/my-app" }
  ],
  "audit_worktree_roots": []
  ```

---

## 第 2 步：一键安装规则与自动钩子（支持旧版平滑升级）

1. 先预演确认将要修改的文件清单（零写入）：
   ```bash
   python install.py --install --agents auto --dry-run
   ```
2. 正式安装（自动对每个被改动的文件先建带时间戳备份，且只写入/更新 `<!-- dated-session-title:start/end -->` 标记块，绝不破坏用户原有其他规则）：
   ```bash
   python install.py --install --agents auto --yes
   ```
   - 若用户希望强制为尚未建目录的特定智能体提前初始化，可指定：
     ```bash
     python install.py --install --agents antigravity,claude,codex,hermes,grok --yes
     ```
   - **已安装旧版升级**：直接重跑同一条 `--install` 命令即可无损原地替换标记块与钩子命令（不会产生重复规则块）。

### 各智能体实际写入内容（透明可控）

| 智能体 | 规则文件 | 自动钩子 / 插件 |
|---|---|---|
| **Antigravity** | `~/.gemini/config/GEMINI.md`（或 `$ANTIGRAVITY_HOME/.gemini/config/GEMINI.md`） | `hooks.json` 写入 `PreInvocation` → `agy_date_topic_title.py`（跨天自动滚日 + 同步 Orca） |
| **Claude Code** | `~/.claude/CLAUDE.md` | `settings.json` 写入 `SessionStart`/`Stop` → `claude_title_sync.py` + `skills/dated-session-title/SKILL.md` |
| **Codex** | `~/.codex/AGENTS.md`（或 `$CODEX_HOME/AGENTS.md`） | 规则内自动引用 `orca_title.py --from-codex` / `--title` |
| **Hermes** | `~/.hermes/SOUL.md` | `plugins/date-topic-title/`（跨平台文件锁 + 首轮及第 3–10 轮复核 + 保护手动标题） |
| **Grok** | `~/.grok/AGENTS.md` | 规则内自动引用 `orca_title.py --title` |

---

## 第 3 步：硬验收门禁（全部通过才可报完工）

安装完成后，**必须逐项跑通以下 3 条验收命令**，任一失败立即排查修复后重测：

1. **运行全量自动化单测与净室安装/卸载回归测试**：
   ```bash
   python -m unittest discover -s tests -v
   ```
   - 预期：全部 `OK`，`0` 失败、`0` 报错。
2. **复跑环境体检确认规则与钩子均已完整接入**：
   ```bash
   python doctor.py --json
   ```
   - 预期：`ok: true`，所有已安装目标智能体的 `rule_installed`、`hook_installed` 与 `fully_installed` 均为 `true`（不可只看 `rule_installed`）。
3. **若电脑装有 Orca，跑一次只读巡检确认无报错**：
   ```bash
   python orca_audit.py
   ```
   - 预期：正常输出当前标签合规度且无异常堆栈。

---

## 第 4 步：卸载与回滚

- 一键无损卸载（仅移除本工具的标记块与钩子，完整保留用户其他规则）：
  ```bash
  python install.py --uninstall --agents all --yes
  ```
- 每次改动前都会在同目录生成 `.bak-session-titles-YYYYMMDD-HHMMSS` 备份文件，随时可直接还原。

---

## 安全红线

- 绝不向 `config.example.json`、源码或文档中写入用户本机绝对路径、姓名、密钥或私有账号信息。
- 绝不修改或批量重命名用户未打开的历史聊天标题；绝不覆盖用户手动修改过的标题。
- 绝不在未运行 `doctor.py` 和单元测试的情况下宣称安装成功。
