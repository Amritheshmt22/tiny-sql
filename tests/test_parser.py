import unittest

from tinysql.ast import BinaryOp, Between, ColumnRef, FuncCall, InList, IsNull, Literal, Star
from tinysql.errors import ParseError
from tinysql.parser import parse


class ParserTests(unittest.TestCase):
    def test_select_star(self):
        stmt = parse("SELECT * FROM employees")
        self.assertIsInstance(stmt.items[0].expr, Star)
        self.assertEqual(stmt.from_.name, "employees")

    def test_qualified_star(self):
        stmt = parse("SELECT e.* FROM employees e")
        self.assertEqual(stmt.items[0].expr.table, "e")

    def test_alias_with_and_without_as(self):
        stmt = parse("SELECT salary AS pay, name who FROM employees")
        self.assertEqual([i.alias for i in stmt.items], ["pay", "who"])

    def test_and_binds_tighter_than_or(self):
        stmt = parse("SELECT * FROM t WHERE a OR b AND c")
        expr = stmt.where
        self.assertEqual(expr.op, "OR")
        self.assertEqual(expr.right.op, "AND")

    def test_arithmetic_precedence(self):
        stmt = parse("SELECT * FROM t WHERE a + b * 2 = 10")
        self.assertEqual(stmt.where.op, "=")
        self.assertEqual(stmt.where.left.op, "+")
        self.assertEqual(stmt.where.left.right.op, "*")

    def test_unary_minus(self):
        stmt = parse("SELECT * FROM t WHERE x = -5")
        self.assertEqual(stmt.where.right.operand.value, 5)

    def test_join_with_alias_and_on(self):
        stmt = parse("SELECT e.name, d.name FROM employees e JOIN departments d ON e.dept_id = d.id")
        self.assertEqual(stmt.from_.kind, "inner")
        self.assertEqual(stmt.from_.right.alias, "d")
        self.assertEqual(stmt.from_.on.op, "=")

    def test_left_outer_join(self):
        stmt = parse("SELECT * FROM a LEFT OUTER JOIN b ON a.id = b.id")
        self.assertEqual(stmt.from_.kind, "left")

    def test_group_by_having_order_limit(self):
        stmt = parse(
            "SELECT dept_id, COUNT(*) AS n FROM employees "
            "GROUP BY dept_id HAVING COUNT(*) > 1 ORDER BY n DESC LIMIT 3"
        )
        self.assertEqual(len(stmt.group_by), 1)
        self.assertEqual(stmt.having.op, ">")
        self.assertFalse(stmt.order_by[0].ascending)
        self.assertEqual(stmt.limit, 3)

    def test_distinct(self):
        self.assertTrue(parse("SELECT DISTINCT city FROM departments").distinct)

    def test_in_list(self):
        stmt = parse("SELECT * FROM t WHERE id IN (1, 2, 3)")
        self.assertIsInstance(stmt.where, InList)
        self.assertEqual(len(stmt.where.values), 3)

    def test_not_in(self):
        stmt = parse("SELECT * FROM t WHERE id NOT IN (1)")
        self.assertTrue(stmt.where.negated)

    def test_between(self):
        stmt = parse("SELECT * FROM t WHERE x BETWEEN 1 AND 9")
        self.assertIsInstance(stmt.where, Between)

    def test_is_null(self):
        stmt = parse("SELECT * FROM t WHERE x IS NULL")
        self.assertIsInstance(stmt.where, IsNull)
        self.assertFalse(stmt.where.negated)

    def test_is_not_null(self):
        self.assertTrue(parse("SELECT * FROM t WHERE x IS NOT NULL").where.negated)

    def test_not_like(self):
        stmt = parse("SELECT * FROM t WHERE name NOT LIKE 'A%'")
        self.assertEqual(stmt.where.op, "NOT")
        self.assertEqual(stmt.where.operand.op, "LIKE")

    def test_count_star_and_distinct(self):
        stmt = parse("SELECT COUNT(*), COUNT(DISTINCT dept_id) FROM t")
        self.assertIsInstance(stmt.items[0].expr.args[0], Star)
        self.assertTrue(stmt.items[1].expr.distinct)

    def test_trailing_semicolon(self):
        parse("SELECT 1 FROM t;")

    def test_parse_errors(self):
        for bad in ["SELECT FROM t", "SELECT * FROM", "SELECT * FROM t WHERE", "SELECT * FROM t LIMIT"]:
            with self.assertRaises(ParseError, msg=bad):
                parse(bad)

    def test_extra_tokens_are_rejected(self):
        with self.assertRaises(ParseError):
            parse("SELECT 1 FROM t extra junk")


if __name__ == "__main__":
    unittest.main()
