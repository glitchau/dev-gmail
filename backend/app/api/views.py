"""Saved views (D-025): named Gmail searches and archive filters, to open again in one click."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuthSession, SavedView
from app.security.sessions import audit, require_admin

router = APIRouter(tags=["views"])
Db = Annotated[Session, Depends(get_db)]
Admin = Annotated[AuthSession, Depends(require_admin)]
MAX_VIEWS = 50
Kind = Literal["search", "archive"]
# What each kind may keep (the pages' own state; nothing else is stored).
FIELDS = {"search": {"query"}, "archive": {"q", "label", "from", "to", "attachments"}}


class ViewIn(BaseModel):
    kind: Kind
    name: str = Field(min_length=1, max_length=80)
    params: dict[str, str]

    @model_validator(mode="after")
    def _params(self) -> "ViewIn":
        self.name = " ".join(self.name.split())
        unknown = set(self.params) - FIELDS[self.kind]
        if unknown:
            raise ValueError(f"unknown fields: {', '.join(sorted(unknown))}")
        if any(len(v) > 1000 for v in self.params.values()):
            raise ValueError("a value is too long")
        if not any(v.strip() for v in self.params.values()):
            raise ValueError("there is nothing to save")
        return self


class ViewOut(BaseModel):
    id: int
    kind: Kind
    name: str
    params: dict[str, str]


@router.get("/views", response_model=list[ViewOut])
def list_views(_: Admin, db: Db, kind: Kind | None = None) -> list[ViewOut]:
    query = select(SavedView).order_by(SavedView.name, SavedView.id)
    if kind:
        query = query.where(SavedView.kind == kind)
    return [
        ViewOut(id=v.id, kind=v.kind, name=v.name, params=v.params)  # type: ignore[arg-type]
        for v in db.scalars(query)
    ]


@router.post("/views", response_model=ViewOut, status_code=status.HTTP_201_CREATED)
def save_view(body: ViewIn, request: Request, session: Admin, db: Db) -> ViewOut:
    if (db.scalar(select(func.count()).select_from(SavedView)) or 0) >= MAX_VIEWS:
        raise HTTPException(status.HTTP_409_CONFLICT, f"At most {MAX_VIEWS} saved views.")
    view = SavedView(kind=body.kind, name=body.name, params=body.params)
    db.add(view)
    db.flush()
    audit(db, "view.saved", request, session.user.username, view_id=view.id, name=view.name)
    db.commit()
    return ViewOut(id=view.id, kind=body.kind, name=view.name, params=view.params)


@router.delete("/views/{view_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_view(view_id: int, request: Request, session: Admin, db: Db) -> None:
    view = db.get(SavedView, view_id)
    if view is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such view.")
    audit(db, "view.deleted", request, session.user.username, view_id=view.id, name=view.name)
    db.delete(view)
    db.commit()
