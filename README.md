# tiny-sql

A small SQL engine written from scratch in Python. It reads `.csv` files and
runs real `SELECT` queries on them: a hand-written tokenizer, a recursive
descent parser, and an executor that filters, joins, groups, sorts and limits.
No SQL library, no pandas, no database - about 1,400 lines of plain Python
plus 52 unit tests.

```
$ python3 run.py "SELECT d.name AS dept, COUNT(*) AS headcount, AVG(e.salary) AS avg_salary
                  FROM employees e JOIN departments d ON e.dept_id = d.id
                  GROUP BY d.name HAVING COUNT(*) >= 3 ORDER BY avg_salary DESC"
+-------------+-----------+-------------+
| dept        | headcount |  avg_salary |
+-------------+-----------+-------------+
| Research    |         4 |      124250 |
| Engineering |         6 | 116666.6667 |
| Sales       |         5 |       77400 |
| Support     |         4 |       54000 |
+-------------+-----------+-------------+
4 rows
```

## What it does

You point it at a directory of CSV files and it treats each file as a table
(the file name is the table name, the first row is the header). Then you can
query:

- `SELECT` with column lists, `*`, `t.*` and `AS` aliases
- `WHERE` with `= <> < <= > >=`, `AND`, `OR`, `NOT`, `LIKE`, `IN`, `BETWEEN`,
  `IS NULL` / `IS NOT NULL`, arithmetic (`+ - * /`) and parentheses
- `INNER JOIN` and `LEFT JOIN ... ON`, including self joins (`employees e JOIN employees m`)
- `GROUP BY` with `COUNT`, `SUM`, `AVG`, `MIN`, `MAX` and `COUNT(DISTINCT x)`
- `HAVING`, `ORDER BY ... ASC|DESC` (multiple keys, by column or by alias),
  `LIMIT`, `DISTINCT`
- scalar functions: `UPPER`, `LOWER`, `LENGTH`, `ABS`, `ROUND`

Cells are typed on load: an integer stays an integer, `3.5` becomes a float,
and an empty cell becomes `NULL`. So `WHERE salary > 50000` compares numbers,
not strings, and `NULL` propagates through comparisons the way SQL says it
should (`NULL = NULL` is never true, so NULL join keys match nothing).

## How it works

A query goes through four stages, and each stage is its own module with its
own tests:

```
SQL text
   |  lexer.py      characters -> tokens (keywords, names, numbers, strings, operators)
   v
 tokens
   |  parser.py     tokens -> SelectStmt tree (ast.py), one function per precedence level
   v
 AST
   |  engine.py     FROM -> WHERE -> GROUP BY -> HAVING -> SELECT -> DISTINCT -> ORDER BY -> LIMIT
   v
Result(columns, rows)  ->  cli.py prints a table, CSV or JSON
```

Three details worth explaining, because they are the parts that are easy to get
wrong:

**Clause order is not the order you write them.** `GROUP BY` and `HAVING` run
before the select list, which is why `HAVING COUNT(*) > 1` works but filtering
on a select alias does not. `ORDER BY` runs last, after projection, so it can
see both the output columns and their aliases.

**Rows are dicts keyed `label.column`.** The label is the table alias when
there is one, otherwise the table name. `SELECT e.name, d.name` therefore keeps
two different columns apart, and a bare `name` that could mean either raises an
"ambiguous column" error that tells you to qualify it.

**Aggregates work on a "record" of (context row, group).** For a normal query
the context is the row and the group is empty. For a grouped query the context
is the group's first row and the group is every row in it. That is what lets
`SELECT dept_id, AVG(salary)` evaluate a plain column and an aggregate in the
same expression tree without any special-casing in the evaluator.

**Joins take the fast path when they can.** If the `ON` clause is a simple
`a.x = b.y` with one side from each input, the engine builds a hash table on the
right input and probes it with the left - linear instead of quadratic. Anything
else (say `ON a.x < b.id`) falls back to comparing every pair of rows. Both
paths produce identical results, and there is a test for each.

## Key files

