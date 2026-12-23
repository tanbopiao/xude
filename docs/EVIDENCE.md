# EVIDENCE · 声称即对账

## 声称即对账表

| 产品声称 | 证据类型 | 如何复现 | 预期结果 |
| --- | --- | --- | --- |
| 从 Claude Code / Codex 会话日志中挖出你的工作画像，生成一份带日期凭据的 `you.md`，让你的智能体开工前先读懂你。 | README 审读 | 阅读 README.md 开头定位节 | 定位与仓库内容一致 |
| 可经 `python3` 运行 | 命令实测 | `python3 xude.py                 # 只读计划：文件数/会话数/消息数` | 命令可跑通，输出与 README 一致 |

## 证据待补

本仓为存量仓，产品能力的逐项对账表待补；当前以 README 为权威说明，未在此编造数值。

## 一键复现

```bash
python3 xude.py                 # 只读计划：文件数/会话数/消息数

```

## 回链

维护者站点与成果总册：[huodouai.com](https://huodouai.com)
