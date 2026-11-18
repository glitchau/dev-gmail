"""What a rule says, and the Gmail search it becomes (D-013).

Rules match with Gmail's own search when they run, so "words anywhere" also covers message
bodies without this app ever downloading them. Every query leaves out starred mail, and
Important mail unless the rule allows it (D-006); Spam and Bin are never listed.
"""

import hashlib
import json
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# "keep": do nothing; the senders are looked at and left alone on purpose (D-041).
Action = Literal["trash", "label", "mark_read", "remove_inbox", "archive", "keep"]
MAX_SENDERS = 100  # in a rule that acts: Gmail's search gets too long beyond this
MAX_KEEP_SENDERS = 500  # a Keep rule never searches Gmail
# After archiving, what happens to the Gmail copy (D-007, D-016).
ArchiveMode = Literal["bin", "keep", "label"]
Category = Literal["primary", "social", "promotions", "updates", "forums"]
GMAIL_CATEGORY = {"primary": "primary", "social": "social", "promotions": "promotions",
                  "updates": "updates", "forums": "forums"}  # fmt: skip
_SENDER = re.compile(r"^@?[A-Za-z0-9._%+\-]+(@[A-Za-z0-9.\-]+)?$")
_BAD_TEXT = re.compile(r"[(){}]")


class Conditions(BaseModel):
    """All set conditions must match (AND)."""

    senders: list[str] = Field(default_factory=list, max_length=500)
    subject: str = Field("", max_length=200)
    words: str = Field("", max_length=200)
    category: Category | None = None
    label: str = Field("", max_length=100)
    older_than_days: int | None = Field(None, ge=1, le=3650)
    larger_than_mb: float | None = Field(None, gt=0, le=50)
    has_attachment: bool = False
    unread: bool | None = None
    # The local model's category (D-023): matched by the engine, not by Gmail's search, and only
    # when the model was at least this sure.
    ai_category: str | None = Field(None, max_length=40)
    ai_min_confidence: float = Field(0.8, ge=0.5, le=1.0)

    @field_validator("ai_category")
    @classmethod
    def _category(cls, value: str | None) -> str | None:
        value = (value or "").strip().lower()
        if not value:
            return None
        if not re.match(r"^[a-z0-9][a-z0-9-]{0,39}$", value):
            raise ValueError("not a category")
        return value

    @field_validator("senders")
    @classmethod
    def _senders(cls, value: list[str]) -> list[str]:
        cleaned = []
        for sender in value:
            sender = sender.strip().lower()
            if not sender:
                continue
            if not _SENDER.match(sender):
                raise ValueError(f"'{sender}' is not an address or domain")
            cleaned.append(sender)
        return list(dict.fromkeys(cleaned))

    @field_validator("subject", "words", "label")
    @classmethod
    def _text(cls, value: str) -> str:
        value = value.strip()
        if _BAD_TEXT.search(value):
            raise ValueError("brackets ( ) { } are not allowed here; use Advanced for them")
        if value.count('"') % 2:
            raise ValueError("unbalanced quotes")
        return value


class RuleDefinition(BaseModel):
    conditions: Conditions = Field(default_factory=Conditions)
    # Raw Gmail search terms added to the conditions (Advanced).
    extra_query: str = Field("", max_length=500)
    actions: list[Action] = Field(min_length=1)
    label_name: str = Field("", max_length=100)
    include_important: bool = False
    archive_mode: ArchiveMode = "bin"

    @model_validator(mode="after")
    def _check(self) -> "RuleDefinition":
        actions = list(dict.fromkeys(self.actions))
        if "keep" in actions and len(actions) > 1:
            raise ValueError("Keep (do nothing) can't be combined with other actions")
        limit = MAX_KEEP_SENDERS if actions == ["keep"] else MAX_SENDERS
        if len(self.conditions.senders) > limit:
            raise ValueError(f"A rule like this can name at most {limit} senders")
        if "trash" in actions and len(actions) > 1:
            raise ValueError("Move to Bin can't be combined with other actions")
        if "archive" in actions and len(actions) > 1:
            raise ValueError(
                "Archive can't be combined with other actions; choose what happens in Gmail after"
            )
        if "archive" not in actions:
            self.archive_mode = "bin"
        if "label" in actions or ("archive" in actions and self.archive_mode == "label"):
            self.label_name = self.label_name.strip()
            if not self.label_name:
                raise ValueError("Add a label needs the label's name")
            if _BAD_TEXT.search(self.label_name) or '"' in self.label_name:
                raise ValueError("label names can't contain brackets or quotes")
        else:
            self.label_name = ""
        self.actions = actions
        self.extra_query = self.extra_query.strip()
        if not condition_terms(self) and not self.conditions.ai_category:
            raise ValueError("Add at least one condition, so the rule can't match everything")
        return self


