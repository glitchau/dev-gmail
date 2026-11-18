"""Which senders a rule covers (D-041): a rule naming the address, or its domain, covers it.

A rule's senders are addresses (news@shop.example), domains (@shop.example) or words Gmail's
from: also matches against the domain (shop.example); the last two cover subdomains too.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Rule


class Coverage:
    def __init__(self, entries: list[str]) -> None:
        self.addresses: set[str] = set()
        self.domains: set[str] = set()
        for entry in entries:
            entry = entry.strip().lower()
            if not entry:
                continue
            if entry.startswith("@"):
                self.domains.add(entry[1:])
            elif "@" in entry:
                self.addresses.add(entry)
            else:
                self.domains.add(entry)

    def covers(self, address: str, domain: str) -> bool:
        if address in self.addresses:
            return True
        parts = domain.split(".")
        return any(".".join(parts[i:]) in self.domains for i in range(len(parts)))


def of_rules(db: Session) -> Coverage:
    """Every rule counts, paused or not approved too (the owner chose this, D-041)."""
    entries: list[str] = []
    for definition in db.scalars(select(Rule.definition)):
        entries += (definition or {}).get("conditions", {}).get("senders", [])
    return Coverage(entries)
