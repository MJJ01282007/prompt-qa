# promptqa

**提示词质检器**：检查一批用于图像 / 视频生成的提示词「能不能照着执行」。

不是文采判断，是**可执行性**判断：

- 指令是否**自相矛盾**（写实又要卡通、要明亮又要昏暗、静止又要高速运动）
- 要素是否**缺失**（没有主体、没有场景、没有画幅、视频没有时长）
- 是否混入了**不该出现在正文里的说明性文字**（"注意："、"备注"、"请输出"）
- 是否**否定式堆叠**（连着三个以上"不要"）
- 是否有**超长单句**、**同一词反复出现**、**没替换的占位符**（`{xxx}` / `[xxx]` / `TODO`）

有 API key 时再叠一层 LLM 语义复核，没 key 就纯规则跑——**降级一定写在报告里**，不静默。

纯标准库，零依赖，单个函数即可调用。

---

## 1. 与 prompt-lint 的分工

| | prompt-lint | promptqa（本仓库） |
|---|---|---|
| 性质 | 静态**词表规则**检查器 | **可执行性 / 语义一致性**检查器 |
| 关注 | 禁用词、敏感词、格式硬性约定 | 矛盾、缺要素、说明性文字、占位符残留 |
| 判定方式 | 命中词表即报 | 词对组合 + 结构/句式判定 + 可选 LLM 复核 |
| 输出 | 违规行列表 | 分数（0-100）+ 规则编号 + 修复建议 |

两者不重叠，**可以串联**：先过 lint 的词表闸门，再过 qa 的执行性闸门。

```bash
prompt-lint check x.json && promptqa check x.json
```

`&&` 的意思很直接：lint 有硬伤就不必再跑 qa；lint 过了才进语义层。

---

## 2. 安装

需要 Python 3.8+，无第三方依赖。

```bash
git clone <本仓库地址> prompt-qa
cd prompt-qa

# 方式 A：直接跑，不装
python -m promptqa check examples/bad.txt
python prompt_qa.py check examples/bad.txt

# 方式 B：装成命令
pip install -e .
promptqa check examples/bad.txt
```

> 不装也能用：`promptqa/` 就是一个普通包目录，`python -m promptqa` 直接跑，拷走即可。

---

## 3. 用法

### 3.1 `check`：完整报告

```bash
python -m promptqa check examples/bad.txt
```

真实输出（节选第一条）：

```
promptqa 0.1.0  |  3 条提示词
LLM 复核：未启用（未加 --llm，本次只跑规则）

[examples\bad.txt#1]  score   4  bad
+-------+------+--------------------------+---------------------------------------------------+
| level | code | where                    | msg                                               |
+=======+======+==========================+===================================================+
| ERROR | Q101 | examples\bad.txt#1       | 风格冲突：写实/照片级 与 卡通/二次元 同时出现     |
| ERROR | Q102 | examples\bad.txt#1       | 光线冲突：明亮 与 昏暗/幽暗/几乎没有光 同时出现   |
| ERROR | Q103 | examples\bad.txt#1       | 动静冲突：静止/定格 与 动态模糊/高速运动 同时出现 |
| warn  | Q203 | examples\bad.txt#1       | 缺尺寸：未写画幅或分辨率                          |
| ERROR | Q301 | examples\bad.txt#1 第2句 | 正文混入说明性文字：注意：, 请输出                |
| warn  | Q401 | examples\bad.txt#1 第4句 | 否定堆叠：第4句出现 3 个否定词                    |
+-------+------+--------------------------+---------------------------------------------------+
  Q101 修复：删掉一侧，只保留一个风格基准；写实与卡通/动漫风格被同时要求，模型只能二选一
  Q102 修复：删掉一侧，只保留一个光线基准；明暗基调冲突，出图会糊成一片或直接被某一侧吃掉
  Q103 修复：删掉一侧，只保留一个动静基准；静止姿态与强运动描述并存，画面会撕裂或糊
  Q203 修复：加「9:16 竖构图」或「1920x1080」，避免出图比例随机
  Q301 修复：把指令性/备注性文字移到提示词外；正文只保留画面本身能看见的东西
  Q401 修复：改成正向描述（「保持背景干净」胜过「不要背景杂乱、不要有人、不要文字」）

[examples\bad.txt#2]  score   0  bad
...
合计：3 条 / 9 error / 7 warn / 平均分 24
```

干净文件：

```
$ python -m promptqa check examples/good.txt
promptqa 0.1.0  |  2 条提示词
LLM 复核：未启用（未加 --llm，本次只跑规则）

[examples\good.txt#1]  score 100  ok
  无问题

[examples\good.txt#2]  score 100  ok
  无问题

合计：2 条 / 0 error / 0 warn / 平均分 100
```

