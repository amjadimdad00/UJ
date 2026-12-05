import sys
import unittest
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.text_filter import find_blocked_phrase, normalize_for_matching

PHRASES = ["blorpword", "two words", "ass"]


class TextFilterTests(unittest.TestCase):
    def test_matches_obfuscated_spellings(self):
        for text in (
            "BLORPWORD",
            "you blorpword",
            "b l o r p w o r d",
            "b.l.o.r.p.w.o.r.d",
            "bl0rpw0rd",
            "blorrrrpwooord",
            "TWO   WORDS",
            "t.w.o w0rds",
            "​blorp​word",
            "ａｓｓ",  # full-width letters
            "x b l o r p w o r d x",  # stray letters around a spaced-out word
            "i b l o r p w o r d",
        ):
            with self.subTest(text=text):
                self.assertIsNotNone(find_blocked_phrase(text, PHRASES))

    def test_does_not_match_innocent_text(self):
        for text in (
            "hello world",
            "class assistant",
            "classic bass",
            "as",
            "i a m ok",
            "blorpology",
            "blorpwords",
            "",
            "   ",
            "I scored 100 points",
        ):
            with self.subTest(text=text):
                self.assertIsNone(find_blocked_phrase(text, PHRASES))

    def test_returns_the_configured_phrase(self):
        self.assertEqual(find_blocked_phrase("x b l o r p w o r d x", PHRASES), "blorpword")

    def test_empty_phrase_list_and_blank_phrases_never_match(self):
        self.assertIsNone(find_blocked_phrase("anything", []))
        self.assertIsNone(find_blocked_phrase("anything", ["", "   ", "!!!"]))

    def test_normalize_is_stable(self):
        self.assertEqual(normalize_for_matching("F U C K!!"), "fuck")
        self.assertEqual(normalize_for_matching("b4d w.o.r.d"), "bad word")
        self.assertEqual(normalize_for_matching("Hello,   WORLD"), "hello world")


if __name__ == "__main__":
    unittest.main()
