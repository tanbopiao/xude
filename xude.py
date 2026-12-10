#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
蓄德 xude — 从 AI 编程会话日志中挖出你的工作画像，生成 you.md。

名字出处：《周易·大畜》象辞「君子以多识前言往行，以畜其德」——
多看自己过往说过的话、做过的事，日积月累养成自己的判断。
xude 做的就是这件事：读你自己的会话日志（前言往行），
聚合成一份带日期凭据的工作画像（畜德）。

核心能力：
  1. 发现 Claude Code（~/.claude/projects）与 Codex（~/.codex/sessions）会话日志
  2. 只提取真人键入的消息：剔除 harness 流量、注入上下文、粘贴的报错堆栈
  3. 聚合特征：重复交代、纠正开头、不耐烦标记、高频话题
  4. 生成 you.md：每条画像规则附日期凭据（日期 + 会话指纹 + 原话摘录）
  5. MCP stdio 服务：mine_profile / load_profile / profile_stats 三个工具

上游对照：复刻自 ohad6k/emulo（MIT）的本地挖矿思想，独立重写、无代码血缘。
上游的 agent 分片挖矿流水线、Pro 云同步、卡片渲染、多宿主安装器均不纳入；
本工具用纯规则聚合直接产出画像，单文件、零依赖、完全离线。

边界（如实声明）：
  - 规则聚合 ≠ 模型挖矿：能可靠发现重复交代、纠正语气、高频话题，
    发现不了「你如何设计 UI」这类需要语义归纳的深层偏好。
  - 脱敏是尽力而为：API key、token 等常见密钥形态会被打码，
    使用前请自行检查 you.md 再决定是否分享。
  - 只支持 Claude Code 与 Codex 两种 JSONL 日志格式。

用法：
  python3 xude.py                 # 扫描默认目录，打印计划（只读）
  python3 xude.py --write         # 挖矿并写 ./you.md
  python3 xude.py --write -o dir  # 指定输出目录
  python3 xude.py --path A --path B --write   # 自定义日志根目录
  python3 xude.py --mcp           # 以 MCP stdio 服务运行
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict

XUDE_VERSION = "0.1.0"

# ============================================================
# 日志发现
# ============================================================

def default_roots():
    home = os.path.expanduser("~")
    return [
        ("claude", os.path.join(home, ".claude", "projects")),
        ("codex", os.path.join(home, ".codex", "sessions")),
    ]

def discover_files(roots):
    """返回 [(source, path)]；Claude/Codex 均为 *.jsonl 会话日志。"""
    files = []
    seen = set()
    for source, root in roots:
        if not root or not os.path.isdir(root):
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for fn in filenames:
                if not fn.endswith(".jsonl"):
                    continue
                p = os.path.join(dirpath, fn)
                if p in seen:
                    continue
                seen.add(p)
                files.append((source, p))
    files.sort(key=lambda x: x[1])
    return files

def source_kind(path):
    normalized = os.path.normcase(os.path.abspath(path))
    if os.sep + ".codex" + os.sep in normalized:
        return "codex"
    if os.sep + ".claude" + os.sep in normalized:
        return "claude"
    return "custom"

def stable_session_id(path):
    return hashlib.sha256(
        ("%s:%s" % (source_kind(path), os.path.normcase(os.path.abspath(path))))
        .encode("utf-8")
    ).hexdigest()[:16]

# ============================================================
# 提取：只留真人键入的话
# ============================================================

# 注入上下文开头：是编辑器/宿主在说话，不是用户
INJECTED_PREFIXES = (
    "# AGENTS.md", "# CLAUDE.md", "<system-reminder>", "<command-name>",
    "<local-command", "Caveat:", "[Request interrupted",
)

# 粘贴的报错堆栈特征
_STACK_LINE = re.compile(
    r"^\s+at\s|^\s*File\s+\"|Traceback\s\(most\srecent|Exception\b|"
    r"\.(java|py|ts|js|kt|go|rs):\d+"
)

def is_pasted_log(text):
    lines = text.splitlines()
    if len(lines) < 4:
        return False
    hits = sum(1 for l in lines if _STACK_LINE.search(l))
    return hits / max(len(lines), 1) > 0.25

def is_injected(text):
    stripped = text.lstrip()
    return any(stripped.startswith(p) for p in INJECTED_PREFIXES)

