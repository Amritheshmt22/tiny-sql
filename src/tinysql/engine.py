"""The executor: turns a parsed SelectStmt into rows.

Execution is a straight pipeline, one function per SQL clause, in the
order the clauses logically run:

    FROM  ->  WHERE  ->  GROUP BY/aggregates  ->  HAVING  ->  SELECT
          ->  DISTINCT  ->  ORDER BY  ->  LIMIT

Rows travel as dicts keyed by "label.column" (the label is the table
alias, or the table name when there is no alias). Working on dicts keeps
the code readable at the cost of some speed - a fair trade for a project
whose point is to show how a query engine fits together.

Two ideas are worth calling out:

* A "record" is a (context, group) pair. For a plain query the context is
  the row and the group is None. For a grouped query the context is the
  group's first row and the group is every row in the group, so an
  aggregate function can walk the group while plain columns still resolve.
* Joins are hash joins when the ON clause is a simple equality (the common
  case) and nested loops otherwise. That single optimisation is what makes
  a join over a few thousand rows feel instant instead of quadratic.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cmp_to_key
from typing import Any, Iterable

from .ast import (
    Between, BinaryOp, ColumnRef, Expr, FuncCall, InList, IsNull, Join,
    Literal, SelectStmt, Star, TableRef, UnaryOp,
)
from .errors import PlanError
from .table import Table

AGGREGATES = {"COUNT", "SUM", "AVG", "MIN", "MAX"}
SCALARS = {"UPPER", "LOWER", "LENGTH", "ABS", "ROUND"}


@dataclass
class Result:
    columns: list[str]
    rows: list[list[Any]]

    def dicts(self) -> list[dict]:
        return [dict(zip(self.columns, row)) for row in self.rows]


# --- relations -------------------------------------------------------------

class Relation:
    """A list of rows (dicts) plus the order of their qualified keys."""

    def __init__(self, columns: list[str], rows: list[dict]):
        self.columns = columns
        self.rows = rows


def qualify(label: str, column: str) -> str:
    return f"{label}.{column}"


def load_relation(db, ref: TableRef) -> Relation:
    table: Table = db.get(ref.name)
    label = ref.label
    columns = [qualify(label, c) for c in table.columns]
    rows = [dict(zip(columns, record)) for record in table.rows]
    return Relation(columns, rows)


def build_from(db, clause) -> Relation:
    if clause is None:
        return Relation([], [{}])
    if isinstance(clause, TableRef):
        return load_relation(db, clause)
    return build_join(db, clause)


def build_join(db, join: Join) -> Relation:
    left = build_from(db, join.left)
    right = load_relation(db, join.right)
    columns = left.columns + right.columns

    # Fast path: ON a.x = b.y with one side coming from each input.
    if isinstance(join.on, BinaryOp) and join.on.op == "=":
        left_keys, right_keys = _equi_keys(join.on, left.columns, right.columns)
        if left_keys is not None:
            return _hash_join(left, right, columns, left_keys, right_keys, join.kind)

    # General path: compare every pair of rows.
    rows = []
    for lrow in left.rows:
        matched = False
        for rrow in right.rows:
            merged = {**lrow, **rrow}
            if truthy(eval_expr(join.on, merged)):
                rows.append(merged)
                matched = True
        if not matched and join.kind == "left":
            rows.append({**lrow, **{c: None for c in right.columns}})
    return Relation(columns, rows)


def _equi_keys(on: BinaryOp, left_cols: list[str], right_cols: list[str]):
    """Split `a.x = b.y` into (left expression, right expression) sides."""
    for lside, rside in ((on.left, on.right), (on.right, on.left)):
        if not isinstance(lside, ColumnRef) or not isinstance(rside, ColumnRef):
            continue
        lkey = resolve_key(lside, left_cols)
        rkey = resolve_key(rside, right_cols)
        if lkey is not None and rkey is not None:
            return lkey, rkey
    return None, None


def _hash_join(left: Relation, right: Relation, columns, left_keys, right_keys, kind) -> Relation:
    """Build a hash table on the right side, then probe with the left.

    A NULL key never matches anything - in SQL, NULL = NULL is unknown,
    not true - so NULL-keyed rows are left out of the buckets entirely.
    """
    lkey, rkey = left_keys, right_keys
    buckets: dict[Any, list[dict]] = {}
    for rrow in right.rows:
        key = rrow.get(rkey)
        if key is None:
            continue
        buckets.setdefault(key, []).append(rrow)

    rows = []
    for lrow in left.rows:
        key = lrow.get(lkey)
        hits = buckets.get(key) if key is not None else None
        if hits:
            for rrow in hits:
                rows.append({**lrow, **rrow})
        elif kind == "left":
            rows.append({**lrow, **{c: None for c in right.columns}})
    return Relation(columns, rows)


def resolve_key(ref: ColumnRef, columns: list[str]) -> str | None:
    """Find the qualified key a column reference points at, or None."""
    lowered = {c.lower(): c for c in columns}
    if ref.table:
        key = lowered.get(f"{ref.table}.{ref.name}".lower())
        return key
    matches = [c for c in columns if c.split(".", 1)[1].lower() == ref.name.lower()]
    if len(matches) == 1:
        return matches[0]
    return None


# --- expression evaluation -------------------------------------------------

def eval_expr(expr: Expr, row: dict, group: list[dict] | None = None) -> Any:
    if isinstance(expr, Literal):
        return expr.value

    if isinstance(expr, ColumnRef):
        key = resolve_key(expr, list(row.keys()))
        if key is None:
            matches = [c for c in row if c.split(".", 1)[1].lower() == expr.name.lower()]
            if not matches:
                raise PlanError(f"unknown column {expr.name!r}")
            raise PlanError(f"ambiguous column {expr.name!r}; qualify it, e.g. {matches[0]}")
        return row[key]

    if isinstance(expr, Star):
        raise PlanError("'*' is only allowed in a select list or COUNT(*)")

    if isinstance(expr, UnaryOp):
        value = eval_expr(expr.operand, row, group)
        if expr.op == "NOT":
            return not truthy(value)
        if value is None:
            return None
        return -value

    if isinstance(expr, BinaryOp):
        return _eval_binary(expr, row, group)

    if isinstance(expr, InList):
        value = eval_expr(expr.expr, row, group)
        if value is None:
            return None
        options = [eval_expr(v, row, group) for v in expr.values]
        found = any(compare(value, option) == 0 for option in options if option is not None)
        return not found if expr.negated else found

    if isinstance(expr, Between):
        value = eval_expr(expr.expr, row, group)
        low = eval_expr(expr.low, row, group)
        high = eval_expr(expr.high, row, group)
        if value is None or low is None or high is None:
            return None
        inside = compare(value, low) >= 0 and compare(value, high) <= 0
        return not inside if expr.negated else inside

    if isinstance(expr, IsNull):
        value = eval_expr(expr.expr, row, group)
        return value is not None if expr.negated else value is None

    if isinstance(expr, FuncCall):
        return _eval_call(expr, row, group)

    raise PlanError(f"cannot evaluate {type(expr).__name__}")


def _eval_binary(expr: BinaryOp, row: dict, group: list[dict] | None) -> Any:
    op = expr.op
    if op == "AND":
        return truthy(eval_expr(expr.left, row, group)) and truthy(eval_expr(expr.right, row, group))
    if op == "OR":
        return truthy(eval_expr(expr.left, row, group)) or truthy(eval_expr(expr.right, row, group))

    left = eval_expr(expr.left, row, group)
    right = eval_expr(expr.right, row, group)

    if op == "LIKE":
        if left is None or right is None:
            return None
        return like(str(left), str(right))

    if op in ("+", "-", "*", "/"):
        if left is None or right is None:
            return None
        left, right = _numeric(left), _numeric(right)
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if right == 0:
            raise PlanError("division by zero")
        return left / right

    if left is None or right is None:
        return None
    order = compare(left, right)
    if op == "=":
        return order == 0
    if op == "<>":
        return order != 0
    if op == "<":
        return order < 0
    if op == "<=":
        return order <= 0
    if op == ">":
        return order > 0
    if op == ">=":
        return order >= 0
    raise PlanError(f"unsupported operator {op}")


def _numeric(value: Any) -> float | int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    try:
        text = str(value).strip()
        return float(text) if "." in text else int(text)
    except (TypeError, ValueError):
        raise PlanError(f"cannot use {value!r} in arithmetic") from None


def _eval_call(expr: FuncCall, row: dict, group: list[dict] | None) -> Any:
    name = expr.name.upper()

    if name in AGGREGATES:
        if group is None:
            raise PlanError(f"{name}() is only allowed in an aggregate query")
        return _aggregate(expr, group)

    if name in SCALARS:
        args = [eval_expr(a, row, group) for a in expr.args]
        if name == "UPPER":
            return None if args[0] is None else str(args[0]).upper()
        if name == "LOWER":
            return None if args[0] is None else str(args[0]).lower()
        if name == "LENGTH":
            return None if args[0] is None else len(str(args[0]))
        if name == "ABS":
            return None if args[0] is None else abs(_numeric(args[0]))
        if name == "ROUND":
            value = args[0]
            digits = args[1] if len(args) > 1 else 0
            return None if value is None else round(_numeric(value), int(digits))

    raise PlanError(f"unknown function {expr.name}()")


def _aggregate(expr: FuncCall, group: list[dict]) -> Any:
    name = expr.name.upper()

    if name == "COUNT":
        if not expr.args or isinstance(expr.args[0], Star):
            return len(group)
        values = [eval_expr(expr.args[0], row, None) for row in group]
        values = [v for v in values if v is not None]
        if expr.distinct:
            values = _distinct(values)
        return len(values)

    if len(expr.args) != 1:
        raise PlanError(f"{name}() takes exactly one argument")
    values = [eval_expr(expr.args[0], row, None) for row in group]
    values = [v for v in values if v is not None]
    if expr.distinct:
        values = _distinct(values)
    if not values:
        return None
    if name == "SUM":
        return sum(_numeric(v) for v in values)
    if name == "AVG":
        return sum(_numeric(v) for v in values) / len(values)
    if name == "MIN":
        return min(values, key=cmp_to_key(compare))
    if name == "MAX":
        return max(values, key=cmp_to_key(compare))
    raise PlanError(f"unknown aggregate {name}")


def _distinct(values: list) -> list:
    seen, out = set(), []
    for v in values:
        marker = (type(v).__name__, v)
        if marker not in seen:
            seen.add(marker)
            out.append(v)
    return out


# --- comparisons and small helpers ----------------------------------------

def compare(a: Any, b: Any) -> int:
    """Total order over mixed types: None last, numbers before text."""
    if a is None and b is None:
        return 0
    if a is None:
        return 1
    if b is None:
        return -1
    a_num = isinstance(a, (int, float)) and not isinstance(a, bool)
    b_num = isinstance(b, (int, float)) and not isinstance(b, bool)
    if a_num and b_num:
        return (a > b) - (a < b)
    if a_num != b_num:
        return -1 if a_num else 1
    a_str, b_str = str(a), str(b)
    return (a_str > b_str) - (a_str < b_str)


def truthy(value: Any) -> bool:
    return bool(value)


def like(text: str, pattern: str) -> bool:
    """SQL LIKE: % is any run of characters, _ is exactly one."""
    parts = []
    for ch in pattern:
        if ch == "%":
            parts.append(".*")
        elif ch == "_":
            parts.append(".")
        else:
            parts.append(re.escape(ch))
    return re.fullmatch("".join(parts), text, flags=re.DOTALL) is not None


# --- the pipeline ----------------------------------------------------------

def has_aggregate(expr: Expr | None) -> bool:
    if expr is None:
        return False
    if isinstance(expr, FuncCall):
        return expr.name.upper() in AGGREGATES or any(has_aggregate(a) for a in expr.args)
    if isinstance(expr, BinaryOp):
        return has_aggregate(expr.left) or has_aggregate(expr.right)
    if isinstance(expr, UnaryOp):
        return has_aggregate(expr.operand)
    if isinstance(expr, (InList,)):
        return has_aggregate(expr.expr) or any(has_aggregate(v) for v in expr.values)
    if isinstance(expr, Between):
        return has_aggregate(expr.expr) or has_aggregate(expr.low) or has_aggregate(expr.high)
    if isinstance(expr, IsNull):
        return has_aggregate(expr.expr)
    return False


def expand_columns(items, relation: Relation) -> list[tuple[Expr, str]]:
    """Turn select items into (expression, output name) pairs, expanding *."""
    out: list[tuple[Expr, str]] = []
    for item in items:
        if isinstance(item.expr, Star):
            if item.expr.table:
                prefix = item.expr.table.lower() + "."
                picked = [c for c in relation.columns if c.lower().startswith(prefix)]
                if not picked:
                    raise PlanError(f"no table or alias named {item.expr.table!r}")
            else:
                picked = list(relation.columns)
            for column in picked:
                out.append((ColumnRef(*column.split(".", 1)), column))
        else:
            name = item.alias or default_name(item.expr)
            out.append((item.expr, name))
    return out


def default_name(expr: Expr) -> str:
    if isinstance(expr, ColumnRef):
        return expr.name
    if isinstance(expr, FuncCall):
        inner = ",".join(default_name(a) if not isinstance(a, Star) else "*" for a in expr.args)
        return f"{expr.name.lower()}({inner})"
    return "expr"


def execute(db, stmt: SelectStmt) -> Result:
    relation = build_from(db, stmt.from_)

    if stmt.where is not None:
        relation = Relation(relation.columns, [r for r in relation.rows if truthy(eval_expr(stmt.where, r))])

    grouped = bool(stmt.group_by) or any(has_aggregate(i.expr) for i in stmt.items) \
        or has_aggregate(stmt.having) or any(has_aggregate(o.expr) for o in stmt.order_by)

    records: list[tuple[dict, list[dict] | None]] = []
    if grouped:
        if stmt.group_by:
            buckets: dict[tuple, list[dict]] = {}
            for row in relation.rows:
                key = tuple(_hashable(eval_expr(g, row)) for g in stmt.group_by)
                buckets.setdefault(key, []).append(row)
            groups = list(buckets.values())
        else:
            groups = [relation.rows]
        for group in groups:
            context = group[0] if group else {}
            if stmt.having is not None and not truthy(eval_expr(stmt.having, context, group)):
                continue
            records.append((context, group))
    else:
        records = [(row, None) for row in relation.rows]

    projections = expand_columns(stmt.items, relation)
    projected: list[tuple[dict, list[dict] | None, list[Any]]] = []
    for context, group in records:
        values = [eval_expr(expr, context, group) for expr, _ in projections]
        projected.append((context, group, values))

    if stmt.distinct:
        seen = set()
        kept = []
        for item in projected:
            marker = tuple((type(v).__name__, v) for v in item[2])
            if marker not in seen:
                seen.add(marker)
                kept.append(item)
        projected = kept

    if stmt.order_by:
        aliases = {name: expr for expr, name in projections}
        keyed = []
        for context, group, values in projected:
            keys = []
            for order in stmt.order_by:
                expr = order.expr
                if isinstance(expr, ColumnRef) and expr.table is None and expr.name in aliases:
                    expr = aliases[expr.name]
                keys.append(eval_expr(expr, context, group))
            keyed.append((keys, context, group, values))

        def cmp_rows(a, b):
            for i, order in enumerate(stmt.order_by):
                result = compare(a[0][i], b[0][i])
                if result:
                    return result if order.ascending else -result
            return 0

        keyed.sort(key=cmp_to_key(cmp_rows))
        projected = [(context, group, values) for _, context, group, values in keyed]

    if stmt.limit is not None:
        projected = projected[: stmt.limit]

    return Result(
        columns=[name for _, name in projections],
        rows=[values for _, _, values in projected],
    )


def _hashable(value: Any) -> Any:
    return (type(value).__name__, value)


class Database:
    """A bag of named tables plus a query entry point."""

    def __init__(self, data_dir: str | None = None):
        self.tables: dict[str, Table] = {}
        if data_dir:
            self.load_dir(data_dir)

    def load_dir(self, data_dir: str) -> None:
        import os

        for entry in sorted(os.listdir(data_dir)):
            if entry.lower().endswith(".csv"):
                name = entry[:-4]
                self.register(Table.from_csv(name, os.path.join(data_dir, entry)))

    def register(self, table: Table) -> None:
        self.tables[table.name.lower()] = table

    def get(self, name: str) -> Table:
        table = self.tables.get(name.lower())
        if table is None:
            known = ", ".join(sorted(t.name for t in self.tables.values())) or "none"
            raise PlanError(f"no table named {name!r} (tables: {known})")
        return table

    def query(self, sql: str) -> Result:
        from .parser import parse

        return execute(self, parse(sql))
