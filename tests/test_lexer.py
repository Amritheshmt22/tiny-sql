import unittest

from tinysql.errors import LexError
from tinysql.lexer import tokenize


def kinds(sql):
    return [(t.kind, t.value) for t in tokenize(sql) if t.kind != "EOF"]


class LexerTests(unittest.TestCase):
    def test_simple_select(self):
        self.assertEqual(
            kinds("SELECT name FROM t"),
            [("KEYWORD", "SELECT"), ("IDENT", "name"), ("KEYWORD", "FROM"), ("IDENT", "t")],
        )

    def test_keywords_are_case_insensitive(self):
        self.assertEqual(kinds("select a from b")[0], ("KEYWORD", "select"))

    def test_numbers_and_strings(self):
        self.assertEqual(
            kinds("42 3.5 'hi' 'it''s'"),
            [("NUMBER", "42"), ("NUMBER", "3.5"), ("STRING", "hi"), ("STRING", "it's")],
        )

    def test_comments_are_skipped(self):
        self.assertEqual(kinds("SELECT 1 -- trailing note"), [("KEYWORD", "SELECT"), ("NUMBER", "1")])

    def test_operators_longest_match_first(self):
        self.assertEqual(
            kinds("a <= b <> c >= d"),
            [("IDENT", "a"), ("OP", "<="), ("IDENT", "b"), ("OP", "<>"),
             ("IDENT", "c"), ("OP", ">="), ("IDENT", "d")],
        )

    def test_punctuation(self):
        self.assertEqual(
            kinds("f(a, b).c;"),
            [("IDENT", "f"), ("LPAREN", "("), ("IDENT", "a"), ("COMMA", ","),
             ("IDENT", "b"), ("RPAREN", ")"), ("DOT", "."), ("IDENT", "c"), ("SEMI", ";")],
        )

    def test_unexpected_character(self):
        with self.assertRaises(LexError):
            tokenize("SELECT @x")

    def test_unterminated_string(self):
        with self.assertRaises(LexError):
            tokenize("SELECT 'oops")


if __name__ == "__main__":
    unittest.main()
