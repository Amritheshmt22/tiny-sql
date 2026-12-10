"""Tokenizer: turns SQL text into a flat list of tokens.

The lexer is deliberately dumb. It knows about numbers, quoted strings,
identifiers, a fixed keyword set and punctuation - nothing else. All the
structure lives in the parser, which keeps both pieces easy to test.
"""
from dataclasses import dataclass

from .errors import LexError

KEYWORDS = {
    "SELECT", "DISTINCT", "FROM", "WHERE", "GROUP", "BY", "HAVING",
    "ORDER", "LIMIT", "AS", "AND", "OR", "NOT", "NULL", "IS", "IN",
    "LIKE", "BETWEEN", "ASC", "DESC", "JOIN", "INNER", "LEFT", "OUTER",
    "ON", "TRUE", "FALSE", "COUNT", "SUM", "AVG", "MIN", "MAX",
}

# Longest first so "<=" wins over "<".
OPERATORS = ["<=", ">=", "<>", "!=", "=", "<", ">", "+", "-", "*", "/"]

PUNCTUATION = {",": "COMMA", "(": "LPAREN", ")": "RPAREN", ";": "SEMI", ".": "DOT"}


@dataclass(frozen=True)
class Token:
    kind: str   # KEYWORD, IDENT, NUMBER, STRING, OP, COMMA, LPAREN, RPAREN, SEMI, DOT, EOF
    value: str
    pos: int    # character offset, for error messages

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Token({self.kind}, {self.value!r})"


def tokenize(sql: str) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]

        if ch in " \t\r\n":
            i += 1
            continue

        # -- line comment
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            while i < n and sql[i] != "\n":
                i += 1
            continue

        # string literal: 'it''s' -> it's
        if ch == "'":
            start = i
            i += 1
            parts: list[str] = []
            while True:
                if i >= n:
                    raise LexError(f"unterminated string starting at position {start}")
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        parts.append("'")
                        i += 2
                        continue
                    i += 1
                    break
                parts.append(sql[i])
                i += 1
            tokens.append(Token("STRING", "".join(parts), start))
            continue

        # number: 12, 3.5
        if ch.isdigit() or (ch == "." and i + 1 < n and sql[i + 1].isdigit()):
            start = i
            seen_dot = False
            while i < n and (sql[i].isdigit() or (sql[i] == "." and not seen_dot)):
                if sql[i] == ".":
                    seen_dot = True
                i += 1
            tokens.append(Token("NUMBER", sql[start:i], start))
            continue

        # identifier or keyword
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (sql[i].isalnum() or sql[i] == "_"):
                i += 1
            word = sql[start:i]
            kind = "KEYWORD" if word.upper() in KEYWORDS else "IDENT"
            tokens.append(Token(kind, word, start))
            continue

        # operators
        for op in OPERATORS:
            if sql.startswith(op, i):
                tokens.append(Token("OP", op, i))
                i += len(op)
                break
        else:
            if ch in PUNCTUATION:
                tokens.append(Token(PUNCTUATION[ch], ch, i))
                i += 1
            else:
                raise LexError(f"unexpected character {ch!r} at position {i}")

    tokens.append(Token("EOF", "", n))
    return tokens
