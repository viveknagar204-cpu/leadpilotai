import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import decode_access_token
from app.models import User

bearer = HTTPBearer(auto_error=False)


@dataclass
class Principal:
    user: User
    org_id: uuid.UUID
    role: str


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def get_principal(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                  db: Session = Depends(get_db)) -> Principal:
    unauth = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated.",
                           headers={"WWW-Authenticate": "Bearer"})
    if creds is None:
        raise unauth
    try:
        payload = decode_access_token(creds.credentials)
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauth
    user = db.get(User, user_id)
    # Role and org come from the database, never from the token alone.
    if not user or not user.is_active or user.deleted_at is not None:
        raise unauth
    return Principal(user=user, org_id=user.org_id, role=user.role)


def require_roles(*roles: str):
    def dep(p: Principal = Depends(get_principal)) -> Principal:
        if p.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do this.")
        return p
    return dep


READ = ("owner", "admin", "manager", "sales", "viewer")
WRITE = ("owner", "admin", "manager", "sales")
MANAGE = ("owner", "admin", "manager")
ADMIN = ("owner", "admin")

_hits: dict[str, deque] = defaultdict(deque)


def reset_rate_limits() -> None:
    _hits.clear()


_redis = None


def _redis_client():
    global _redis
    if _redis is None:
        import redis
        _redis = redis.Redis.from_url(get_settings().redis_url, socket_timeout=0.5)
    return _redis


def _redis_limited(key: str, limit: int) -> bool | None:
    """True = over limit, False = ok, None = Redis unavailable (caller falls back to the in-process limiter)."""
    try:
        r = _redis_client()
        k = f"rl:{key}"
        n = r.incr(k)
        if n == 1:
            r.expire(k, 60)
        return n > limit
    except Exception:
        return None


def require_client_header(request: Request) -> None:
    """Defence in depth for cookie-authenticated endpoints: browsers cannot add this header cross-site."""
    if request.headers.get("X-LeadPilot-Client") != "web":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing client header.")


def auth_rate_limit(request: Request) -> None:
    s = get_settings()
    if not s.rate_limit_enabled:
        return
    key = f"{client_ip(request)}:{request.url.path}"
    if s.rate_limit_backend == "redis":
        over = _redis_limited(key, s.auth_rate_limit_per_minute)
        if over is True:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again in a minute.", headers={"Retry-After": "60"})
        if over is False:
            return
    now, window = time.monotonic(), 60
    q = _hits[key]
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= s.auth_rate_limit_per_minute:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again in a minute.",
                            headers={"Retry-After": "60"})
    q.append(now)