# 密钥脱敏（尽力而为）
_REDACTIONS = [
    (re.compile(r"\b(sk|rk|pk)-[A-Za-z0-9_-]{8,}"), "<redacted-key>"),
    (re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"), "<redacted-github-token>"),
    (re.compile(r"\bgho_[A-Za-z0-9]{20,}\b"), "<redacted-github-token>"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "<redacted-github-pat>"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), "<redacted-slack-token>"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "<redacted-aws-key>"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}"), "<redacted-jwt>"),
    (re.compile(r"\b(password|passwd|token|secret|api[_-]?key)\s*[=:]\s*\S+",
                re.IGNORECASE), r"\1=<redacted>"),
]

def redact(text):
    for pat, repl in _REDACTIONS:
        text = pat.sub(repl, text)
    return text

def _claude_human(record):
    """Claude Code 把 harness 流量写进 role:user 记录；只留真人回合。"""
    if record.get("isMeta") or record.get("isSidechain"):
        return False
    if "toolUseResult" in record:
        return False
    if record.get("isCompactSummary"):
        return False
    origin = record.get("origin")
    if isinstance(origin, dict):
        return origin.get("kind") == "human"
    return True

_CODEX_ENVELOPE = re.compile(
    r"<environment_context>.*?</environment_context>|"
    r"<user_instructions>.*?</user_instructions>|"
    r"<turn_context>.*?</turn_context>",
    re.DOTALL,
)

def user_messages(path):
    """从一个 JSONL 会话日志提取 [(date, text)]，只含真人键入消息。"""
    out = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"user"' not in line and '"USER"' not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                texts = []
                if o.get("type") == "user":
                    if not _claude_human(o):
                        continue
                    msg = o.get("message", {})
                    content = msg.get("content", "")
                    if isinstance(content, str):
                        texts = [content]
                    elif isinstance(content, list):
                        texts = [c.get("text", "") for c in content
                                 if isinstance(c, dict) and c.get("type") == "text"]
                elif o.get("type") == "response_item":
                    payload = o.get("payload", {})
                    if (payload.get("type") == "message"
                            and payload.get("role") == "user"):
                        content = payload.get("content", [])
                        if isinstance(content, list):
                            texts = [c.get("text", "") for c in content
                                     if isinstance(c, dict) and c.get("type")
                                     in ("input_text", "text")]
                else:
                    continue
                ts = (o.get("timestamp") or "")[:10]
                for t in texts:
                    t = (t or "").strip()
                    if not t:
                        continue
                    t = _CODEX_ENVELOPE.sub("", t).strip()
                    t = re.sub(r"^\[Image #\d+\]\s*", "", t).strip()
                    if not t or is_injected(t) or is_pasted_log(t):
                        continue
                    out.append((ts, t))
    except (OSError, PermissionError):
        pass
    return out

# ============================================================
# 聚合：从原话里数出画像
# ============================================================

# 纠正开头的语气词（中英）：以这些开头，多半是在纠正上一轮
_CORRECTION_OPENINGS = [
    "no,", "no!", "no —", "nope", "that's wrong", "that is wrong", "wrong —",
    "i said", "as i said", "i already", "again,", "again:", "not that",
    "stop", "don't", "dont", "you keep", "you're", "you are",
    "不对", "不是", "错了", "我说的是", "我说过", "已经说过", "又来了",
    "别", "不要", "停", "重新", "我让你", "跟你说过",
]

# 不耐烦/重复交代标记
_REPEATED_MARKERS = [
    "as i said", "i said", "i told you", "already told", "like i said",
    "once again", "again", "for the last time",
    "我说过", "已经说过", "再次", "又", "再说一遍", "最后一次",
]

# 「完成」的定义类陈述
_DONE_MARKERS = [
    "done means", "definition of done", "it must run", "don't trust",
    "show it working", "verify before", "test first",
    "才算完成", "必须能跑", "先跑起来", "先测试", "验证后再",
]

MIN_MSG_LEN = 4      # 过短的消息（如 "ok"）不进画像凭据
MAX_QUOTE_LEN = 160  # 凭据摘录截断长度

def _truncate(text, limit=MAX_QUOTE_LEN):
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"

