"""Everything the user has written across all resume versions."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..skills import find_skills
from . import latex


@dataclass
class Bank:
    entries: dict[str, latex.Entry] = field(default_factory=dict)   # merged bullets from every version
    bullets: dict[str, tuple[latex.Bullet, str]] = field(default_factory=dict)  # id -> (bullet, entry id)
    origins: dict[str, set[str]] = field(default_factory=dict)      # entry id -> resume names
    skill_items: dict[str, str] = field(default_factory=dict)       # lowercase -> as written
    text: str = ""


def build(resumes: list[tuple[str, latex.Resume]]) -> Bank:
    bank = Bank()
    chunks = []
    for name, r in resumes:
        for e in sorted(r.entries, key=lambda e: e.commented):
            have = bank.entries.get(e.id)
            if have is None:
                have = bank.entries[e.id] = latex.Entry(e.id, e.section, e.heading, e.title, [], e.commented, e.wrap)
            elif have.commented and not e.commented:
                have.commented, have.heading, have.section, have.wrap = False, e.heading, e.section, e.wrap
            bank.origins.setdefault(e.id, set()).add(name)
            for b in e.bullets:
                if b.id not in bank.bullets:
                    have.bullets.append(b)
                    bank.bullets[b.id] = (b, e.id)
                elif bank.bullets[b.id][0].commented and not b.commented:
                    bank.bullets[b.id][0].commented = False
        for line in r.skills:
            for item in line.items:
                bank.skill_items.setdefault(item.lower(), item)
    for e in bank.entries.values():
        chunks += [e.title, latex.to_text(e.heading)[0], *(b.text for b in e.bullets)]
    bank.text = "\n".join(chunks + list(bank.skill_items.values())).replace("**", "")
    return bank


def entry_text(bank: Bank, entry_id: str) -> str:
    e = bank.entries[entry_id]
    return "\n".join([e.title, latex.to_text(e.heading)[0], *(b.text for b in e.bullets)]).replace("**", "")


def bank_skills(bank: Bank) -> set[str]:
    return find_skills(bank.text)
