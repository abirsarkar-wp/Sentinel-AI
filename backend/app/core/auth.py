import hmac
import time
from collections import defaultdict, deque
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException

from app.core.config import settings


@dataclass(frozen=True)
class User:
    id: str
    role: str  # "user" | "reviewer"


def current_user(x_api_key: str = Header(default="")) -> User:
    for key, (uid, role) in settings.users.items():
        if hmac.compare_digest(key.encode(), x_api_key.encode()):
            _rate_limit(uid)
            return User(uid, role)
    raise HTTPException(401, "Missing or invalid X-API-Key")


def reviewer(user: User = Depends(current_user)) -> User:
    if user.role != "reviewer":
        raise HTTPException(403, "Reviewer role required")
    return user


# shortcut: in-memory, per process; move to Redis if you run more than one worker.
_hits: dict[str, deque] = defaultdict(deque)


def _rate_limit(uid: str) -> None:
    now = time.monotonic()
    q = _hits[uid]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= settings.rate_limit_per_min:
        raise HTTPException(429, "Rate limit exceeded")
    q.append(now)
