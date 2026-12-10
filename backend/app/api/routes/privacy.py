from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import ADMIN, Principal, client_ip, require_roles
from app.core.db import get_db
from app.services.privacy import erase_contact

router = APIRouter(tags=["privacy"])


class EraseIn(BaseModel):
    value: str = Field(min_length=3, max_length=320, description="Email address or E.164 phone number")
    keep_suppression: bool = True


@router.post("/privacy/erase")
def erase(body: EraseIn, request: Request, p: Principal = Depends(require_roles(*ADMIN)), db: Session = Depends(get_db)):
    return erase_contact(db, p.org_id, body.value, p.user.id, body.keep_suppression)
