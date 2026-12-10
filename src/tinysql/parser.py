"""Recursive-descent parser: tokens in, SelectStmt out.

The grammar is a small subset of SQL:

    select     := SELECT [DISTINCT] select_list [FROM from_clause]
                  [WHERE expr] [GROUP BY expr_list] [HAVING expr]
                  [ORDER BY order_list] [LIMIT number] [';']
    select_list:= select_item (',' select_item)*
    select_item:= '*' | (ident '.')? '*' | expr [[AS] alias]
    from_clause:= table_ref (join)*
    table_ref  := ident [[AS] alias]
    join       := [INNER | LEFT [OUTER]] JOIN table_ref ON expr
    order_list := expr [ASC | DESC] (',' expr [ASC | DESC])*

Expression precedence, loosest first: OR, AND, NOT, comparison
(= <> < <= > >= LIKE IN BETWEEN IS NULL), + -, * /, unary -, primary.

Each function below handles one precedence level, which is the standard
way to make precedence obvious instead of encoding it in a table.
"""
from .ast import (
    Between, BinaryOp, ColumnRef, FuncCall, InList, IsNull, Join, Literal,
    OrderItem, SelectItem, SelectStmt, Star, TableRef, UnaryOp,
)
from .errors import ParseError
from .lexer import Token, tokenize

COMPARISONS = {"=", "<>", "!=", "<", "<=", ">", ">="}
RESERVED_ALIAS_WORDS = {
    "FROM", "WHERE", "GROUP", "HAVING", "ORDER", "LIMIT", "JOIN", "INNER",
    "LEFT", "OUTER", "ON", "AND", "OR", "AS", "ASC", "DESC", "BY",
}


