# -*- coding: utf-8 -*-
"""规则集：判断一条提示词「能不能照着执行」。

纯规则、纯标准库、无网络。每条规则返回 Issue(code / level / msg / hint / where)。
规则编号规则：

    Q1xx  语义冲突（风格、光线、动静）
    Q2xx  要素缺失（主体、场景、尺寸、时长）
    Q3xx  说明性文字混入正文
    Q4xx  否定式堆叠
    Q5xx  句式问题（超长句）
    Q6xx  重复词
    Q7xx  占位符未替换
    Q8xx  空内容
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, List, Tuple

ERROR = "error"
WARN = "warn"

# 分值权重：一条 error 扣 20，一条 warn 扣 8
PENALTY = {ERROR: 20, WARN: 8}


@dataclass(frozen=True)
class Issue:
    """一条规则命中。"""

    code: str
    level: str
    msg: str
    hint: str
    where: str = ""

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "level": self.level,
            "msg": self.msg,
            "hint": self.hint,
            "where": self.where,
        }


# --------------------------------------------------------------------------
# 词表
# --------------------------------------------------------------------------

# (规则号, 维度, 正向词, 反向词, 说明)
CONTRAST_PAIRS: Tuple[Tuple[str, str, Tuple[str, ...], Tuple[str, ...], str], ...] = (
    (
        "Q101",
        "风格",
        ("写实", "照片级", "真实照片", "实拍", "photoreal", "photorealistic", "hyperreal"),
        ("卡通", "动漫", "二次元", "漫画风", "anime", "cartoon", "赛璐璐"),
        "写实与卡通/动漫风格被同时要求，模型只能二选一",
    ),
    (
        "Q102",
        "光线",
        ("明亮", "光线充足", "阳光充足", "高调", "亮堂堂", "通透明亮", "大面积补光"),
        ("昏暗", "幽暗", "低照度", "漆黑", "暗淡", "阴森", "几乎没有光"),
        "明暗基调冲突，出图会糊成一片或直接被某一侧吃掉",
    ),
    (
        "Q103",
        "动静",
        ("静止", "静帧", "定格", "不动", "凝固", "完全静止"),
        ("奔跑", "飞驰", "动态模糊", "快速移动", "摇镜", "推镜", "跟拍", "高速运动"),
        "静止姿态与强运动描述并存，画面会撕裂或糊",
    ),
)

# 主体（人物 / 动物 / 角色）——「没人」判定
SUBJECT_WORDS = (
    "男", "女", "人物", "人像", "主角", "主体", "孩子", "孩", "少年", "少女",
    "老人", "青年", "骑士", "战士", "模特", "角色", "机器人", "猫", "狗",
    "动物", "鸟", "马", "她", "他", "人们", "人群", "人群",
)

# 场景——「没场景」判定
SCENE_WORDS = (
    "室", "房", "厅", "店", "街", "巷", "路", "门口", "窗边", "桥", "码头",
    "森林", "树林", "山", "海", "河", "湖", "沙滩", "雪地", "沙漠", "田野",
    "庭院", "天台", "屋顶", "走廊", "教室", "工厂", "废墟", "车站", "地铁",
    "车站", "机场", "医院", "学校", "公园", "车内", "咖啡馆", "酒吧", "舞台",
    "城市", "广场", "室内", "户外", "场景", "背景", "空间", "环境", "棚拍", "布景",
)

# 尺寸 / 画幅
SIZE_PATTERN = re.compile(
    r"(\d{2,5}\s*[x×*]\s*\d{2,5})|(\d{1,2}\s*[:：]\s*\d{1,2})"
    r"|竖构图|横构图|方构图|竖幅|横幅|分辨率|像素|尺寸|画幅|aspect[_ ]?ratio",
    re.I,
)

# 时长 / 视频属性
DURATION_PATTERN = re.compile(
    r"(\d+(\.\d+)?\s*(秒|s\b|sec))|时长|duration|帧率|\bfps\b", re.I
)
VIDEO_HINT = re.compile(r"镜头|运镜|视频|分镜|动画|逐帧|帧|秒|延时|慢动作|转场")

# 说明性文字（不该出现在正文里的元话语）
META_PATTERNS = (
    "注意：", "注意:", "备注：", "备注:", "注：", "注:",
    "请输出", "请生成", "请按", "以下是", "说明：", "说明:",
    "提示：", "提示:", "要求：", "要求:", "输出格式", "字数要求",
    "上述", "如下所示",
)

# 否定词（用于否定式堆叠）
NEG_WORDS = ("不要", "禁止", "避免", "切勿", "严禁", "勿", "别出现", "别加", "别画")

# 中文重复词追踪表（无分词器的取舍，见 README「局限」）
CJK_TRACK_WORDS = (
    "镜头", "光线", "人物", "画面", "背景", "风格", "质感", "细节", "氛围",
    "摄影", "电影感", "柔和", "构图", "色彩", "景深", "雨", "雾",
)

PLACEHOLDER_PATTERNS = (
    (re.compile(r"\{[^{}\n]{1,40}\}"), "{xxx} 花括号占位符"),
    (re.compile(r"\[[^\[\]\n]{1,40}\](?!\()"), "[xxx] 方括号占位符"),
    (re.compile(r"\bTODO\b|\bFIXME\b|\bXXX\b|\bTBD\b"), "TODO/FIXME/XXX 待办标记"),
)

LONG_SENTENCE_LIMIT = 120
NEG_STACK_LIMIT = 3
REPEAT_LIMIT = 5

# 供 README / --list-rules 使用
RULE_TABLE = (
    ("Q101", "风格矛盾", ERROR, "写实 ↔ 卡通/动漫同现"),
    ("Q102", "光线矛盾", ERROR, "明亮 ↔ 昏暗同现"),
    ("Q103", "动静矛盾", ERROR, "静止 ↔ 强运动同现"),
    ("Q201", "缺主体", ERROR, "没有人物/动物/角色"),
    ("Q202", "缺场景", ERROR, "没有环境或背景"),
    ("Q203", "缺尺寸", WARN, "没有画幅/分辨率"),
    ("Q204", "缺时长", WARN, "看起来是视频但没写时长"),
    ("Q301", "说明性文字", ERROR, "正文混入「注意：/请输出/备注」"),
    ("Q401", "否定堆叠", WARN, "同一句出现 3 个以上否定词"),
    ("Q501", "超长句", WARN, "单句超过 120 字"),
    ("Q601", "重复词", WARN, "同一词出现 5 次以上"),
    ("Q701", "占位符未替换", ERROR, "{xxx} / [xxx] / TODO"),
    ("Q801", "空内容", ERROR, "提示词为空"),
)


# --------------------------------------------------------------------------
# 工具函数
# --------------------------------------------------------------------------

def split_sentences(text: str) -> List[str]:
    """按中英文句末标点与换行切句，保留标点。"""
    parts = re.split(r"(?<=[。！？!?；;\n])", text or "")
    return [p for p in (s.strip() for s in parts) if p]


def _hits(text: str, words: Iterable[str]) -> List[str]:
    low = (text or "").lower()
    return [w for w in words if w.lower() in low]


def _sentence_of(text: str, needle: str) -> str:
    """返回 needle 所在句的定位串（用于 where）。"""
    for i, s in enumerate(split_sentences(text), 1):
        if needle in s:
            return f"第{i}句"
    return ""


def _loc(where: str, sent: str) -> str:
    """把「文件#序号」和「第N句」拼成定位串。"""
    where = where or "全文"
    if not sent:
        return where
    return f"{where} {sent}" if where != "全文" else sent


