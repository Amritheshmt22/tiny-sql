#!/usr/bin/env python3
"""Rough timings on generated data, so the numbers in the README are measured.

    python3 examples/benchmark.py

It builds two tables in memory (customers and orders), then times a scan,
a group-by and a join. Pure Python, one core - expect milliseconds, not
microseconds.
"""
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tinysql.engine import Database  # noqa: E402
from tinysql.table import Table  # noqa: E402

CUSTOMERS = 2000
ORDERS = 50000
STATUSES = ["paid", "pending", "refunded", "cancelled"]
CITIES = ["Bengaluru", "Mumbai", "Pune", "Delhi", "Chennai", "Kochi", "Hyderabad"]


def build() -> Database:
    rng = random.Random(7)
    customers = [(i, f"Customer {i}", rng.choice(CITIES), rng.randint(2015, 2026))
                 for i in range(1, CUSTOMERS + 1)]
    orders = [(i, rng.randint(1, CUSTOMERS), rng.randint(100, 30000),
               rng.choice(STATUSES), f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}")
              for i in range(1, ORDERS + 1)]
    db = Database()
    db.register(Table.from_rows("customers", ["id", "name", "city", "signup_year"], customers))
    db.register(Table.from_rows("orders", ["id", "customer_id", "amount", "status", "placed_at"], orders))
    return db


def timed(db: Database, label: str, sql: str) -> None:
    started = time.perf_counter()
    result = db.query(sql)
    elapsed = (time.perf_counter() - started) * 1000
    print(f"{label:<46} {elapsed:8.1f} ms   ({len(result.rows)} rows)")


def main() -> int:
    db = build()
    print(f"{ORDERS} orders, {CUSTOMERS} customers\n")
    timed(db, "full scan + filter + sort", "SELECT id, amount FROM orders WHERE amount > 25000 ORDER BY amount DESC LIMIT 10")
    timed(db, "group by status", "SELECT status, COUNT(*) AS n, SUM(amount) AS total FROM orders GROUP BY status")
    timed(db, "hash join + group by city", "SELECT c.city, COUNT(*) AS n, SUM(o.amount) AS revenue FROM orders o JOIN customers c ON o.customer_id = c.id GROUP BY c.city ORDER BY revenue DESC")
    timed(db, "join + having", "SELECT c.name, SUM(o.amount) AS spend FROM orders o JOIN customers c ON o.customer_id = c.id GROUP BY c.name HAVING SUM(o.amount) > 400000 ORDER BY spend DESC LIMIT 5")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