def mine_sessions(files, limit_per_session=None):
    """返回 (records, stats)。
    records: [{date, text, source, session}]
    stats:   {sessions, files, messages, chars, dropped}
    """
    records = []
    stats = {"files": 0, "sessions": 0, "messages": 0, "chars": 0, "dropped": 0}
    for source, path in files:
        msgs = user_messages(path)
        if not msgs:
            continue
        stats["files"] += 1
        stats["sessions"] += 1
        sid = stable_session_id(path)
        kept = 0
        for ts, text in msgs:
            stats["messages"] += 1
            if len(text) < MIN_MSG_LEN:
                stats["dropped"] += 1
                continue
            kept += 1
            records.append({
                "date": ts or "unknown",
                "text": redact(text),
                "source": source,
                "session": sid,
            })
            if limit_per_session and kept >= limit_per_session:
                break
        stats["chars"] += sum(len(r["text"]) for r in records[-kept:])
    return records, stats

def _norm_for_dedupe(text):
    return re.sub(r"\s+", " ", text.lower().strip())

def build_profile(records, max_rules=12, max_receipts=3):
    """把消息记录聚合成画像规则列表。

    每条规则：{law, kind, receipts: [(date, session, quote)]}
    只保留有至少一条真实凭据的规则；不发明原话。
    """
    rules = []

    def add_rule(law, kind, matches):
        if not matches:
            return
        # 凭据按日期排序，取最近的若干条，去重同会话
        seen_sessions = set()
        receipts = []
        for date, sid, text in matches:
            if sid in seen_sessions:
                continue
            seen_sessions.add(sid)
            receipts.append((date, sid, _truncate(text)))
            if len(receipts) >= max_receipts:
                break
        if receipts:
            rules.append({
                "law": law, "kind": kind, "receipts": receipts,
                "sessions": len(seen_sessions),
            })

    # 1) 纠正语气：用户经常以纠正开头 → 「先听懂再动手」
    corrections = []
    for r in records:
        low = _norm_for_dedupe(r["text"])
        if any(low.startswith(op) for op in _CORRECTION_OPENINGS):
            corrections.append((r["date"], r["session"], r["text"]))
    if len(corrections) >= 3:
        add_rule(
            "纠正多过吩咐：你常以「不对/我说的是/no」开头纠正上一轮——"
            "动手前先复述你理解的需求，比猜了就写更省你的时间。",
            "correction", corrections)

    # 2) 重复交代：同一句原话出现 ≥3 次 → 「说过的话要记住」
    counter = Counter(_norm_for_dedupe(r["text"]) for r in records
                      if len(r["text"]) >= 12)
    repeats = []
    for r in records:
        key = _norm_for_dedupe(r["text"])
        if len(r["text"]) >= 12 and counter[key] >= 3:
            repeats.append((r["date"], r["session"], r["text"]))
    if repeats:
        top, _count = counter.most_common(1)[0]
        example = next(r for r in records
                       if _norm_for_dedupe(r["text"]) == top)
        add_rule(
            "同一句话你说过多遍（如「%s」）——这类要求应写进常驻规则，"
            "而不是每次重申。" % _truncate(example["text"], 60),
            "repeat", repeats)

    # 3) 不耐烦标记：反复说「我说过/again」→ 遗忘是主要摩擦
    impatience = []
    for r in records:
        low = _norm_for_dedupe(r["text"])
        if any(m in low for m in _REPEATED_MARKERS) and len(r["text"]) >= 12:
            impatience.append((r["date"], r["session"], r["text"]))
    if len(impatience) >= 3:
        add_rule(
            "你不耐烦的是遗忘，不是错误：日志里反复出现「我说过/again」。"
            "开工前先核对历史交代，别等第三次提醒。",
            "impatience", impatience)

    # 4) 完成标准：关于「什么才算做完」的陈述
    done = []
    for r in records:
        low = _norm_for_dedupe(r["text"])
        if any(m in low for m in _DONE_MARKERS):
            done.append((r["date"], r["session"], r["text"]))
    if done:
        add_rule(
            "你对「完成」有明确标准：日志里多处出现「必须能跑/先测试/验证后再」。"
            "交付前先自证，再报完成。",
            "done", done)

    # 5) 高频动词/话题：最常被提到的词
    words = Counter()
    for r in records:
        for w in re.findall(r"[a-zA-Z\u4e00-\u9fff]{2,}", r["text"].lower()):
            if w in {"the", "and", "for", "with", "this", "that", "you", "not",
                     "can", "have", "what", "when", "how", "please", "should",
                     "的", "了", "是", "我", "不", "有", "个", "这", "你", "就",
                     "要", "在", "和", "吧", "吗", "呢"}:
                continue
            words[w] += 1
    if words:
        top_words = [w for w, _c in words.most_common(8)]
        add_rule(
            "你的高频话题：%s。多数任务会落到这些领域，"
            "默认按这个语境理解模糊指令。" % "、".join(top_words[:6]),
            "topics", [])

    # 按凭据量排序，截断
    rules.sort(key=lambda x: -x["sessions"])
    return rules[:max_rules]

