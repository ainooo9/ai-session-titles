# Antigravity / Gemini 自动发现入口（GEMINI.md）

收到用户要求安装、升级、配置或卸载本会话命名工具时，**动手前必须先完整阅读根目录的 `AI-INSTALL.md`**。

硬规则：
1. 正式修改任何配置之前，必须先运行 `python doctor.py`（或 `python3 doctor.py`）完成环境与可用性体检并向用户说明。
2. 个人分类与路径只保存在本地 `config.json`，切勿硬编码进通用脚本。
3. 安装完毕后必须跑通 `python -m unittest discover -s tests -v` 与 `python doctor.py --json` 全部验收门禁。
