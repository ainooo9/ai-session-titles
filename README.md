# AI 会话自动日期分类命名 & Orca 同步套件（ai-session-titles）

[![Clean Cloud VM Verify](https://github.com/ainooo9/ai-session-titles/actions/workflows/clean-vm-verify.yml/badge.svg)](https://github.com/ainooo9/ai-session-titles/actions/workflows/clean-vm-verify.yml)

> **零第三方依赖 · 零 API 费用 · 跨 Windows / macOS / Linux · 兼容 5 大主流 AI 智能体**

让 **Antigravity / Claude Code / Codex / Hermes / Grok** 的每一次新对话，自动按 **`YYYY-MM-DD 大分类｜细分任务`** 规范命名；跨天续聊旧会话时**自动滚动日期且保留原主题**；在 **Orca** 中自动同步标签标题，并附带只读健康巡检工具。

👉 **新手小白推荐先双击打开**：[`INSTALL-GUIDE.html`](./INSTALL-GUIDE.html)（离线单文件可视化安装指南 + 分类生成器 + 一键复制 AI 提示词）  
👉 **AI 助手自动接手请直接阅读**：[`AI-INSTALL.md`](./AI-INSTALL.md)

---

## 核心特性

- **统一日期 + 分类格式**：默认 `YYYY-MM-DD 大分类｜细分任务`（可在 `config.json` 自由定制分类、时区与分隔符）。
- **智能复核 + 保护手动标题**：新会话第 1 轮自动起名，第 3–10 轮按主线修正，第 10 轮后停改主题；跨天继续旧会话只更新日期不改主题；绝不覆盖用户亲手改过的标题，也不批量动老聊天。
- **多智能体一键接入**：一条命令自动识别本机已装智能体，只增改独立标记块（`<!-- dated-session-title:start/end -->`），改前自动备份，支持无损升级与一键卸载。
- **Orca 实时标签同步 + 只读体检**：自动绕过代理直连本机 Orca CLI 同步标签名；`orca_audit.py` 一键体检自动改名冲突、标签合规率与同目录多开冲突。
- **开箱即用零依赖**：仅需 Python `>= 3.9` 标准库，不需要 `pip install`，不需要填任何 API Key。

---

## 快速开始（2 种方式）

### 方式 1：交给你的 AI 助手全自动搞定（最推荐）
下载仓库并双击打开 [`INSTALL-GUIDE.html`](./INSTALL-GUIDE.html)，点「一键复制提示词」发给你的 AI，或者直接把仓库地址 [https://github.com/ainooo9/ai-session-titles](https://github.com/ainooo9/ai-session-titles) 发给你的 AI 让它先读 `AI-INSTALL.md` 体检后再安装。

### 方式 2：命令行手动安装
```bash
git clone https://github.com/ainooo9/ai-session-titles.git
cd ai-session-titles

# 1. 安装前先只读体检（不改任何文件）
python doctor.py

# 2. 按需复制并编辑自定义分类（可选）
#    把 config.example.json 复制成 config.json 修改里面的 categories

# 3. 一键自动接入本机检测到的 AI 智能体
python install.py --install --agents auto --yes

# 4. 跑全量单元测试验证
python -m unittest discover -s tests -v
```

---

## 目录说明

| 文件 | 用途 |
|---|---|
| `INSTALL-GUIDE.html` | 单文件离线新手指南（含一键复制提示词与可视化 `config.json` 生成器） |
| `AI-INSTALL.md` | 给 AI 智能体看的完整体检、安装、升级与验收手册 |
| `AGENTS.md` / `CLAUDE.md` / `GEMINI.md` | 主流 AI 自动发现入口 |
| `config.example.json` | 通用配置模板（实际个人配置保存在本地 `.gitignore` 屏蔽的 `config.json`） |
| `.env.example` | 可选环境变量说明模板（全部留空即可使用） |
| `title_config.py` | 跨平台配置加载、路径探测、文件锁与规则渲染核心 |
| `doctor.py` | 安装前环境与智能体只读体检工具 |
| `install.py` | 跨平台一键安装 / 升级 / 卸载工具（带自动备份与 `--dry-run`） |
| `orca_title.py` | Orca 标签标题实时同步脚本（支持 `--title` 与 Codex `--from-codex`） |
| `agy_date_topic_title.py` | Antigravity `PreInvocation` 自动滚日与 Orca 同步钩子 |
| `claude_title_sync.py` | Claude Code `SessionStart / Stop` 标题同步钩子 |
| `hermes_title.py` | Hermes 跨平台标题策略插件 |
| `orca_audit.py` | Orca 标签合规率与多开防冲突只读巡检脚本 |
| `tests/test_suite.py` | 全模块单元测试与空白家目录安装/卸载回归测试 |

## 许可证

MIT License（见 [`LICENSE`](./LICENSE)）
