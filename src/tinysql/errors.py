"""Error types. Every failure the user can cause gets a clear message."""


class TinySqlError(Exception):
    """Base class for all tiny-sql errors."""


class LexError(TinySqlError):
    """Bad character or unterminated string in the SQL text."""


class ParseError(TinySqlError):
    """The SQL text does not match the grammar."""


class PlanError(TinySqlError):
    """The query is syntactically fine but refers to something that does not exist."""