# ============================================================
# 渲染 you.md
# ============================================================

def render_you_md(rules, stats, since=None):
    lines = []
    lines.append("# you.md")
    lines.append("")
    lines.append("> 由蓄德 xude 从本地会话日志挖出，每条规则附真实日期凭据。")
    lines.append("> 这是规则聚合结果，不是语义归纳；使用前请自行核对凭据。")
    lines.append("")
    lines.append("- 挖掘时间：%s" % time.strftime("%Y-%m-%d %H:%M"))
    if since:
        lines.append("- 时间范围：自 %s 起" % since)
    lines.append("- 会话：%d 个 | 消息：%d 条 | 采纳凭据消息：%d 条"
                 % (stats["sessions"], stats["messages"], len(stats.get("_records", []))))
    lines.append("")
    if not rules:
        lines.append("（日志太少或全是短消息，没有形成任何规则。"
                     "多聊几轮再来，或者用 --path 指定更多日志目录。）")
        return "\n".join(lines) + "\n"
    lines.append("## 画像规则")
    lines.append("")
    for i, rule in enumerate(rules, 1):
        lines.append("%d. **%s**" % (i, rule["law"]))
        for date, sid, quote in rule["receipts"]:
            lines.append("   - `%s` `%s`「%s」" % (date, sid, quote))
        lines.append("")
    lines.append("## 使用方式")
    lines.append("")
    lines.append("把本文件交给你的智能体，在每次任务开始时先读一遍；")
    lines.append("或在 MCP 客户端里配置 xude 的 `load_profile` 工具按需加载。")
    lines.append("")
    lines.append("## 边界")
    lines.append("")
    lines.append("- 规则聚合只能发现重复、纠正、话题等统计特征，")
    lines.append("  发现不了需要语义归纳的深层偏好。")
    lines.append("- 凭据是原话摘录（已尽力脱敏），分享前请自行检查。")
    return "\n".join(lines) + "\n"

# ============================================================
# MCP stdio 服务
# ============================================================

