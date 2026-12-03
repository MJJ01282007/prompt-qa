# -*- coding: utf-8 -*-
"""promptqa —— 提示词可执行性质检器（纯标准库，可选 LLM 复核）。

用法::

    from promptqa import check_prompt, score, grade

    issues = check_prompt("一位穿风衣的女性站在雨夜街头，9:16 竖构图")
    print(score(issues), grade(issues))
"""

from .rules import (  # noqa: F401
    ERROR,
    WARN,
    Issue,
    RULE_TABLE,
    check_prompt,
    grade,
    score,
    split_sentences,
)

__version__ = "0.1.0"
__all__ = [
    "ERROR",
    "WARN",
    "Issue",
    "RULE_TABLE",
    "check_prompt",
    "grade",
    "score",
    "split_sentences",
    "__version__",
]
