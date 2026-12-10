"""Command line front end.

Three ways to use it:

    python3 -m tinysql.cli "SELECT * FROM employees LIMIT 5"
    python3 -m tinysql.cli --format csv "SELECT ..."     # csv or json too
    python3 -m tinysql.cli                               # interactive shell

Every statement is also timed, because query timing is the first thing
anyone wants to know once a query engine runs.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import time
from pathlib import Path
from typing import Any

from .engine import Database, Result
from .errors import TinySqlError

DEFAULT_DATA = Path(__file__).resolve().parents[2] / "data"


def format_value(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".") if value != int(value) else str(int(value))
    return str(value)


def format_table(result: Result) -> str:
    headers = result.columns
    body = [[format_value(v) for v in row] for row in result.rows]
    widths = [len(h) for h in headers]
    for row in body:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))

    numeric = [
        all(isinstance(row[i], (int, float)) and not isinstance(row[i], bool) for row in result.rows)
        if result.rows else False
        for i in range(len(headers))
    ]

    def line(left: str, mid: str, right: str) -> str:
        return left + mid.join("-" * (w + 2) for w in widths) + right

    def render(cells: list[str]) -> str:
        padded = []
        for i, cell in enumerate(cells):
            padded.append(" " + (cell.rjust(widths[i]) if numeric[i] else cell.ljust(widths[i])) + " ")
        return "|" + "|".join(padded) + "|"

    out = [line("+", "+", "+"), render(headers), line("+", "+", "+")]
    out.extend(render(row) for row in body)
    out.append(line("+", "+", "+"))
    count = len(result.rows)
    out.append(f"{count} row{'s' if count != 1 else ''}")
    return "\n".join(out)


def format_csv(result: Result) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(result.columns)
    for row in result.rows:
        writer.writerow(["" if v is None else v for v in row])
    return buffer.getvalue().rstrip("\n")


def format_json(result: Result) -> str:
    return json.dumps(result.dicts(), indent=2, default=str)


FORMATTERS = {"table": format_table, "csv": format_csv, "json": format_json}


def run(db: Database, sql: str, fmt: str = "table", show_time: bool = True) -> int:
    started = time.perf_counter()
    try:
        result = db.query(sql)
    except TinySqlError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    elapsed = (time.perf_counter() - started) * 1000
    print(FORMATTERS[fmt](result))
    if show_time:
        print(f"({elapsed:.2f} ms)")
    return 0


def repl(db: Database, fmt: str) -> int:
    print("tiny-sql shell. Type SQL ending in ';', or .tables, .schema <table>, .quit")
    buffer = ""
    while True:
        try:
            prompt = "tiny-sql> " if not buffer else "      ... "
            line = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        stripped = line.strip()
        if not buffer and stripped.startswith("."):
            if stripped in (".quit", ".exit"):
                return 0
            if stripped == ".tables":
                print(", ".join(sorted(t.name for t in db.tables.values())))
                continue
            if stripped.startswith(".schema"):
                name = stripped[len(".schema"):].strip()
                if not name:
                    print("usage: .schema <table>")
                    continue
                try:
                    table = db.get(name)
                except TinySqlError as err:
                    print(f"error: {err}")
                    continue
                print(f"{table.name}({', '.join(table.columns)})  -- {len(table)} rows")
                continue
            print("unknown command; try .tables, .schema <table>, .quit")
            continue

        buffer += " " + stripped
        if not stripped.endswith(";"):
            continue
        sql, buffer = buffer.strip(), ""
        if not sql.strip(";"):
            continue
        run(db, sql, fmt)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tinysql", description="A small SQL engine over CSV files.")
    parser.add_argument("sql", nargs="?", help="SQL statement to run; omit for the interactive shell")
    parser.add_argument("--data", default=str(DEFAULT_DATA), help="directory of .csv tables")
    parser.add_argument("--format", default="table", choices=sorted(FORMATTERS), help="output format")
    parser.add_argument("--no-time", action="store_true", help="hide the query timing line")
    args = parser.parse_args(argv)

    try:
        db = Database(args.data)
    except TinySqlError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1

    if args.sql:
        return run(db, args.sql, args.format, show_time=not args.no_time)
    return repl(db, args.format)


if __name__ == "__main__":
    raise SystemExit(main())
