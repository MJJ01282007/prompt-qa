# -*- coding: utf-8 -*-
"""rules.py 单元测试。"""

import unittest

from promptqa import ERROR, WARN, check_prompt, grade, score


def codes(text):
    return [i.code for i in check_prompt(text)]


class TestContrast(unittest.TestCase):
    def test_style_contrast(self):
        issues = check_prompt("写实照片级的人像，但要卡通动漫的二次元质感")
        hit = [i for i in issues if i.code == "Q101"]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0].level, ERROR)
        self.assertIn("写实", hit[0].msg)
        self.assertIn("卡通", hit[0].msg)

    def test_light_contrast(self):
        self.assertIn("Q102", codes("阳光充足明亮的房间，但整体昏暗幽暗"))

    def test_motion_contrast(self):
        self.assertIn("Q103", codes("人物完全静止定格，背景高速运动带动态模糊"))

    def test_no_false_positive_when_single_side(self):
        issues = check_prompt("一位女性站在明亮的房间里，9:16 竖构图")
        self.assertNotIn("Q101", [i.code for i in issues])
        self.assertNotIn("Q102", [i.code for i in issues])


class TestRequired(unittest.TestCase):
    def test_missing_subject_scene_size(self):
        issues = check_prompt("一张 {style} 的图，整体氛围安静")
        found = {i.code for i in issues}
        self.assertIn("Q201", found)
        self.assertIn("Q202", found)
        self.assertIn("Q203", found)

    def test_missing_duration_only_for_video(self):
        # 出现镜头类描述但没写时长 -> Q204
        self.assertIn("Q204", codes("镜头缓慢推近，一位女性站在街口"))
        # 纯图片描述不该要求时长
        self.assertNotIn("Q204", codes("一位女性站在街口，9:16 竖构图"))

    def test_size_detected(self):
        self.assertNotIn("Q203", codes("一位女性站在街口，1920x1080"))


class TestPlaceholder(unittest.TestCase):
    def test_placeholder_forms(self):
        issues = check_prompt("一位女性站在 {scene} 里，[光线] 柔和，TODO 补充细节，9:16 竖构图")
        hit = [i for i in issues if i.code == "Q701"]
        self.assertGreaterEqual(len(hit), 1)
        joined = " ".join(i.msg for i in hit)
        self.assertIn("{scene}", joined)
        self.assertIn("[光线]", joined)
        self.assertIn("TODO", joined)

    def test_markdown_link_is_not_placeholder(self):
        issues = check_prompt("一位女性站在街口，参考 [图例](https://example.com/a.png)，9:16 竖构图")
        self.assertNotIn("Q701", [i.code for i in issues])


class TestTextHygiene(unittest.TestCase):
    def test_meta_text(self):
        issues = check_prompt("一位女性站在街口，9:16 竖构图。注意：不要出现文字")
        hit = [i for i in issues if i.code == "Q301"]
        self.assertEqual(len(hit), 1)
        self.assertIn("注意", hit[0].msg)

    def test_negation_stack(self):
        self.assertIn("Q401", codes("不要出现文字，不要加水印，不要出现多余的肢体"))
        # 只有两个否定词不算堆叠
        self.assertNotIn("Q401", codes("不要出现文字，不要加水印"))

    def test_long_sentence(self):
        long_sentence = "一位女性站在街口" + "雨水打在伞面上，" * 14 + "远处有灯光。"
        hit = [i for i in check_prompt(long_sentence) if i.code == "Q501"]
        self.assertEqual(len(hit), 1)
        self.assertIn("超长单句", hit[0].msg)

    def test_repeated_word(self):
        text = "电影感的调色，电影感的颗粒，电影感的布光，电影感的构图，电影感的氛围，一位女性站在街口，9:16 竖构图"
        hit = [i for i in check_prompt(text) if i.code == "Q601"]
        self.assertEqual(len(hit), 1)
        self.assertIn("电影感", hit[0].msg)

    def test_repeat_below_threshold(self):
        text = "电影感的调色，电影感的颗粒，一位女性站在街口，9:16 竖构图"
        self.assertNotIn("Q601", codes(text))


class TestScore(unittest.TestCase):
    def test_clean_prompt_is_100(self):
        text = "一位穿米色风衣的女性站在旧书店门口，手里抱着泛黄的诗集。9:16 竖构图，浅景深，午后斜光从卷帘门缝隙里打进来。"
        issues = check_prompt(text)
        self.assertEqual(issues, [])
        self.assertEqual(score(issues), 100)
        self.assertEqual(grade(issues), "ok")

    def test_score_penalties_and_floor(self):
        issues = check_prompt("写实与卡通同现，明亮但昏暗，静止却高速运动，注意：请输出，{a} 和 {b} 和 {c}")
        self.assertLessEqual(score(issues), 40)
        self.assertEqual(grade(issues), "bad")
        # 大量 error 也不会掉到负数
        self.assertGreaterEqual(score(issues), 0)

    def test_issue_shape(self):
        issue = check_prompt("", where="x.txt#1")[0]
        d = issue.to_dict()
        self.assertEqual(set(d), {"code", "level", "msg", "hint", "where"})
        self.assertEqual(d["code"], "Q801")
        self.assertEqual(d["level"], ERROR)
        self.assertEqual(d["where"], "x.txt#1")


if __name__ == "__main__":
    unittest.main()
