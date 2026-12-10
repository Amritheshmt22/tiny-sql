import unittest

from tinysql.engine import Database
from tinysql.errors import PlanError
from tinysql.table import Table


def sample_db() -> Database:
    db = Database()
    db.register(Table.from_rows(
        "employees",
        ["id", "name", "dept_id", "salary", "manager_id"],
        [
            (1, "Aarav", 10, 100, None),
            (2, "Bina", 10, 200, 1),
            (3, "Chetan", 20, 300, 1),
            (4, "Divya", None, None, None),
        ],
    ))
    db.register(Table.from_rows(
        "departments",
        ["id", "name", "city"],
        [(10, "Engineering", "Bengaluru"), (20, "Sales", "Mumbai"), (30, "Design", "Hyderabad")],
    ))
    return db


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.db = sample_db()

    def q(self, sql):
        return self.db.query(sql)

    def test_where_order_limit(self):
        result = self.q("SELECT name FROM employees WHERE salary > 100 ORDER BY name DESC LIMIT 1")
        self.assertEqual(result.columns, ["name"])
        self.assertEqual(result.rows, [["Chetan"]])

    def test_star_expands_to_qualified_columns(self):
        result = self.q("SELECT * FROM employees LIMIT 1")
        self.assertEqual(result.columns, ["employees.id", "employees.name", "employees.dept_id",
                                         "employees.salary", "employees.manager_id"])

    def test_alias_in_select_and_order_by(self):
        result = self.q("SELECT name AS who, salary * 2 AS doubled FROM employees "
                        "WHERE salary IS NOT NULL ORDER BY doubled DESC")
        self.assertEqual(result.columns, ["who", "doubled"])
        self.assertEqual(result.rows[0], ["Chetan", 600])

    def test_aggregates_with_group_by_and_having(self):
        result = self.q("SELECT dept_id, COUNT(*) AS n, SUM(salary) AS total FROM employees "
                        "GROUP BY dept_id HAVING COUNT(*) > 1 ORDER BY n DESC")
        self.assertEqual(result.rows, [[10, 2, 300]])

    def test_aggregate_over_empty_input_returns_one_row(self):
        result = self.q("SELECT COUNT(*) AS n, SUM(salary) AS total FROM employees WHERE id > 99")
        self.assertEqual(result.rows, [[0, None]])

    def test_aggregate_without_group_by_covers_whole_table(self):
        result = self.q("SELECT MIN(salary), MAX(salary), AVG(salary) FROM employees")
        self.assertEqual(result.rows, [[100, 300, 200]])

    def test_count_distinct(self):
        result = self.q("SELECT COUNT(DISTINCT dept_id) FROM employees")
        self.assertEqual(result.rows, [[2]])

    def test_inner_join_drops_unmatched_rows(self):
        result = self.q("SELECT e.name, d.name FROM employees e JOIN departments d ON e.dept_id = d.id")
        self.assertEqual(len(result.rows), 3)

    def test_left_join_keeps_unmatched_rows(self):
        result = self.q("SELECT e.name, d.name FROM employees e LEFT JOIN departments d "
                        "ON e.dept_id = d.id ORDER BY e.name")
        self.assertEqual(len(result.rows), 4)
        self.assertEqual(result.rows[-1], ["Divya", None])

    def test_left_join_counts_zero_for_empty_department(self):
        result = self.q("SELECT d.name, COUNT(e.id) AS n FROM departments d "
                        "LEFT JOIN employees e ON e.dept_id = d.id GROUP BY d.name ORDER BY n")
        self.assertEqual(result.rows[0], ["Design", 0])

    def test_null_keys_never_match_each_other(self):
        db = Database()
        db.register(Table.from_rows("l", ["k", "v"], [(1, "a"), (None, "b")]))
        db.register(Table.from_rows("r", ["k", "w"], [(1, "x"), (None, "y")]))
        result = db.query("SELECT l.v, r.w FROM l JOIN r ON l.k = r.k")
        self.assertEqual(result.rows, [["a", "x"]])

    def test_nested_loop_join_path(self):
        # ON e.dept_id < d.id is not an equality, so the general path runs.
        result = self.q("SELECT COUNT(*) FROM employees e JOIN departments d ON e.dept_id < d.id")
        # dept 10 rows (Aarav, Bina) match 20 and 30 -> 4; dept 20 row (Chetan) matches 30 -> 1
        self.assertEqual(result.rows, [[5]])

    def test_like_in_between(self):
        self.assertEqual(self.q("SELECT name FROM employees WHERE name LIKE 'A%'").rows, [["Aarav"]])
        self.assertEqual(self.q("SELECT name FROM employees WHERE name LIKE '%t%'").rows, [["Chetan"]])
        self.assertEqual(self.q("SELECT name FROM employees WHERE id IN (1, 3)").rows,
                         [["Aarav"], ["Chetan"]])
        self.assertEqual(self.q("SELECT name FROM employees WHERE salary BETWEEN 150 AND 250").rows,
                         [["Bina"]])

    def test_is_null(self):
        self.assertEqual(self.q("SELECT name FROM employees WHERE salary IS NULL").rows, [["Divya"]])

    def test_distinct(self):
        result = self.q("SELECT DISTINCT dept_id FROM employees ORDER BY dept_id")
        self.assertEqual(result.rows, [[10], [20], [None]])

    def test_scalar_functions(self):
        result = self.q("SELECT UPPER(name), LENGTH(name), ABS(-salary) FROM employees WHERE id = 1")
        self.assertEqual(result.rows, [["AARAV", 5, 100]])

    def test_round(self):
        self.assertEqual(self.q("SELECT ROUND(10 / 3, 2) FROM employees LIMIT 1").rows, [[3.33]])

    def test_limit_zero(self):
        self.assertEqual(self.q("SELECT * FROM employees LIMIT 0").rows, [])

    def test_errors(self):
        with self.assertRaises(PlanError):
            self.q("SELECT nope FROM employees")
        with self.assertRaises(PlanError):
            self.q("SELECT * FROM missing_table")
        with self.assertRaises(PlanError):
            self.q("SELECT salary / 0 FROM employees")
        with self.assertRaises(PlanError):
            self.q("SELECT name FROM employees e JOIN departments d ON e.dept_id = d.id")
        with self.assertRaises(PlanError):
            self.q("SELECT COUNT(*) FROM employees WHERE COUNT(*) > 1")

    def test_csv_round_trip(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "people.csv")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("id,name,score\n1,Ann,9.5\n2,Bob,\n")
            table = Table.from_csv("people", path)
            self.assertEqual(table.columns, ["id", "name", "score"])
            self.assertEqual(table.rows, [(1, "Ann", 9.5), (2, "Bob", None)])


if __name__ == "__main__":
    unittest.main()