def _check_contrast(text: str, where: str) -> List[Issue]:
    out = []
    for code, dim, a_words, b_words, msg in CONTRAST_PAIRS:
        a = _hits(text, a_words)
        b = _hits(text, b_words)
        if a and b:
            out.append(
                Issue(
                    code=code,
                    level=ERROR,
                    msg=f"{dim}冲突：{'/'.join(a)} 与 {'/'.join(b)} 同时出现",
                    hint=f"删掉一侧，只保留一个{dim}基准；{msg}",
                    where=where,
                )
            )
    return out


def _check_required(text: str, where: str) -> List[Issue]:
    out = []
    if not _hits(text, SUBJECT_WORDS):
        out.append(
            Issue(
                code="Q201",
                level=ERROR,
                msg="缺主体：无法判断画面里是谁/是什么",
                hint="补一句可指名的主体，如「一位穿灰色风衣的女性」或「一只湿透的橘猫」",
                where=where,
            )
        )
    if not _hits(text, SCENE_WORDS):
        out.append(
            Issue(
                code="Q202",
                level=ERROR,
                msg="缺场景：没有环境、背景或空间描述",
                hint="补地点与空间关系，如「便利店门口，雨水积在台阶上」",
                where=where,
            )
        )
    if not SIZE_PATTERN.search(text):
        out.append(
            Issue(
                code="Q203",
                level=WARN,
                msg="缺尺寸：未写画幅或分辨率",
                hint="加「9:16 竖构图」或「1920x1080」，避免出图比例随机",
                where=where,
            )
        )
    if VIDEO_HINT.search(text) and not DURATION_PATTERN.search(text):
        out.append(
            Issue(
                code="Q204",
                level=WARN,
                msg="缺时长：出现镜头/视频类描述但没有时长",
                hint="加「时长 5 秒」或「10s 单镜头」，视频模型按时长切分动作",
                where=where,
            )
        )
    return out