def _label_term(name: str) -> str:
    # Gmail's search writes spaces and slashes in label names as dashes.
    return "label:" + re.sub(r"[\s/]+", "-", name.strip())


def condition_terms(defn: RuleDefinition) -> list[str]:
    """The owner's conditions as Gmail search terms (without the safety terms)."""
    c = defn.conditions
    terms: list[str] = []
    if c.senders:
        terms.append(
            "from:" + (c.senders[0] if len(c.senders) == 1 else f"({' OR '.join(c.senders)})")
        )
    if c.subject:
        terms.append(f"subject:({c.subject})")
    if c.words:
        terms.append(f"({c.words})")
    if c.category:
        terms.append(f"category:{GMAIL_CATEGORY[c.category]}")
    if c.label:
        terms.append(_label_term(c.label))
    if c.older_than_days:
        terms.append(f"older_than:{c.older_than_days}d")
    if c.larger_than_mb:
        size = c.larger_than_mb
        terms.append(f"larger:{int(size)}M" if size == int(size) else f"larger:{int(size * 1024)}K")
    if c.has_attachment:
        terms.append("has:attachment")
    if c.unread is True:
        terms.append("is:unread")
    elif c.unread is False:
        terms.append("is:read")
    if defn.extra_query:
        terms.append(f"({defn.extra_query})")
    return terms


def build_query(defn: RuleDefinition) -> str:
    """The full Gmail search a run uses: conditions, safety terms, and only mail with work left.

    For label / mark read / remove from Inbox, mail that is already in that state is left out,
    so a run only counts (and touches) what it would change, and running twice changes nothing.
    """
    terms = condition_terms(defn)
    terms.append("-is:starred")
    if not defn.include_important:
        terms.append("-is:important")
    if "archive" in defn.actions:
        # Binned mail leaves the search by itself; labelled mail is left out here; mail archived
        # and kept is left out by the engine, which knows what is in the archive.
        if defn.archive_mode == "label":
            terms.append("-" + _label_term(defn.label_name))
    elif "trash" not in defn.actions:
        todo = []
        if "remove_inbox" in defn.actions:
            todo.append("in:inbox")
        if "mark_read" in defn.actions:
            todo.append("is:unread")
        if "label" in defn.actions:
            todo.append("-" + _label_term(defn.label_name))
        terms.append(todo[0] if len(todo) == 1 else f"({' OR '.join(todo)})")
    return " ".join(terms)


def definition_hash(defn: RuleDefinition) -> str:
    """Changes whenever anything that decides what the rule does changes (D-006: re-approve).

    archive_mode only counts for archiving rules, so rules approved before it existed keep their
    hash and their approval.
    """
    data = defn.model_dump(mode="json")
    if "archive" not in defn.actions:
        data.pop("archive_mode")
    if defn.conditions.ai_category is None:  # likewise for the AI category (phase 5)
        data["conditions"].pop("ai_category")
        data["conditions"].pop("ai_min_confidence")
    payload = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


TEMPLATES: dict[str, dict] = {
    "job-adverts": {
        "name": "Job adverts older than 14 days",
        "definition": {
            "conditions": {
                "senders": [
                    "seek.com.au",
                    "jobs-noreply@linkedin.com",
                    "jobalerts-noreply@linkedin.com",
                    "indeed.com",
                    "jora.com",
                ],
                "older_than_days": 14,
            },
            "actions": ["trash"],
        },
    },
    "old-promotions": {
        "name": "Promotions older than 30 days",
        "definition": {
            "conditions": {"category": "promotions", "older_than_days": 30},
            "actions": ["trash"],
        },
    },
    "archive-large": {
        "name": "Archive emails over 10 MB older than a year",
        "definition": {
            "conditions": {"larger_than_mb": 10, "older_than_days": 365},
            "actions": ["archive"],
            "archive_mode": "bin",
        },
    },
    "read-social": {
        "name": "Mark social notifications read",
        "definition": {
            "conditions": {"category": "social", "older_than_days": 3},
            "actions": ["mark_read", "remove_inbox"],
        },
    },
}


def keeps(defn: RuleDefinition) -> bool:
    """A Keep rule: it never acts, never runs, needs no approval (D-041)."""
    return defn.actions == ["keep"]
