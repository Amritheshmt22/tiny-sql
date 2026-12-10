"""Table storage: CSV files in, typed rows out.

A Table is a name, a list of column names and a list of row tuples. The
loader infers a type per cell (int, then float, then text) and treats an
empty cell as NULL. That inference is what lets `WHERE salary > 50000`
compare numbers instead of strings.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import PlanError


def infer(value: str) -> Any:
    """Turn one CSV cell into int, float, None or str."""
    text = value.strip()
    if text == "":
        return None
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return value


@dataclass
class Table:
    name: str
    columns: list[str]
    rows: list[tuple]

    @classmethod
    def from_rows(cls, name: str, columns: list[str], rows: list[tuple]) -> "Table":
        return cls(name=name, columns=list(columns), rows=[tuple(r) for r in rows])

    @classmethod
    def from_csv(cls, name: str, path: str | Path) -> "Table":
        with open(path, newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            try:
                header = next(reader)
            except StopIteration:
                raise PlanError(f"table file {path} is empty") from None
            columns = [h.strip() for h in header]
            rows = []
            for line_no, record in enumerate(reader, start=2):
                if not record:
                    continue
                if len(record) != len(columns):
                    raise PlanError(
                        f"{path}:{line_no} has {len(record)} fields, expected {len(columns)}"
                    )
                rows.append(tuple(infer(cell) for cell in record))
        return cls(name=name, columns=columns, rows=rows)

    def column_index(self, column: str) -> int:
        lowered = [c.lower() for c in self.columns]
        try:
            return lowered.index(column.lower())
        except ValueError:
            raise PlanError(
                f"table {self.name} has no column {column!r} (columns: {', '.join(self.columns)})"
            ) from None

    def __len__(self) -> int:
        return len(self.rows)
