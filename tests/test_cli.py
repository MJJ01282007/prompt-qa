# -*- coding: utf-8 -*-
"""cli.py 单元测试：输入装载、JSON 输出、目录批量、无 key 降级。"""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from promptqa import cli

ROOT = Path(__file__).resolve().parents[1]


def run(argv):
    """跑一次 CLI，返回 (退出码, stdout, stderr)。"""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, content):
        p = self.tmp / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return p


class TestJsonInput(TempDirCase):
    def test_prompts_key_object(self):
        p = self.write(
            "a.json",
            json.dumps(
                {"prompts": ["一位女性站在街口，9:16 竖构图", "一张 {style} 的图"]},
                ensure_ascii=False,
            ),
        )
        code, out, _ = run(["check", str(p), "--json"])
        data = json.loads(out)
        self.assertEqual(data["summary"]["prompts"], 2)
        self.assertEqual(code, 1)  # 第二条有 error

    def test_plain_string_array(self):
        p = self.write(
            "b.json", json.dumps(["一位女性站在街口，9:16 竖构图"], ensure_ascii=False)
        )
        code, out, _ = run(["check", str(p), "--json"])
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["items"][0]["score"], 100)

    def test_bad_json_shape_exits_2(self):
        p = self.write("c.json", '{"nope": 1}')
        code, _, err = run(["check", str(p)])
        self.assertEqual(code, 2)
        self.assertIn("prompts", err)


class TestDirectoryBatch(TempDirCase):
    def test_directory_collects_all_files(self):
        self.write("a.txt", "一张 {style} 的图")
        self.write("sub/b.md", "一位女性站在街口，9:16 竖构图")
        self.write("c.json", json.dumps({"prompts": ["一辆车停在街边，16:9"]}, ensure_ascii=False))
        self.write("skip.png", "not text")

        code, out, _ = run(["check", str(self.tmp), "--json"])
        data = json.loads(out)
        self.assertEqual(data["summary"]["prompts"], 3)
        self.assertEqual(len(data["items"]), 3)
        self.assertEqual(code, 1)

    def test_txt_blocks_split_by_blank_line(self):
        p = self.write(
            "multi.txt",
            "一位女性站在街口，9:16 竖构图\n\n一只猫趴在便利店门口的纸箱上，3:4 竖构图\n",
        )
        code, out, _ = run(["check", str(p), "--json"])
        data = json.loads(out)
        self.assertEqual(data["summary"]["prompts"], 2)
        self.assertEqual(code, 0)


class TestOutputs(TempDirCase):
    def test_json_output_parseable(self):
        code, out, _ = run(["check", str(ROOT / "examples" / "bad.txt"), "--json"])
        data = json.loads(out)
        self.assertEqual(data["tool"], "promptqa")
        self.assertIn("llm", data)
        self.assertIn("summary", data)
        self.assertGreater(len(data["items"][0]["issues"]), 0)
        self.assertEqual(code, 1)

    def test_json_issue_fields(self):
        _, out, _ = run(["check", str(ROOT / "examples" / "bad.txt"), "--json"])
        issue = json.loads(out)["items"][0]["issues"][0]
        self.assertEqual(set(issue), {"code", "level", "msg", "hint", "where"})

    def test_score_subcommand_prints_only_number(self):
        code, out, _ = run(["score", str(ROOT / "examples" / "good.txt")])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "100")

    def test_score_subcommand_json(self):
        _, out, _ = run(["score", str(ROOT / "examples" / "bad.txt"), "--json"])
        data = json.loads(out)
        self.assertIn("score", data)
        self.assertTrue(0 <= data["score"] <= 100)

    def test_good_example_has_no_issues(self):
        code, out, _ = run(["check", str(ROOT / "examples" / "good.txt"), "--json"])
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["summary"]["errors"], 0)
        self.assertEqual(data["summary"]["warnings"], 0)
        self.assertEqual(data["summary"]["score"], 100)

    def test_strict_turns_warn_into_failure(self):
        p = self.write("warn.txt", "一位女性站在街口")
        code, out, _ = run(["check", str(p), "--json"])
        self.assertEqual(code, 0)
        self.assertGreater(json.loads(out)["summary"]["warnings"], 0)
        code_strict, _, _ = run(["check", str(p), "--json", "--strict"])
        self.assertEqual(code_strict, 1)

    def test_missing_path_exits_2(self):
        code, _, err = run(["check", str(self.tmp / "nope.txt")])
        self.assertEqual(code, 2)
        self.assertIn("路径不存在", err)

    def test_rules_listing(self):
        code, out, _ = run(["rules"])
        self.assertEqual(code, 0)
        self.assertIn("Q101", out)


class TestLLMFallback(TempDirCase):
    def test_no_key_degrades_and_says_why(self):
        p = self.write("a.txt", "一位女性站在街口，9:16 竖构图")
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("DEEPSEEK_API_KEY", "OPENAI_API_KEY")
        }
        with mock.patch.dict(os.environ, env, clear=True):
            code, out, err = run(["check", str(p), "--llm", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertFalse(data["llm"]["enabled"])
        self.assertTrue(data["llm"]["reason"])
        self.assertIn("LLM 未启用", err)
        # 降级后仍然给出纯规则结论，没有静默跳过
        self.assertEqual(data["items"][0]["score"], 100)

    def test_bad_config_degrades(self):
        p = self.write("a.txt", "一位女性站在街口，9:16 竖构图")
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}, clear=False):
            code, out, err = run(
                ["check", str(p), "--llm", "--json", "--config", str(self.tmp / "missing.json")]
            )
        self.assertEqual(code, 0)
        self.assertIn("LLM 未启用", err)
        self.assertIn("配置文件不存在", json.loads(out)["llm"]["reason"])

    def test_human_report_marks_llm_line(self):
        p = self.write("a.txt", "一位女性站在街口，9:16 竖构图")
        env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
        with mock.patch.dict(os.environ, env, clear=True):
            _, out, _ = run(["check", str(p), "--llm"])
        self.assertIn("LLM 未启用：", out)


if __name__ == "__main__":
    unittest.main()
