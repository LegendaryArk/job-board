"""The editable source list, config/sources.yaml."""
from __future__ import annotations

import yaml

from .. import config

HEADER = """\
# Where postings come from. The weekly "Check sources" workflow edits this file:
# it retires sources that stop working and adds new ones that pass its checks.
# You can edit it too. Company watchlists live in companies.yaml.
#   feeds:    community lists. kind is listings (JSON), table (Markdown),
#             or companies (Markdown with one table per company)
#             mixed: the list also has other jobs, so keep only internships
#   news:     RSS feeds read for funding announcements
#   boards:   job boards found for watchlist companies, as kind:slug
#   retired:  sources no longer read. Move one back to feeds to use it again
#   ignored:  repositories the weekly search should never add
#   strikes:  failed weekly checks in a row; two retires the source
"""
SECTIONS = ("feeds", "news", "boards", "retired", "ignored")


def load() -> dict:
    data = yaml.safe_load(config.SOURCES.read_text()) or {}
    for k in SECTIONS:
        data[k] = data.get(k) or []
    return data


def dump(data: dict) -> str:
    """One source per line, so the weekly commits are easy to read."""
    out = [HEADER, f"snapshot: {data.get('snapshot', '')}\n"]
    for k in SECTIONS:
        out.append(f"\n{k}:" + ("\n" if data[k] else " []\n"))
        out += ["  - " + yaml.safe_dump(x, default_flow_style=True, sort_keys=False, width=10_000, allow_unicode=True).removesuffix("...\n").strip() + "\n" for x in data[k]]
    return "".join(out)


def save(data: dict) -> None:
    config.SOURCES.write_text(dump(data))


def labels() -> dict[str, str]:
    d = load()
    return {x["name"]: x.get("label") or x["name"] for x in d["retired"] + d["feeds"] if x.get("name")}
