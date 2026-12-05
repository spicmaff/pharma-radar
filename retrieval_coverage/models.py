"""Versioned retrieval contracts. No database or network side effects on import."""
from dataclasses import asdict, dataclass, field
from typing import Any
import datetime as dt
import hashlib
import json

SCHEMA = "retrieval-coverage/1"
VERSION = "1.0.0"


def utcnow():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="microseconds")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


class SourceError(RuntimeError):
    def __init__(self, message, category="unavailable", status=None, retryable=False):
        super().__init__(message)
        self.category = category
        self.status = status
        self.retryable = retryable

    def to_dict(self):
        return dict(message=str(self), category=self.category, status=self.status, retryable=self.retryable)


@dataclass
class Query:
    text: str
    identifiers: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    phases: list[str] = field(default_factory=list)
    since: str | None = None
    until: str | None = None
    date_field: str = "updated"
    page_size: int = 100
    options: dict = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.text, str) or len(self.text) > 4000:
            raise ValueError("Query text must be a string of at most 4000 characters")
        if not self.text.strip() and not self.identifiers and not self.options.get("allow_empty"):
            raise ValueError("An explicit public query or identifier is required")
        if not 1 <= self.page_size <= 1000:
            raise ValueError("page_size must be between 1 and 1000")
        for value in (self.since, self.until):
            if value is not None:
                dt.date.fromisoformat(value)
        if self.since and self.until and self.since > self.until:
            raise ValueError("since is later than until")
        if self.date_field not in {"updated", "published", "registered", "first_posted", "results_posted", "approved", "decision"}:
            raise ValueError("Unsupported date semantic")
        if not all(isinstance(x, str) for x in self.identifiers + self.countries + self.phases):
            raise ValueError("Identifiers, countries and phases must contain strings")

    def to_dict(self):
        return asdict(self)


@dataclass
class Record:
    source: str
    source_id: str
    kind: str
    title: str
    url: str
    identifiers: dict[str, list[str]] = field(default_factory=dict)
    abstract: str = ""
    countries: list[str] = field(default_factory=list)
    phases: list[str] = field(default_factory=list)
    dates: dict = field(default_factory=dict)
    links: list[dict] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    retrieved_at: str = ""
    source_version: str = ""

    def to_dict(self):
        return asdict(self)


@dataclass
class Page:
    records: list[Record]
    total: int | None = None
    next_cursor: Any = None
    exhausted: bool = False
    raw_count: int | None = None
    excluded: int = 0
    exclusion_reasons: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    source_version: str = ""

    def __post_init__(self):
        if self.raw_count is None:
            self.raw_count = len(self.records) + self.excluded
        if self.total is not None and self.total < 0:
            raise ValueError("A source total cannot be negative")
        if self.raw_count < 0 or self.excluded < 0:
            raise ValueError("Counts cannot be negative")
        if self.raw_count != len(self.records) + self.excluded:
            raise ValueError("raw_count must equal parsed records plus explicitly excluded records")
        if self.exclusion_reasons and sum(self.exclusion_reasons.values()) != self.excluded:
            raise ValueError("Exclusion reasons must sum to excluded")
        if self.exhausted and self.next_cursor is not None:
            raise ValueError("An exhausted page must not have a next cursor")

    def to_dict(self):
        return asdict(self)
