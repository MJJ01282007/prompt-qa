# -*- coding: utf-8 -*-
"""可选 LLM 语义复核（OpenAI 兼容 /chat/completions）。

设计原则：LLM 永远是「叠加」而不是「必需」。任何失败都必须抛出可读原因，
由调用方在报告里写死 "LLM 未启用：<原因>"，不允许静默跳过。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

DEEPSEEK_BASE = "https://api.deepseek.com/v1"
DEEPSEEK_MODEL = "deepseek-chat"
OPENAI_BASE = "https://api.openai.com/v1"
OPENAI_MODEL = "gpt-4o-mini"

SYSTEM_PROMPT = (
    "你是提示词质量审核员。用户给一条图像/视频生成提示词，你判断它能不能照着执行："
    "指令是否自相矛盾、主体/场景/画幅是否缺失、是否混入说明性文字、是否有模板残留。"
    "只输出一个 JSON 对象，不要任何解释、不要 markdown 围栏：\n"
    '{"score":0-100,"issues":[{"type":"...","detail":"...","fix":"..."}]}\n'
    "issues 没有问题时给空数组；score 为 0 表示完全不可执行。"
)


class LLMError(Exception):
    """调用失败 / 返回不可解析。"""


class LLMNotConfigured(LLMError):
    """没有可用的 key 或配置。"""


@dataclass
class LLMConfig:
    base_url: str
    model: str
    api_key: str
    timeout: float = 30.0

    @property
    def endpoint(self) -> str:
        return self.base_url.rstrip("/") + "/chat/completions"


def load_config(path: str = None) -> LLMConfig:
    """配置优先级：--config 文件 > 环境变量。

    环境变量顺序：DEEPSEEK_API_KEY（deepseek-chat），其次 OPENAI_API_KEY（gpt-4o-mini）。
    配置文件字段：base_url / model / api_key / timeout。
    """
    file_cfg = {}
    if path:
        try:
            with open(path, "r", encoding="utf-8") as f:
                file_cfg = json.load(f)
        except FileNotFoundError:
            raise LLMNotConfigured(f"配置文件不存在：{path}")
        except (OSError, json.JSONDecodeError) as e:
            raise LLMNotConfigured(f"配置文件不可读：{path}（{e}）")
        if not isinstance(file_cfg, dict):
            raise LLMNotConfigured(f"配置文件不是 JSON 对象：{path}")

    key = str(file_cfg.get("api_key") or "").strip()
    base = str(file_cfg.get("base_url") or "").strip()
    model = str(file_cfg.get("model") or "").strip()
    timeout = file_cfg.get("timeout", 30)

    if not key:
        env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if env_key:
            key, base, model = env_key, base or DEEPSEEK_BASE, model or DEEPSEEK_MODEL
        else:
            env_key = os.environ.get("OPENAI_API_KEY", "").strip()
            if env_key:
                key, base, model = env_key, base or OPENAI_BASE, model or OPENAI_MODEL

    if not key:
        raise LLMNotConfigured(
            "未找到 API key（DEEPSEEK_API_KEY / OPENAI_API_KEY 均为空，--config 也未提供）"
        )

    if not base:
        raise LLMNotConfigured("缺少 base_url（--config 里未给，且没有从环境变量推断出供应商）")
    if not model:
        raise LLMNotConfigured("缺少 model（--config 里未给，且没有从环境变量推断出供应商）")

    try:
        timeout = float(timeout)
    except (TypeError, ValueError):
        timeout = 30.0

    return LLMConfig(base_url=base, model=model, api_key=key, timeout=timeout)


def _strip_fence(txt: str) -> str:
    t = (txt or "").strip()
    if t.startswith("```"):
        lines = t.split("\n")[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        t = "\n".join(lines).strip()
    return t


def parse_json_loose(txt: str):
    """从模型输出里抠出第一个合法 JSON 对象。"""
    t = _strip_fence(txt)
    try:
        return json.loads(t)
    except (json.JSONDecodeError, TypeError):
        pass
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(t[i : j + 1])
        except json.JSONDecodeError:
            return None
    return None


class LLMClient:
    def __init__(self, cfg: LLMConfig):
        self.cfg = cfg

    def review(self, prompt: str) -> dict:
        """返回 {"score": int, "issues": [{type, detail, fix}]}；失败抛 LLMError。"""
        body = {
            "model": self.cfg.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
            "max_tokens": 800,
            "stream": False,
        }
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.cfg.endpoint,
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.cfg.api_key,
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.timeout) as r:
                raw = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:200]
            raise LLMError(f"HTTP {e.code}：{detail}")
        except urllib.error.URLError as e:
            raise LLMError(f"网络错误：{e.reason}")
        except TimeoutError:
            raise LLMError(f"请求超时（{self.cfg.timeout:g}s）")
        except OSError as e:
            raise LLMError(f"网络错误：{e}")

        try:
            payload = json.loads(raw)
            content = payload["choices"][0]["message"]["content"]
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            raise LLMError("响应结构异常（缺 choices[0].message.content）")

        obj = parse_json_loose(content)
        if not isinstance(obj, dict):
            raise LLMError("模型返回不是合法 JSON")

        try:
            sc = int(round(float(obj.get("score"))))
        except (TypeError, ValueError):
            raise LLMError("模型返回的 score 不是数字")
        sc = max(0, min(100, sc))

        raw_issues = obj.get("issues") or []
        if not isinstance(raw_issues, list):
            raise LLMError("模型返回的 issues 不是数组")

        issues = []
        for it in raw_issues:
            if not isinstance(it, dict):
                continue
            issues.append(
                {
                    "type": str(it.get("type") or "unspecified"),
                    "detail": str(it.get("detail") or ""),
                    "fix": str(it.get("fix") or ""),
                }
            )
        return {"score": sc, "issues": issues}