class Parser:
    def __init__(self, sql: str):
        self.sql = sql
        self.tokens = tokenize(sql)
        self.pos = 0

    # --- token helpers -----------------------------------------------------

    @property
    def current(self) -> Token:
        return self.tokens[self.pos]

    def advance(self) -> Token:
        token = self.tokens[self.pos]
        if token.kind != "EOF":
            self.pos += 1
        return token

    def at_keyword(self, *words: str) -> bool:
        token = self.current
        return token.kind == "KEYWORD" and token.value.upper() in words

    def at_op(self, *ops: str) -> bool:
        token = self.current
        return token.kind == "OP" and token.value in ops

    def at(self, kind: str, value: str | None = None) -> bool:
        token = self.current
        if token.kind != kind:
            return False
        return value is None or token.value == value

    def eat_keyword(self, *words: str) -> bool:
        if self.at_keyword(*words):
            self.advance()
            return True
        return False

    def expect_keyword(self, word: str) -> None:
        if not self.eat_keyword(word):
            self.fail(f"expected {word}")

    def expect(self, kind: str, what: str) -> Token:
        if not self.at(kind):
            self.fail(f"expected {what}")
        return self.advance()

    def fail(self, message: str) -> None:
        token = self.current
        found = token.value if token.kind != "EOF" else "end of query"
        raise ParseError(f"{message}, found {found!r} at position {token.pos}")

    # --- statements --------------------------------------------------------

    def parse(self) -> SelectStmt:
        stmt = self.parse_select()
        if self.at("SEMI"):
            self.advance()
        if not self.at("EOF"):
            self.fail("expected end of query")
        return stmt

    def parse_select(self) -> SelectStmt:
        self.expect_keyword("SELECT")
        distinct = self.eat_keyword("DISTINCT")
        items = self.parse_select_list()

        from_: TableRef | Join | None = None
        if self.eat_keyword("FROM"):
            from_ = self.parse_from()

        where = None
        if self.eat_keyword("WHERE"):
            where = self.parse_expr()

        group_by: list = []
        if self.at_keyword("GROUP"):
            self.advance()
            self.expect_keyword("BY")
            group_by = self.parse_expr_list()

        having = None
        if self.eat_keyword("HAVING"):
            having = self.parse_expr()

        order_by: list[OrderItem] = []
        if self.at_keyword("ORDER"):
            self.advance()
            self.expect_keyword("BY")
            order_by = self.parse_order_list()

        limit = None
        if self.eat_keyword("LIMIT"):
            token = self.expect("NUMBER", "a number after LIMIT")
            if "." in token.value:
                self.fail("LIMIT must be a whole number")
            limit = int(token.value)
            if limit < 0:
                self.fail("LIMIT must not be negative")

        return SelectStmt(
            items=items, from_=from_, where=where, group_by=group_by,
            having=having, order_by=order_by, limit=limit, distinct=distinct,
        )

    def parse_select_list(self) -> list[SelectItem]:
        items = [self.parse_select_item()]
        while self.at("COMMA"):
            self.advance()
            items.append(self.parse_select_item())
        return items

    def parse_select_item(self) -> SelectItem:
        # bare * or t.*
        if self.at_op("*"):
            self.advance()
            return SelectItem(Star())
        if self.at("IDENT") and self.tokens[self.pos + 1].kind == "DOT" \
                and self.tokens[self.pos + 2].kind == "OP" and self.tokens[self.pos + 2].value == "*":
            table = self.advance().value
            self.advance()   # dot
            self.advance()   # star
            return SelectItem(Star(table))

        expr = self.parse_expr()
        alias = None
        if self.eat_keyword("AS"):
            alias = self.expect_alias()
        elif self.at("IDENT"):
            alias = self.advance().value
        elif self.at_keyword() and self.current.value.upper() not in RESERVED_ALIAS_WORDS:
            alias = self.advance().value
        return SelectItem(expr, alias)

    def expect_alias(self) -> str:
        token = self.current
        if token.kind in ("IDENT", "STRING"):
            return self.advance().value
        if token.kind == "KEYWORD" and token.value.upper() not in RESERVED_ALIAS_WORDS:
            return self.advance().value
        self.fail("expected an alias")

    def parse_from(self) -> TableRef | Join:
        node: TableRef | Join = self.parse_table_ref()
        while True:
            if self.at_keyword("JOIN"):
                self.advance()
                node = self.parse_join_tail(node, "inner")
            elif self.at_keyword("INNER"):
                self.advance()
                self.expect_keyword("JOIN")
                node = self.parse_join_tail(node, "inner")
            elif self.at_keyword("LEFT"):
                self.advance()
                self.eat_keyword("OUTER")
                self.expect_keyword("JOIN")
                node = self.parse_join_tail(node, "left")
            else:
                return node

    def parse_join_tail(self, left: TableRef | Join, kind: str) -> Join:
        right = self.parse_table_ref()
        self.expect_keyword("ON")
        on = self.parse_expr()
        return Join(left=left, right=right, kind=kind, on=on)

    def parse_table_ref(self) -> TableRef:
        name = self.expect("IDENT", "a table name").value
        alias = None
        if self.eat_keyword("AS"):
            alias = self.expect_alias()
        elif self.at("IDENT"):
            alias = self.advance().value
        return TableRef(name=name, alias=alias)

    def parse_order_list(self) -> list[OrderItem]:
        items = [self.parse_order_item()]
        while self.at("COMMA"):
            self.advance()
            items.append(self.parse_order_item())
        return items

    def parse_order_item(self) -> OrderItem:
        expr = self.parse_expr()
        ascending = True
        if self.eat_keyword("DESC"):
            ascending = False
        else:
            self.eat_keyword("ASC")
        return OrderItem(expr, ascending)

    def parse_expr_list(self) -> list:
        items = [self.parse_expr()]
        while self.at("COMMA"):
            self.advance()
            items.append(self.parse_expr())
        return items

    # --- expressions -------------------------------------------------------

    def parse_expr(self):
        return self.parse_or()

    def parse_or(self):
        node = self.parse_and()
        while self.eat_keyword("OR"):
            node = BinaryOp("OR", node, self.parse_and())
        return node

    def parse_and(self):
        node = self.parse_not()
        while self.eat_keyword("AND"):
            node = BinaryOp("AND", node, self.parse_not())
        return node

    def parse_not(self):
        if self.eat_keyword("NOT"):
            return UnaryOp("NOT", self.parse_not())
        return self.parse_comparison()

    def parse_comparison(self):
        node = self.parse_additive()
        while True:
            if self.at_op(*COMPARISONS):
                op = self.advance().value
                if op == "!=":
                    op = "<>"
                node = BinaryOp(op, node, self.parse_additive())
            elif self.eat_keyword("LIKE"):
                node = BinaryOp("LIKE", node, self.parse_additive())
            elif self.at_keyword("NOT") and self.tokens[self.pos + 1].kind == "KEYWORD" \
                    and self.tokens[self.pos + 1].value.upper() in ("LIKE", "IN", "BETWEEN"):
                self.advance()  # NOT
                node = self.parse_negated_predicate(node)
            elif self.eat_keyword("IN"):
                node = InList(node, self.parse_paren_list())
            elif self.eat_keyword("BETWEEN"):
                low = self.parse_additive()
                self.expect_keyword("AND")
                high = self.parse_additive()
                node = Between(node, low, high)
            elif self.eat_keyword("IS"):
                negated = self.eat_keyword("NOT")
                if not self.eat_keyword("NULL"):
                    self.fail("expected NULL after IS")
                node = IsNull(node, negated)
            else:
                return node

    def parse_negated_predicate(self, node):
        """Handles `x NOT LIKE y`, `x NOT IN (...)`, `x NOT BETWEEN a AND b`."""
        if self.eat_keyword("LIKE"):
            return UnaryOp("NOT", BinaryOp("LIKE", node, self.parse_additive()))
        if self.eat_keyword("IN"):
            return InList(node, self.parse_paren_list(), negated=True)
        self.expect_keyword("BETWEEN")
        low = self.parse_additive()
        self.expect_keyword("AND")
        high = self.parse_additive()
        return Between(node, low, high, negated=True)

    def parse_paren_list(self) -> list:
        self.expect("LPAREN", "'(' after IN")
        values = self.parse_expr_list()
        self.expect("RPAREN", "')' to close the IN list")
        return values

    def parse_additive(self):
        node = self.parse_multiplicative()
        while self.at_op("+", "-"):
            op = self.advance().value
            node = BinaryOp(op, node, self.parse_multiplicative())
        return node

    def parse_multiplicative(self):
        node = self.parse_unary()
        while self.at_op("*", "/"):
            op = self.advance().value
            node = BinaryOp(op, node, self.parse_unary())
        return node

    def parse_unary(self):
        if self.at_op("-"):
            self.advance()
            return UnaryOp("-", self.parse_unary())
        if self.at_op("+"):
            self.advance()
            return self.parse_unary()
        return self.parse_primary()

    def parse_primary(self):
        token = self.current

        if token.kind == "NUMBER":
            self.advance()
            return Literal(float(token.value) if "." in token.value else int(token.value))
        if token.kind == "STRING":
            self.advance()
            return Literal(token.value)
        if self.at_keyword("NULL"):
            self.advance()
            return Literal(None)
        if self.at_keyword("TRUE"):
            self.advance()
            return Literal(True)
        if self.at_keyword("FALSE"):
            self.advance()
            return Literal(False)
        if token.kind == "LPAREN":
            self.advance()
            node = self.parse_expr()
            self.expect("RPAREN", "')'")
            return node

        if token.kind in ("IDENT", "KEYWORD") and token.value.upper() in _FUNCTION_NAMES \
                and self.tokens[self.pos + 1].kind == "LPAREN":
            name = self.advance().value.upper()
            self.advance()  # (
            distinct = self.eat_keyword("DISTINCT")
            args: list = []
            if self.at_op("*"):
                self.advance()
                args.append(Star())
            elif not self.at("RPAREN"):
                args = self.parse_expr_list()
            self.expect("RPAREN", "')' to close the function call")
            return FuncCall(name=name, args=args, distinct=distinct)

        if token.kind == "IDENT":
            first = self.advance().value
            if self.at("DOT"):
                self.advance()
                second = self.expect("IDENT", "a column name after '.'").value
                return ColumnRef(table=first, name=second)
            return ColumnRef(table=None, name=first)

        self.fail("expected an expression")


# Only these names may be called as functions; everything else is a column.
_FUNCTION_NAMES = {"COUNT", "SUM", "AVG", "MIN", "MAX", "UPPER", "LOWER", "LENGTH", "ABS", "ROUND"}


def parse(sql: str) -> SelectStmt:
    """Parse one SELECT statement."""
    return Parser(sql).parse()
