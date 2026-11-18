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


def _parts(entry: str) -> tuple[str | None, str]:
    """(address or None, domain) of a rule's sender entry."""
    entry = entry.strip().lower()
    if entry.startswith("@"):
        return None, entry[1:]
    if "@" in entry:
        return entry, entry.rsplit("@", 1)[1]
    return None, entry


def _under(domain: str, parent: str) -> bool:
    return domain == parent or domain.endswith("." + parent)


def overlap(a: str, b: str) -> bool:
    """Whether two sender entries can match the same sender: the same address, an address and
    a domain covering it, or a domain and one of its subdomains."""
    a_addr, a_dom = _parts(a)
    b_addr, b_dom = _parts(b)
    if a_addr and b_addr:
        return a_addr == b_addr
    if a_addr:
        return _under(a_dom, b_dom)
    if b_addr:
        return _under(b_dom, a_dom)
    return _under(a_dom, b_dom) or _under(b_dom, a_dom)


def keep_clashes(
    db: Session, rule_id: int | None, senders: list[str], keeps: bool
) -> list[tuple[str, str, str]]:
    """A sender kept as it is (a Keep rule) can't be in any other rule (D-042).

    For a rule about to be saved with these senders: (its sender, the other rule's sender, the
    other rule's name) for each clash. A Keep rule clashes with rules that act; a rule that acts
    clashes with Keep rules. Other Keep rules don't clash.
    """
    clashes = []
    for other in db.scalars(select(Rule).order_by(Rule.id)):
        if other.id == rule_id:
            continue
        other_keeps = (other.definition or {}).get("actions") == ["keep"]
        if other_keeps == keeps:
            continue
        for theirs in (other.definition or {}).get("conditions", {}).get("senders", []):
            for mine in senders:
                if overlap(mine, theirs):
                    clashes.append((mine, theirs, other.name))
    return clashes
