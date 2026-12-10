"""The abstract syntax tree.

Each node is a plain dataclass with no behaviour: the parser builds them,
the planner and executor read them. Keeping the tree dumb means the
parser can be tested by comparing trees, without running any query.
"""
from dataclasses import dataclass, field
from typing import Any


# --- expressions -----------------------------------------------------------

@dataclass
class Literal:
    value: Any


@dataclass
class ColumnRef:
    """A column, optionally qualified: `salary` or `e.salary`."""
    table: str | None
    name: str


@dataclass
class Star:
    """`*` or `t.*` - only legal in a select list or COUNT(*)."""
    table: str | None = None


@dataclass
class UnaryOp:
    op: str          # "-" or "NOT"
    operand: "Expr"


@dataclass
class BinaryOp:
    op: str          # = <> < <= > >= + - * / AND OR LIKE
    left: "Expr"
    right: "Expr"


@dataclass
class FuncCall:
    name: str
    args: list["Expr"]
    distinct: bool = False


@dataclass
class InList:
    expr: "Expr"
    values: list["Expr"]
    negated: bool = False


@dataclass
class Between:
    expr: "Expr"
    low: "Expr"
    high: "Expr"
    negated: bool = False


@dataclass
class IsNull:
    expr: "Expr"
    negated: bool = False


Expr = Literal | ColumnRef | Star | UnaryOp | BinaryOp | FuncCall | InList | Between | IsNull


# --- statements ------------------------------------------------------------

@dataclass
class SelectItem:
    expr: Expr
    alias: str | None = None


@dataclass
class OrderItem:
    expr: Expr
    ascending: bool = True


@dataclass
class TableRef:
    name: str
    alias: str | None = None

    @property
    def label(self) -> str:
        """The name rows are keyed under: the alias if there is one."""
        return self.alias or self.name


@dataclass
class Join:
    left: "FromClause"
    right: TableRef
    kind: str            # "inner" or "left"
    on: Expr


FromClause = TableRef | Join


@dataclass
class SelectStmt:
    items: list[SelectItem]
    from_: FromClause | None = None
    where: Expr | None = None
    group_by: list[Expr] = field(default_factory=list)
    having: Expr | None = None
    order_by: list[OrderItem] = field(default_factory=list)
    limit: int | None = None
    distinct: bool = False
