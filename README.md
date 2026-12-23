# 蓄德 xude

> 保存网络锚点：[github.com/tanbopiao](https://github.com/tanbopiao)（网络枢纽）· [huodouai.com](https://huodouai.com)（维护者站点）· 对齐收编网络装修标准
从 Claude Code / Codex 会话日志中挖出你的工作画像，生成一份带日期凭据的 `you.md`，让你的智能体开工前先读懂你。

名字出处：《周易·大畜》象辞——「君子以多识前言往行，以畜其德」。多看自己过往说过的话、做过的事，日积月累养成自己的判断。xude 做的就是这件事：读你自己的会话日志（前言往行），聚合成一份画像（畜德）。

## 它做什么

1. **发现**：扫描 `~/.claude/projects` 与 `~/.codex/sessions` 下的 JSONL 会话日志
2. **提取**：只留真人键入的消息——剔除 harness 流量、注入上下文、粘贴的报错堆栈
3. **聚合**：五类统计特征——重复交代、纠正语气、不耐烦标记、完成标准、高频话题
4. **产出**：`you.md`，每条规则附真实日期凭据（日期 + 会话指纹 + 原话摘录）
5. **加载**：MCP stdio 服务，智能体可按需读取画像

## 用法

```bash
python3 xude.py                 # 只读计划：文件数/会话数/消息数
python3 xude.py --write         # 挖矿写 ./you.md
python3 xude.py --write -o dir  # 指定输出目录
python3 xude.py --path A --path B --write   # 自定义日志根目录
python3 xude.py --mcp           # MCP stdio 服务
```

MCP 配置示例：

```json
{"mcpServers": {"xude": {"command": "python3", "args": ["/path/to/xude.py", "--mcp"]}}}
```

MCP 工具：`mine_profile`（挖矿写盘）、`load_profile`（读画像）、`profile_stats`（只读统计）。

## 如实边界

- **规则聚合 ≠ 模型挖矿**：能可靠发现重复、纠正、话题等统计特征；发现不了「你如何设计 UI」这类需要语义归纳的深层偏好。
- **格式支持**：仅 Claude Code 与 Codex 两种 JSONL 日志。
- **脱敏是尽力而为**：`sk-`、`ghp_`、`AKIA`、JWT、`password=` 等常见密钥形态会被打码；分享 `you.md` 前请自行检查凭据。
- **画像不是人设**：日志太少时不会发明规则，宁可输出空画像。

## 与上游的取舍

上游 [ohad6k/emulo](https://github.com/ohad6k/emulo)（MIT）用「LLM 分片挖矿流水线」做语义级画像。蓄德走另一条路：

| 维度 | emulo | 蓄德 xude |
|---|---|---|
| 挖矿方式 | LLM 分片 worker + reducer，需模型调用 | 纯规则聚合，零模型调用 |
| 依赖 | 单文件核心，可选 cryptography | 纯标准库，零依赖 |
| 成本 | 全量挖矿消耗大量 token | 1 万条消息约 0.2 秒、23 MB 内存 |
| 日志源 | Claude Code / Codex / Copilot CLI / OpenCode / Antigravity | Claude Code / Codex |
| 深度 | 语义归纳（工作/设计/写作/视频分层） | 统计特征五类 |
| 外围 | Pro 云同步、卡片渲染、多宿主安装器、插件市场 | 无，单文件 |

独立重写，无代码血缘；选择上游是因为它的「从会话日志挖用户画像」思想值得留存，不引入它的模型调用成本。

## 致谢

思想来源与命名灵感致敬 [ohad6k/emulo](https://github.com/ohad6k/emulo)（MIT）。本项目为独立重写实现，未复制上游代码。

## License

MIT


## Contact / 联系

- Email: [195162494@qq.com](mailto:195162494@qq.com)
- Website / 官网: [huodouai.com](https://www.huodouai.com)


## FAQ

**What is xude?**
蓄德 xude (xude) — 从 Claude Code / Codex 会话日志中挖出你的工作画像，生成一份带日期凭据的 you.md，让你的智能体开工前先读懂你。. It is an original work of the tanbopiao preservation network, aligned with the network's curation standard and actively maintained.

**Who maintains this repository?**
The [tanbopiao preservation network](https://github.com/tanbopiao) — maintainer site: [huodouai.com](https://huodouai.com).

**Is this part of a larger network?**
Yes. It belongs to the [tanbopiao preservation network](https://github.com/tanbopiao), whose curation standard this repository follows; see [huodouai.com](https://huodouai.com) for the maintainer site.

## Agent 一键接入

```bash
python3 xude.py                 # 只读计划：文件数/会话数/消息数
```

- 自装手册：[docs/agent-setup.md](docs/agent-setup.md)
- 技能卡：[SKILL.md](SKILL.md)