| File | What is inside |
| --- | --- |
| `src/tinysql/lexer.py` | Tokenizer. Keywords, identifiers, numbers, `'quoted''strings'`, `--` comments, longest-match operators. |
| `src/tinysql/ast.py` | The syntax tree as plain dataclasses: `SelectStmt`, `Join`, `BinaryOp`, `FuncCall`, ... |
| `src/tinysql/parser.py` | Recursive descent parser, one method per precedence level (`parse_or` -> `parse_and` -> `parse_comparison` -> ... -> `parse_primary`). |
| `src/tinysql/engine.py` | The executor: relation building, hash and nested-loop joins, expression evaluation, grouping, sorting, `Database`. |
| `src/tinysql/table.py` | CSV loading with type inference (`int`, `float`, `NULL`, text). |
| `src/tinysql/cli.py` | Command line: one-shot query, interactive shell, table/CSV/JSON output, query timing. |
| `src/tinysql/errors.py` | `LexError`, `ParseError`, `PlanError` - every user mistake gets a readable message. |
| `run.py` | Launcher so a fresh clone runs with no install step. |
| `data/*.csv` | Sample tables: `employees`, `departments`, `customers`, `orders`. |
| `examples/demo.py` | Eight annotated queries against the sample data. |
| `examples/benchmark.py` | Timings on 50,000 generated orders. |
| `tests/` | 52 tests: lexer, parser, engine, and output formatting. |

## How to run

Needs Python 3.10 or newer. No dependencies, nothing to install.

```bash
# one query
python3 run.py "SELECT name, salary FROM employees ORDER BY salary DESC LIMIT 5"

# CSV or JSON output, and no timing line
python3 run.py --format csv  "SELECT * FROM departments"
python3 run.py --format json "SELECT city, COUNT(*) AS n FROM departments GROUP BY city"
python3 run.py --no-time "SELECT 1 + 1 AS two FROM departments LIMIT 1"

# interactive shell (statements end with ';')
python3 run.py
#   tiny-sql> .tables
#   tiny-sql> .schema employees
#   tiny-sql> SELECT name FROM employees WHERE dept_id = 1;

# your own CSVs
python3 run.py --data /path/to/csv/folder "SELECT * FROM my_table LIMIT 10"

# demo and benchmark
python3 examples/demo.py
python3 examples/benchmark.py

# tests
PYTHONPATH=src python3 -m unittest discover -s tests -t .
```

## Measured performance

From `examples/benchmark.py` on 50,000 orders and 2,000 customers (pure Python,
one core, no indexes):

| Query | Time |
| --- | --- |
| full scan + filter + sort | ~232 ms |
| `GROUP BY` over 50k rows | ~204 ms |
| hash join + `GROUP BY` | ~251 ms |
| join + `HAVING` + sort | ~260 ms |

Those numbers are the honest cost of interpreting an expression tree per row in
Python. The hash join is what keeps the join queries in the same range as a
plain scan instead of growing quadratically.

## What I learned

- **Precedence is a parser shape, not a table.** Writing one function per level
  makes `a OR b AND c` and `a + b * 2` obviously correct, and each level is
  easy to unit test on its own.
- **Tokenising is where error messages are won.** Tracking a character offset
  on every token is what lets the parser say "expected an expression, found
  'FROM' at position 7" instead of just "syntax error".
- **SQL's clause order is forced by semantics.** `HAVING` cannot see select
  aliases because it runs before the select list exists; `ORDER BY` can because
  it runs after.
- **A hash join is a small change with a big effect.** Building a dict on one
  side turns the join from O(n*m) into O(n+m), and it costs about 15 lines.
- **NULL is not a value, it is a missing one.** `NULL = NULL` must not be true,
  which means NULL join keys cannot match, and `SUM` over an empty group must be
  NULL while `COUNT` is 0. Getting this right needed its own tests.

## Limits and next steps

- No indexes, no query planner or cost model: every query scans its tables.
- No `UPDATE`/`INSERT`/`DELETE`, no subqueries, no `CASE`, no `UNION`, no window
  functions, no transactions. It is a read-only query engine.
- `GROUP BY` on a column not in the select list is allowed, and non-aggregated
  columns in a grouped query are taken from the group's first row (MySQL-style
  leniency rather than strict SQL).
- Text comparison is a plain string compare: no collation, no case folding.
- Natural next steps: a `CASE` expression, subqueries in `WHERE`, a simple index
  for equality lookups, and an `EXPLAIN` that prints the plan instead of running it.

## AI assistance

This project was built with an AI pair programmer (Instinct) writing code,
tests and this README alongside me. The design decisions, the debugging (for
example the NULL-key join bug that a test caught) and running the suite and
benchmark were done in the same sessions. Treat it as AI-assisted work, not
purely hand-written code.