### 3.2 `score`：只吐一个数

```bash
$ python -m promptqa score examples/good.txt
100
$ python -m promptqa score examples/bad.txt
24
```

放进 CI：

```bash
test "$(python -m promptqa score prompts/)" -ge 80
```

### 3.3 `--json`：喂给别的程序

```bash
python -m promptqa check examples/bad.txt --json | python -c "import json,sys; print(json.load(sys.stdin)['summary'])"
```

结构：

```json
{
  "tool": "promptqa",
  "version": "0.1.0",
  "llm": {"enabled": false, "reason": null, "model": null},
  "summary": {"prompts": 3, "errors": 9, "warnings": 7, "score": 24},
  "items": [
    {
      "source": "examples/bad.txt",
      "index": 1,
      "text": "...",
      "score": 4,
      "rule_score": 4,
      "grade": "bad",
      "issues": [
        {"code": "Q101", "level": "error", "msg": "...", "hint": "...", "where": "examples/bad.txt#1"}
      ],
      "llm": null
    }
  ]
}
```

### 3.4 `--strict`：warn 也算失败

默认退出码只看 `error`。CI 里想更狠：

```bash
python -m promptqa check prompts/ --strict   # 有 warn 就退出 1
```

退出码约定：`0` 通过 / `1` 有问题 / `2` 输入错误（路径不存在、JSON 坏了）。

### 3.5 `--llm`：叠加语义复核

```bash
export DEEPSEEK_API_KEY=sk-xxx
python -m promptqa check prompts/ --llm
```

或用配置文件指定任意 OpenAI 兼容端点：

```bash
python -m promptqa check prompts/ --llm --config cfg.json
# cfg.json: {"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat", "api_key": "sk-xxx", "timeout": 30}
```

没 key 时的真实行为（**不会静默跳过**）：

```
$ python -m promptqa check examples/prompts.json --llm
promptqa 0.1.0  |  2 条提示词
LLM 未启用：未找到 API key（DEEPSEEK_API_KEY / OPENAI_API_KEY 均为空，--config 也未提供）

[examples\prompts.json#1]  score 100  ok
  无问题
...
```

`--json` 时这条也会写进 `report["llm"] = {"enabled": false, "reason": "..."}`，同时打到 stderr。

启用后：每条提示词单独发一次请求，模型只允许输出

```json
{"score": 0, "issues": [{"type": "...", "detail": "...", "fix": "..."}]}
```

LLM 的 issues 以 `L01`、`L02`… 编号并入报告，最终分 = `规则分 × 0.5 + LLM 分 × 0.5`。
第一条请求失败（超时 / 4xx / 返回不是 JSON）就整体降级为纯规则，原因写进报告，后续条目不再重试。

### 3.6 输入格式

| 类型 | 规则 |
|---|---|
| `.txt` / `.md` | 按**空行**分块，每块一条提示词；单块文件即单条 |
| `.json` | `{"prompts": [...]}` 或顶层字符串数组；数组元素可以是字符串，或带 `text`/`prompt`/`content` 字段的对象 |
| 目录 | 递归收集 `.txt` / `.md` / `.json`，其它后缀忽略 |

### 3.7 在代码里用

```python
from promptqa import check_prompt, score, grade

issues = check_prompt("一位穿米色风衣的女性站在旧书店门口，9:16 竖构图")
print(score(issues), grade(issues))       # 100 ok
for i in issues:
    print(i.code, i.level, i.msg, i.hint, i.where)
```

---

## 4. 规则编号表

| code | 名称 | 级别 | 判定 | 扣分 |
|---|---|---|---|---|
| Q101 | 风格矛盾 | error | 写实/照片级 ↔ 卡通/动漫/二次元同现 | -20 |
| Q102 | 光线矛盾 | error | 明亮/光线充足 ↔ 昏暗/幽暗/漆黑同现 | -20 |
| Q103 | 动静矛盾 | error | 静止/定格 ↔ 奔跑/动态模糊/高速运动同现 | -20 |
| Q201 | 缺主体 | error | 词表里没有任何人物/动物/角色指代 | -20 |
| Q202 | 缺场景 | error | 没有环境、背景、空间词 | -20 |
| Q203 | 缺尺寸 | warn | 没有画幅（9:16）、分辨率（1920x1080）、`竖构图` 等 | -8 |
| Q204 | 缺时长 | warn | 出现镜头/视频/秒/帧类描述但没写时长 | -8 |
| Q301 | 说明性文字 | error | 正文含「注意：/备注：/请输出/以下是/输出格式」等 | -20 |
| Q401 | 否定堆叠 | warn | 同一句出现 ≥3 个否定词（不要/禁止/避免/切勿/严禁/勿） | -8 |
| Q501 | 超长句 | warn | 单句 > 120 字（按 。！？；换行 切句） | -8 |
| Q601 | 重复词 | warn | 追踪词或英文词出现 ≥5 次 | -8 |
| Q701 | 占位符未替换 | error | `{xxx}`、`[xxx]`（后面不跟 `(`）、`TODO/FIXME/XXX/TBD` | -20 |
| Q801 | 空内容 | error | 空串或纯空白 | -20 |

