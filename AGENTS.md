# AI 安装与接手入口（AGENTS.md）

收到用户要求安装、升级、配置、定制分类或卸载本工具时，**动手前必须先完整阅读根目录的 `AI-INSTALL.md`**。

硬规则：
1. 正式修改任何文件之前，必须先运行 `python doctor.py`（或 `python3 doctor.py`）检查环境并如实告知用户。
2. 个人分类与本机路径只写入本地 `config.json`（已被 `.gitignore` 屏蔽），不要改脏通用源码。
3. 完成后必须跑通 `python -m unittest discover -s tests -v` 与 `python doctor.py --json` 验收，再用大白话汇报结果。
