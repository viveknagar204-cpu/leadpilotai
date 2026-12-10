import re
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import ADMIN, Principal, auth_rate_limit, client_ip, get_principal, require_client_header, require_roles
from app.api.schemas import LoginIn, MeOut, RegisterIn, TeamUserIn, TokenOut, UserOut
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import (create_access_token, hash_password, hash_refresh_token,
                               new_refresh_token, verify_password)
from app.models import Organization, RefreshToken, User
from app.services.audit import write_audit

router = APIRouter(tags=["auth"])
COOKIE = "lp_refresh"
_DUMMY_HASH = hash_password("dummy-password-for-timing")


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _issue(db: Session, response: Response, user: User, family_id: uuid.UUID | None = None) -> TokenOut:
    s = get_settings()
    raw, hashed = new_refresh_token()
    db.add(RefreshToken(user_id=user.id, family_id=family_id or uuid.uuid4(), token_hash=hashed,
                        expires_at=datetime.now(timezone.utc) + timedelta(days=s.refresh_token_days)))
    db.commit()
    response.set_cookie(COOKIE, raw, max_age=s.refresh_token_days * 86400, httponly=True,
                        secure=s.cookie_secure, samesite="strict", path="/api/v1/auth")
    return TokenOut(access_token=create_access_token(user.id, user.org_id, user.role),
                    expires_in=s.access_token_minutes * 60)


@router.post("/auth/register", response_model=TokenOut, status_code=201,
             dependencies=[Depends(auth_rate_limit)])
def register(body: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)):
    if not get_settings().allow_open_registration:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Registration is disabled.")
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists.")
    slug = re.sub(r"[^a-z0-9]+", "-", body.organization_name.lower()).strip("-")[:60] or "org"
    org = Organization(name=body.organization_name.strip(), slug=f"{slug}-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    user = User(org_id=org.id, email=email, password_hash=hash_password(body.password),
                full_name=body.full_name.strip(), role="owner")
    db.add(user)
    db.flush()
    write_audit(db, org_id=org.id, user_id=user.id, action="auth.register", entity_type="user",
                entity_id=user.id, ip=client_ip(request))
    return _issue(db, response, user)


@router.post("/auth/login", response_model=TokenOut, dependencies=[Depends(auth_rate_limit)])
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok or not user.is_active or user.deleted_at is not None:
        write_audit(db, org_id=user.org_id if user else None, user_id=user.id if user else None,
                    action="auth.login_failed", entity_type="user", ip=client_ip(request))
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password.")
    write_audit(db, org_id=user.org_id, user_id=user.id, action="auth.login", entity_type="user",
                entity_id=user.id, ip=client_ip(request))
    return _issue(db, response, user)


@router.post("/auth/refresh", response_model=TokenOut, dependencies=[Depends(auth_rate_limit), Depends(require_client_header)])
def refresh(response: Response, db: Session = Depends(get_db), lp_refresh: str | None = Cookie(default=None)):
    invalid = HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired. Sign in again.")
    if not lp_refresh:
        raise invalid
    tok = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(lp_refresh)))
    if not tok:
        raise invalid
    now = datetime.now(timezone.utc)
    if tok.revoked_at is not None:
        # A rotated token was presented again: treat as theft, kill the whole family.
        db.execute(update(RefreshToken).where(RefreshToken.family_id == tok.family_id,
                                              RefreshToken.revoked_at.is_(None)).values(revoked_at=now))
        db.commit()
        raise invalid
    if _aware(tok.expires_at) <= now:
        raise invalid
    user = db.get(User, tok.user_id)
    if not user or not user.is_active or user.deleted_at is not None:
        raise invalid
    tok.revoked_at = now
    return _issue(db, response, user, family_id=tok.family_id)


@router.post("/auth/logout", status_code=204, dependencies=[Depends(require_client_header)])
def logout(response: Response, db: Session = Depends(get_db), lp_refresh: str | None = Cookie(default=None)):
    if lp_refresh:
        tok = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(lp_refresh)))
        if tok:
            db.execute(update(RefreshToken).where(RefreshToken.family_id == tok.family_id,
                                                  RefreshToken.revoked_at.is_(None))
                       .values(revoked_at=datetime.now(timezone.utc)))
            db.commit()
    response.delete_cookie(COOKIE, path="/api/v1/auth")


@router.get("/auth/me", response_model=MeOut)
def me(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    org = db.get(Organization, p.org_id)
    return MeOut(id=p.user.id, email=p.user.email, full_name=p.user.full_name, role=p.user.role,
                 org_id=p.org_id, is_active=p.user.is_active, organization_name=org.name)


@router.get("/team/users", response_model=list[UserOut])
def list_users(p: Principal = Depends(require_roles(*ADMIN)), db: Session = Depends(get_db)):
    return db.scalars(select(User).where(User.org_id == p.org_id, User.deleted_at.is_(None))
                      .order_by(User.created_at)).all()


@router.post("/team/users", response_model=UserOut, status_code=201)
def create_user(body: TeamUserIn, request: Request, p: Principal = Depends(require_roles(*ADMIN)),
                db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists.")
    if body.role == "admin" and p.role != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the owner can create admins.")
    user = User(org_id=p.org_id, email=email, password_hash=hash_password(body.password),
                full_name=body.full_name.strip(), role=body.role)
    db.add(user)
    db.flush()
    write_audit(db, org_id=p.org_id, user_id=p.user.id, action="team.user_created", entity_type="user",
                entity_id=user.id, changes={"role": body.role}, ip=client_ip(request))
    db.commit()
    return user
