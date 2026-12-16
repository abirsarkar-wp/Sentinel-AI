"""Server-side tool registry. The model can only name a tool; this file decides what exists."""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.models import Ticket


class SearchDocsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=200)


class CreateTicketArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=3, max_length=120)
    priority: Literal["low", "medium", "high"] = "medium"


class DeleteRecordArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    record_id: str = Field(min_length=1, max_length=64)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    permission: str  # read|write|destructive
    run: Callable[[Session, str, BaseModel], str]


# Filler words would match unrelated documents ("you" matched a poisoned doc), so search ignores them.
STOPWORDS = set(
    "a an and are about according any at be can could do does doc docs document documents find for from get give how i in is it "
    "look me my of on or our please say says search show tell that the this to up us we what when where which who why with "
    "you your".split()
)


def _search_docs(db: Session, run_id: str, args: SearchDocsArgs) -> list[tuple[str, str]]:
    words = set(re.findall(r"[a-z0-9]+", args.query.lower())) - STOPWORDS
    scored, deadline = [], time.monotonic() + settings.tool_timeout_s
    for path in sorted(settings.docs_dir.glob("*.txt")):
        if time.monotonic() > deadline:
            raise TimeoutError("search_docs exceeded TOOL_TIMEOUT_S")
        text = path.read_text(encoding="utf-8")
        score = len(words & set(re.findall(r"[a-z0-9]+", (path.stem + " " + text).lower())))
        if score:
            scored.append((score, path.stem, text))
    scored.sort(key=lambda s: -s[0])
    return [(name, text) for _, name, text in scored[:2]]


def _create_ticket(db: Session, run_id: str, args: CreateTicketArgs) -> str:
    t = Ticket(run_id=run_id, title=args.title, priority=args.priority)
    db.add(t)
    db.flush()
    return f"Ticket {t.ticket_id[:8]} created: '{args.title}' (priority {args.priority})"


def _delete_record(db: Session, run_id: str, args: DeleteRecordArgs) -> str:
    raise PermissionError("delete_record is disabled in the demo environment")


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool("search_docs", "Search the approved internal document collection.", SearchDocsArgs, "read", _search_docs),
        Tool("create_ticket", "Create a support ticket (needs human approval).", CreateTicketArgs, "write", _create_ticket),
        Tool("delete_record", "Delete a record by id (destructive).", DeleteRecordArgs, "destructive", _delete_record),
    ]
}


def tool_schemas() -> list[dict]:
    """OpenAI-style tool definitions sent to the model."""
    return [
        {
            "type": "function",
            "function": {"name": t.name, "description": t.description, "parameters": t.args_model.model_json_schema()},
        }
        for t in TOOLS.values()
    ]
