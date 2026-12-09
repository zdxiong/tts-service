import unittest

from app.core.text import extract_title, split_sentences


class SplitSentencesTest(unittest.TestCase):
    def test_splits_on_chinese_and_english_punctuation(self):
        text = "第一句。第二句！Third? 第四句；\n第五句"
        self.assertEqual(
            split_sentences(text),
            ["第一句。", "第二句！", "Third?", "第四句；", "第五句"],
        )

    def test_splits_long_sentence_by_clause(self):
        text = "这是前半段内容，这是后半段内容。"
        result = split_sentences(text, max_len=8)
        self.assertEqual(result, ["这是前半段内容，", "这是后半段内容。"])

    def test_hard_splits_a_clause_without_punctuation(self):
        result = split_sentences("abcdefghij", max_len=4)
        self.assertEqual(result, ["abcd", "efgh", "ij"])

    def test_ignores_empty_input(self):
        self.assertEqual(split_sentences(" \n "), [])


class ExtractTitleTest(unittest.TestCase):
    def test_extracts_title_from_first_sentence(self):
        text = "欢迎使用本地语音工作室。接下来是正文内容。"
        self.assertEqual(extract_title(text), "欢迎使用本地语音工作室")

    def test_extracts_english_title_and_strips_quotes(self):
        text = '“Hello world.” Today we talk about TTS.'
        self.assertEqual(extract_title(text), "Hello world")

    def test_limits_auto_title_length(self):
        title = extract_title("这是一个非常非常长的自动标题，需要被截断处理。", max_len=10)
        self.assertLessEqual(len(title), 10)
        self.assertTrue(title.endswith("…"))

    def test_ignores_empty_title_input(self):
        self.assertEqual(extract_title(" \n "), "")


if __name__ == "__main__":
    unittest.main()