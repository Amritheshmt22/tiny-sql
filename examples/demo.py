#!/usr/bin/env python3
"""A guided tour of the engine: eight real queries against the sample data.

Run it from the project root:

    python3 examples/demo.py

Each block prints the question, the SQL and the result table, so the
output doubles as documentation.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tinysql.cli import format_table  # noqa: E402
from tinysql.engine import Database  # noqa: E402

QUERIES = [
    ("1. Filter and sort",
     "SELECT name, salary FROM employees WHERE salary > 100000 ORDER BY salary DESC LIMIT 5"),
    ("2. Group by with aggregates and HAVING",
     "SELECT d.name AS dept, COUNT(*) AS headcount, AVG(e.salary) AS avg_salary "
     "FROM employees e JOIN departments d ON e.dept_id = d.id "
     "GROUP BY d.name HAVING COUNT(*) >= 3 ORDER BY avg_salary DESC"),
    ("3. LEFT JOIN to find a department with no staff",
     "SELECT d.name AS dept, d.city FROM departments d "
     "LEFT JOIN employees e ON e.dept_id = d.id WHERE e.id IS NULL"),
    ("4. Self join: employees paid more than their manager",
     "SELECT e.name AS employee, e.salary AS pay, m.name AS manager, m.salary AS manager_pay "
     "FROM employees e JOIN employees m ON e.manager_id = m.id WHERE e.salary > m.salary"),
    ("5. Revenue by order status",
     "SELECT status, COUNT(*) AS orders, SUM(amount) AS revenue, "
     "ROUND(AVG(amount), 2) AS avg_order FROM orders GROUP BY status ORDER BY revenue DESC"),
    ("6. Customers whose best order was over 20000",
     "SELECT c.name AS customer, MAX(o.amount) AS best_order FROM customers c "
     "JOIN orders o ON o.customer_id = c.id GROUP BY c.name HAVING MAX(o.amount) > 20000 "
     "ORDER BY best_order DESC"),
    ("7. Pattern matching, IN and BETWEEN together",
     "SELECT name, dept_id, salary FROM employees "
     "WHERE dept_id IN (1, 4) AND salary BETWEEN 100000 AND 130000 AND name LIKE '%a%' ORDER BY name"),
    ("8. DISTINCT plus a scalar function",
     "SELECT DISTINCT UPPER(city) AS city FROM departments ORDER BY city"),
]


def main() -> int:
    db = Database(str(ROOT / "data"))
    print(f"tiny-sql demo - {len(db.tables)} tables loaded: "
          + ", ".join(sorted(t.name for t in db.tables.values())) + "\n")
    for title, sql in QUERIES:
        print("=" * 78)
        print(title)
        print("-" * 78)
        print("  " + sql)
        print()
        print(format_table(db.query(sql)))
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