分数：`100 - 20×error - 8×warn`，夹在 `[0, 100]`。

`python -m promptqa rules` 可打印同表（`--json` 给机器读）。

---

## 5. 怎么加规则

规则是「函数 + 一句注册」。以「禁止出现真实品牌名」为例：

1. 在 `promptqa/rules.py` 顶部加词表：

```python
BRAND_WORDS = ("nike", "adidas", "apple", "iphone", "gucci")
```

2. 写检查函数，返回 `Issue`：

```python
def _check_brand(text: str, where: str) -> List[Issue]:
    hits = _hits(text, BRAND_WORDS)
    if not hits:
        return []
    return [Issue(
        code="Q901",
        level=ERROR,
        msg=f"出现真实品牌：{', '.join(hits)}",
        hint="换成通用描述，品牌名会触发模型的安全过滤或生成变形 logo",
        where=where,
    )]
```

3. 在 `check_prompt()` 里挂上：

```python
issues += _check_brand(text, where or "全文")
```

4. 在 `RULE_TABLE` 里登记一行（README 表 + `rules` 子命令会跟着变）：

```python
("Q901", "真实品牌", ERROR, "出现商标/品牌名"),
```

5. 去 `tests/test_rules.py` 补一个正例 + 一个反例。**没测试的规则不要合。**

编号段位：`Q1xx` 语义冲突、`Q2xx` 要素缺失、`Q3xx` 说明性文字、`Q4xx` 否定堆叠、`Q5xx` 句式、`Q6xx` 重复、`Q7xx` 占位符、`Q8xx` 空内容、`Q9xx` 留给扩展。

---

## 6. 测试

```bash
python -m unittest discover -s tests -v
```

```
Ran 33 tests in 0.051s

OK
```

覆盖：矛盾词对三类命中、反例不误报、缺要素、视频才要时长、占位符三种形态、markdown 链接不误判、说明性文字、否定堆叠阈值、超长句、重复词阈值、分数下限、Issue 字段形状、JSON 两种输入形态、非法 JSON、目录批量、txt 空行分块、`--json` 可 `json.loads`、`score` 只输出数字、`--strict` 退出码、无 key 降级、配置文件缺失降级。

---

## 7. 局限（先看清，再决定用不用）

1. **词表法必然漏**。「亮得像正午」不会命中 Q102，「别用塑料感」会被当成否定词——没有语义理解，只有字面匹配。
2. **`[xxx]` 可能误伤**。正文里的方括号注释会被当占位符；已排除 `[文本](链接)` 的 markdown 写法，其余不排除。
3. **中文没有分词**。Q601 只追踪一张固定词表（镜头/光线/画面/氛围…）+ 英文词，抓不到「她的头发很黑很黑很黑」这种。要更强就换成 n-gram 或接分词器，代价是依赖和误报。
4. **Q201/Q202 是启发式**。「一辆车停在路口」没有人物词，会被判缺主体——对纯静物/风光类提示词偏严，这类场景建议把 Q201 当提示看，别当门禁。
5. **Q204 只在出现镜头/视频词时才要时长**。纯图片提示词不要求时长，否则人人误报。
6. **LLM 复核不是裁判**。它自己也会跑偏、会给 100 分给一段自相矛盾的词；它只值 50% 权重，且必须能降级。不要拿它当唯一闸门。
7. **不管安全合规**。本工具只判「能不能照着执行」，不判「该不该生成」。

---

## 8. 许可

MIT，见 [LICENSE](LICENSE)。

## 相关项目

同系列的独立小工具，每个都能单独用：

| 项目 | 干什么 |
| --- | --- |
| [prompt-lint](https://github.com/MJJ01282007/prompt-lint) | 提示词规则体检：风格冲突、要素缺失、否定堆叠、占位符 |
| [prompt-studio](https://github.com/MJJ01282007/prompt-studio) | 把长文本拆成结构化提示词（Flask + PWA + 安卓壳） |

本项目的定位：提示词可执行性检查：矛盾、说明性文字、重复词、超长句。
