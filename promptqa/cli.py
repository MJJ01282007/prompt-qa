# -*- coding: utf-8 -*-
"""命令行：check / score / rules。"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from pathlib import Path

from . import __version__
from .llm import LLMClient, LLMError, LLMNotConfigured, load_config
from .rules import (
    ERROR,
    RULE_TABLE,
    WARN,
    Issue,
    check_prompt,
    grade,
    score,
)

TEXT_EXT = {".txt", ".md"}
JSON_EXT = {".json"}
SUPPORTED_EXT = TEXT_EXT | JSON_EXT


class InputError(Exception):
    pass


# --------------------------------------------------------------------------
# 输入装载
# --------------------------------------------------------------------------

def _parse_text_file(path: Path):
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise InputError(f"{path} 不是 UTF-8 文本")
    except OSError as e:
        raise InputError(f"{path} 读取失败：{e}")
    blocks = [b.strip() for b in raw.replace("\r\n", "\n").split("\n\n")]
    blocks = [b for b in blocks if b]
    if not blocks:
        raise InputError(f"{path} 里没有非空内容")
    return blocks


def _parse_json_file(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise InputError(f"{path} 不是合法 JSON：{e.msg} (行 {e.lineno})")
    except OSError as e:
        raise InputError(f"{path} 读取失败：{e}")
    except UnicodeDecodeError:
        raise InputError(f"{path} 不是 UTF-8 文本")

    if isinstance(data, dict):
        items = data.get("prompts")
        if items is None:
            raise InputError(f'{path} 缺 "prompts" 字段（支持 {{"prompts":[...]}} 或字符串数组）')
    elif isinstance(data, list):
        items = data
    else:
        raise InputError(f"{path} 顶层必须是对象或数组")

    if not isinstance(items, list):
        raise InputError(f'{path} 的 "prompts" 必须是数组')

    out = []
    for i, it in enumerate(items, 1):
        if isinstance(it, str):
            out.append(it)
        elif isinstance(it, dict):
            text = it.get("text") or it.get("prompt") or it.get("content")
            if not isinstance(text, str):
                raise InputError(f"{path} 第 {i} 项是对象但没有 text/prompt 字段")
            out.append(text)
        else:
            raise InputError(f"{path} 第 {i} 项类型不支持：{type(it).__name__}")
    if not out:
        raise InputError(f"{path} 里没有提示词")
    return out


def collect_prompts(source: str):
    """返回 [{"source": 标签, "index": i, "text": str}]。"""
    p = Path(source)
    if not p.exists():
        raise InputError(f"路径不存在：{source}")

    files = []
    if p.is_dir():
        for f in sorted(p.rglob("*")):
            if f.is_file() and f.suffix.lower() in SUPPORTED_EXT:
                files.append(f)
        if not files:
            raise InputError(f"目录里没有可识别的文件（{'/'.join(sorted(SUPPORTED_EXT))}）：{source}")
    else:
        if p.suffix.lower() not in SUPPORTED_EXT:
            raise InputError(f"不支持的文件类型：{p.suffix or '(无后缀)'}，只吃 .txt/.md/.json")
        files = [p]

    out = []
    for f in files:
        if f.suffix.lower() in JSON_EXT:
            texts = _parse_json_file(f)
        else:
            texts = _parse_text_file(f)
        for i, t in enumerate(texts, 1):
            out.append({"source": str(f), "index": i, "text": t})
    return out


# --------------------------------------------------------------------------
# 渲染
# --------------------------------------------------------------------------

def _w(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _pad(s: str, width: int) -> str:
    return s + " " * max(0, width - _w(s))


def render_table(headers, rows) -> str:
    widths = [_w(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], _w(str(cell)))
    line = lambda ch="-" : "+" + "+".join(ch * (w + 2) for w in widths) + "+"
    out = [line(), "| " + " | ".join(_pad(str(h), widths[i]) for i, h in enumerate(headers)) + " |", line("=")]
    for row in rows:
        out.append("| " + " | ".join(_pad(str(c), widths[i]) for i, c in enumerate(row)) + " |")
    out.append(line())
    return "\n".join(out)


def cmd_check(args) -> int:
    prompts = collect_prompts(args.path)

    llm_status = {"enabled": False, "reason": None, "model": None}
    client = None
    if args.llm:
        try:
            cfg = load_config(args.config)
            client = LLMClient(cfg)
            llm_status["model"] = cfg.model
            llm_status["enabled"] = True
        except LLMNotConfigured as e:
            llm_status["reason"] = str(e)

    items = []
    n_err = n_warn = 0
    for p in prompts:
        issues = check_prompt(p["text"], where=f"{p['source']}#{p['index']}")
        rule_score = score(issues)
        final_score = rule_score
        llm_result = None
        llm_reason = None

        if client is not None:
            try:
                llm_result = client.review(p["text"])
                level = ERROR if llm_result["score"] < 60 else WARN
                for i, li in enumerate(llm_result["issues"], 1):
                    issues.append(
                        Issue(
                            code=f"L{i:02d}",
                            level=level,
                            msg=f"[LLM] {li['type']}：{li['detail']}",
                            hint=li["fix"] or "见 LLM 语义复核",
                            where=f"{p['source']}#{p['index']}",
                        )
                    )
                final_score = int(round(rule_score * 0.5 + llm_result["score"] * 0.5))
            except LLMError as e:
                llm_reason = str(e)
                llm_status["enabled"] = False
                llm_status["reason"] = str(e)
                client = None  # 后续条目直接降级为纯规则，不再逐条重试

        n_err += sum(1 for it in issues if it.level == ERROR)
        n_warn += sum(1 for it in issues if it.level == WARN)
        items.append(
            {
                "source": p["source"],
                "index": p["index"],
                "text": p["text"],
                "score": final_score,
                "rule_score": rule_score,
                "grade": grade(issues),
                "issues": [it.to_dict() for it in issues],
                "llm": (
                    {"score": llm_result["score"], "issues": llm_result["issues"]}
                    if llm_result
                    else ({"error": llm_reason} if llm_reason else None)
                ),
            }
        )

    avg = int(round(sum(i["score"] for i in items) / len(items))) if items else 0
    report = {
        "tool": "promptqa",
        "version": __version__,
        "llm": llm_status,
        "summary": {
            "prompts": len(items),
            "errors": n_err,
            "warnings": n_warn,
            "score": avg,
        },
        "items": items,
    }

    if llm_status["reason"] and args.json:
        # JSON 输出走 stdout，降级原因额外打到 stderr，方便脚本感知
        print(f"LLM 未启用：{llm_status['reason']}", file=sys.stderr)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(_render_human(report, llm_status))

    failed = n_err > 0 or (args.strict and n_warn > 0)
    return 1 if failed else 0


def _render_human(report, llm_status) -> str:
    out = [f"promptqa {report['version']}  |  {report['summary']['prompts']} 条提示词"]
    if llm_status["enabled"]:
        out.append(f"LLM 复核：已启用（{llm_status['model']}）")
    elif llm_status["reason"]:
        out.append(f"LLM 未启用：{llm_status['reason']}")
    else:
        out.append("LLM 复核：未启用（未加 --llm，本次只跑规则）")
    out.append("")

    for it in report["items"]:
        head = f"[{it['source']}#{it['index']}]  score {it['score']:>3}  {it['grade']}"
        if it["llm"] and "score" in it["llm"]:
            head += f"  (规则 {it['rule_score']} / LLM {it['llm']['score']})"
        out.append(head)
        if not it["issues"]:
            out.append("  无问题")
        else:
            rows = []
            for i in it["issues"]:
                level = "ERROR" if i["level"] == ERROR else "warn"
                rows.append((level, i["code"], i["where"], i["msg"]))
            out.append(render_table(("level", "code", "where", "msg"), rows))
            seen = set()
            for i in it["issues"]:
                if i["code"] in seen:
                    continue
                seen.add(i["code"])
                out.append(f"  {i['code']} 修复：{i['hint']}")
        out.append("")

    s = report["summary"]
    out.append(
        f"合计：{s['prompts']} 条 / {s['errors']} error / {s['warnings']} warn / 平均分 {s['score']}"
    )
    return "\n".join(out)


def cmd_score(args) -> int:
    prompts = collect_prompts(args.path)
    scores = [score(check_prompt(p["text"])) for p in prompts]
    value = int(round(sum(scores) / len(scores))) if scores else 0
    if args.json:
        print(json.dumps({"score": value, "prompts": len(scores)}, ensure_ascii=False))
    else:
        print(value)
    return 0


def cmd_rules(args) -> int:
    rows = [(c, n, lvl, d) for c, n, lvl, d in RULE_TABLE]
    if args.json:
        print(
            json.dumps(
                [{"code": c, "name": n, "level": l, "desc": d} for c, n, l, d in RULE_TABLE],
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(render_table(("code", "name", "level", "desc"), rows))
    return 0


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="promptqa",
        description="提示词可执行性质检器：矛盾、缺要素、说明性文字、占位符残留（可选 LLM 复核）",
    )
    p.add_argument("--version", action="version", version=f"promptqa {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp):
        sp.add_argument("path", help="提示词文件或目录（.txt / .md / .json）")
        sp.add_argument("--json", action="store_true", help="输出 JSON（可被 json.loads 解析）")
        sp.add_argument("--strict", action="store_true", help="warn 也算失败（退出码 1）")
        sp.add_argument("--llm", action="store_true", help="叠加 LLM 语义复核（失败自动降级）")
        sp.add_argument(
            "--config",
            metavar="cfg.json",
            default=None,
            help='LLM 配置：{"base_url":...,"model":...,"api_key":...}',
        )

    sc = sub.add_parser("check", help="检查提示词，输出问题报告")
    common(sc)
    sc.set_defaults(func=cmd_check)

    ss = sub.add_parser("score", help="只输出 0-100 分")
    common(ss)
    ss.set_defaults(func=cmd_score)

    sr = sub.add_parser("rules", help="列出规则编号表")
    sr.add_argument("--json", action="store_true", help="以 JSON 输出")
    sr.set_defaults(func=cmd_rules)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except InputError as e:
        print(f"promptqa: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("promptqa: 已中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