MCP_TOOLS = [
    {
        "name": "mine_profile",
        "description": "扫描本地 Claude Code / Codex 会话日志，挖出工作画像并写入 you.md。返回规则数与统计。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "output_dir": {"type": "string",
                               "description": "you.md 输出目录，默认当前目录"},
                "roots": {"type": "array", "items": {"type": "string"},
                          "description": "自定义日志根目录，默认 ~/.claude/projects 与 ~/.codex/sessions"},
            },
        },
    },
    {
        "name": "load_profile",
        "description": "读取已生成的 you.md 画像全文，供任务开始时加载。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "you.md 路径，默认 ./you.md"},
            },
        },
    },
    {
        "name": "profile_stats",
        "description": "只读统计：本地会话日志的文件数、会话数、真人消息数，不写任何文件。",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

def _rpc_result(msg_id, result):
    return json.dumps({"jsonrpc": "2.0", "id": msg_id, "result": result},
                      ensure_ascii=False)

def _rpc_error(msg_id, code, message):
    return json.dumps({"jsonrpc": "2.0", "id": msg_id,
                       "error": {"code": code, "message": message}},
                      ensure_ascii=False)

def mcp_handle(line):
    try:
        req = json.loads(line)
    except Exception:
        return _rpc_error(None, -32700, "Parse error")
    msg_id = req.get("id")
    method = req.get("method")
    params = req.get("params") or {}
    if method == "initialize":
        return _rpc_result(msg_id, {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "xude", "version": XUDE_VERSION},
        })
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return _rpc_result(msg_id, {})
    if method == "tools/list":
        return _rpc_result(msg_id, {"tools": MCP_TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "mine_profile":
                roots = default_roots()
                if args.get("roots"):
                    roots = [("custom", p) for p in args["roots"]]
                files = discover_files(roots)
                records, stats = mine_sessions(files)
                rules = build_profile(records)
                out_dir = args.get("output_dir") or "."
                out_path = os.path.join(out_dir, "you.md")
                stats["_records"] = records
                content = render_you_md(rules, stats)
                os.makedirs(out_dir if out_dir != "." else ".", exist_ok=True)
                with open(out_path, "w", encoding="utf-8") as w:
                    w.write(content)
                text = "已写入 %s：%d 条规则（%d 个会话、%d 条消息）。" % (
                    out_path, len(rules), stats["sessions"], stats["messages"])
                return _rpc_result(msg_id, {
                    "content": [{"type": "text", "text": text}]})
            if name == "load_profile":
                path = args.get("path") or "you.md"
                if not os.path.exists(path):
                    return _rpc_result(msg_id, {
                        "content": [{"type": "text", "isError": True, "text":
                                     "未找到 %s。先调用 mine_profile 生成画像。" % path}]})
                with open(path, "r", encoding="utf-8") as fh:
                    body = fh.read()
                return _rpc_result(msg_id, {
                    "content": [{"type": "text", "text": body}]})
            if name == "profile_stats":
                files = discover_files(default_roots())
                records, stats = mine_sessions(files)
                stats.pop("_records", None)
                return _rpc_result(msg_id, {"content": [{
                    "type": "text",
                    "text": json.dumps(stats, ensure_ascii=False)}]})
            return _rpc_error(msg_id, -32602, "unknown tool: %s" % name)
        except Exception as e:
            return _rpc_error(msg_id, -32603, "Internal error: %s" % e)
    return _rpc_error(msg_id, -32601, "Method not found: %s" % method)

def mcp_serve():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            resp = mcp_handle(line)
        except Exception as e:
            resp = _rpc_error(None, -32603, "Internal error: %s" % e)
        if resp:
            sys.stdout.write(resp + "\n")
            sys.stdout.flush()

# ============================================================
# CLI
# ============================================================

def print_plan(files, records, stats):
    print("蓄德 xude v%s — 挖矿计划（只读，未写任何文件）" % XUDE_VERSION)
    print("")
    print("  日志文件：%d" % stats["files"])
    print("  有效会话：%d" % stats["sessions"])
    print("  真人消息：%d 条（丢弃过短 %d 条）" % (stats["messages"], stats["dropped"]))
    print("  凭据语料：约 %d 字符" % stats["chars"])
    print("")
    if not files:
        print("  未发现 Claude Code / Codex 会话日志。")
        print("  可用 --path 指定自定义日志目录重试。")
        return
    print("  确认无误后加 --write 生成 you.md。")

def main():
    ap = argparse.ArgumentParser(
        add_help=False,
        description="蓄德 xude — 从会话日志挖出你的工作画像（you.md）")
    ap.add_argument("--mcp", action="store_true", help="以 MCP stdio 服务运行")
    ap.add_argument("--write", action="store_true", help="挖矿并写 you.md")
    ap.add_argument("-o", "--out", default=".", help="you.md 输出目录")
    ap.add_argument("--path", action="append", default=None,
                    help="自定义日志根目录（可多次）")
    ap.add_argument("--version", action="store_true")
    args = ap.parse_args()

    if args.version:
        print(XUDE_VERSION)
        return 0
    if args.mcp:
        mcp_serve()
        return 0

    if args.path:
        roots = [("custom", p) for p in args.path]
    else:
        roots = default_roots()
    files = discover_files(roots)
    records, stats = mine_sessions(files)

    if not args.write:
        print_plan(files, records, stats)
        return 0

    rules = build_profile(records)
    stats["_records"] = records
    content = render_you_md(rules, stats)
    os.makedirs(args.out, exist_ok=True)
    out_path = os.path.join(args.out, "you.md")
    with open(out_path, "w", encoding="utf-8") as w:
        w.write(content)
    print("已写入 %s" % out_path)
    print("  %d 条规则 | %d 个会话 | %d 条消息"
          % (len(rules), stats["sessions"], stats["messages"]))
    return 0

if __name__ == "__main__":
    sys.exit(main())
