from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RawJob:
    """One posting as a source reported it, before normalization."""
    ref: str                      # stable id within the source
    company: str
    title: str
    url: str
    locations: list[str] = field(default_factory=list)
    posted_at: int | None = None  # unix seconds
    deadline: str | None = None
    description: str = ""         # HTML or text
    terms: list[str] = field(default_factory=list)
    degrees: list[str] = field(default_factory=list)
    sponsorship: str = ""
    category_hint: str = ""
    salary: str = ""
    remote: bool = False
    active: bool = True
    hints: dict = field(default_factory=dict)  # facts read from a description we do not have here


@dataclass
class FetchResult:
    source: str                   # e.g. "simplify" or "greenhouse:spacex"
    jobs: list[RawJob] = field(default_factory=list)
    direct: bool = False          # the company's own board, so authoritative
    complete: bool = True         # False: absence from this result means nothing
    not_modified: bool = False
    error: str = ""