def _check_meta(text: str, where: str) -> List[Issue]:
    hits = [w for w in META_PATTERNS if w in text]
    if not hits:
        return []
    return [
        Issue(
            code="Q301",
            level=ERROR,
            msg=f"正文混入说明性文字：{', '.join(hits[:4])}",
            hint="把指令性/备注性文字移到提示词外；正文只保留画面本身能看见的东西",
            where=_loc(where, _sentence_of(text, hits[0])),
        )
    ]


def _check_negation(text: str, where: str) -> List[Issue]:
    out = []
    for i, s in enumerate(split_sentences(text), 1):
        n = sum(s.count(w) for w in NEG_WORDS)
        if n >= NEG_STACK_LIMIT:
            out.append(
                Issue(
                    code="Q401",
                    level=WARN,
                    msg=f"否定堆叠：第{i}句出现 {n} 个否定词",
                    hint="改成正向描述（「保持背景干净」胜过「不要背景杂乱、不要有人、不要文字」）",
                    where=_loc(where, f"第{i}句"),
                )
            )
    return out


def _check_long_sentence(text: str, where: str) -> List[Issue]:
    out = []
    for i, s in enumerate(split_sentences(text), 1):
        n = len(s.strip())
        if n > LONG_SENTENCE_LIMIT:
            out.append(
                Issue(
                    code="Q501",
                    level=WARN,
                    msg=f"超长单句：第{i}句 {n} 字（上限 {LONG_SENTENCE_LIMIT}）",
                    hint="拆成 3~4 个短句，按「主体 / 动作 / 环境 / 光线」分句",
                    where=_loc(where, f"第{i}句"),
                )
            )
    return out


def _check_repeat(text: str, where: str) -> List[Issue]:
    out = []
    for w in CJK_TRACK_WORDS:
        c = text.count(w)
        if c >= REPEAT_LIMIT:
            out.append(
                Issue(
                    code="Q601",
                    level=WARN,
                    msg=f"重复词：「{w}」出现 {c} 次",
                    hint="合并同类描述，或换成同义表达；重复词会放大该属性的权重",
                    where=where,
                )
            )
    latin = Counter(re.findall(r"[A-Za-z][A-Za-z\-]{3,}", text.lower()))
    for w, c in latin.most_common(3):
        if c >= REPEAT_LIMIT:
            out.append(
                Issue(
                    code="Q601",
                    level=WARN,
                    msg=f"重复词：「{w}」出现 {c} 次",
                    hint="删掉多余重复，或改写为不同表达",
                    where=where,
                )
            )
    return out


def _check_placeholder(text: str, where: str) -> List[Issue]:
    out = []
    for pat, label in PLACEHOLDER_PATTERNS:
        found = pat.findall(text)
        if found:
            sample = ", ".join(str(x) for x in found[:3])
            out.append(
                Issue(
                    code="Q701",
                    level=ERROR,
                    msg=f"占位符未替换：{sample}",
                    hint="把占位符填成真实值；模板残留会让模型直接照抄大括号内容",
                    where=where,
                )
            )
    return out


# --------------------------------------------------------------------------
# 对外接口
# --------------------------------------------------------------------------

def check_prompt(text: str, where: str = "") -> List[Issue]:
    """对一条提示词跑全部规则，返回 Issue 列表（保序）。"""
    text = text or ""
    if not text.strip():
        return [
            Issue(
                code="Q801",
                level=ERROR,
                msg="空内容：提示词为空或只有空白",
                hint="至少写清主体 + 场景 + 画幅",
                where=where or "全文",
            )
        ]

    issues: List[Issue] = []
    issues += _check_contrast(text, where or "全文")
    issues += _check_required(text, where or "全文")
    issues += _check_meta(text, where or "全文")
    issues += _check_negation(text, where or "全文")
    issues += _check_long_sentence(text, where or "全文")
    issues += _check_repeat(text, where or "全文")
    issues += _check_placeholder(text, where or "全文")
    return issues


def score(issues: Iterable[Issue]) -> int:
    """0-100 分：error 扣 20，warn 扣 8，最低 0。"""
    total = 100
    for it in issues:
        total -= PENALTY.get(it.level, 0)
    return max(0, min(100, total))


def grade(issues: Iterable[Issue]) -> str:
    """ok / warn / bad 三档。"""
    levels = {it.level for it in issues}
    if ERROR in levels:
        return "bad"
    if WARN in levels:
        return "warn"
    return "ok"
