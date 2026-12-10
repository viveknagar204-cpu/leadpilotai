import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RegisterIn(BaseModel):
    organization_name: str = Field(min_length=2, max_length=200)
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserOut(ORM):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    org_id: uuid.UUID
    is_active: bool


class MeOut(UserOut):
    organization_name: str


class TeamUserIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    role: Literal["admin", "manager", "sales", "viewer"]
    password: str = Field(min_length=10, max_length=200)


class LocationOut(ORM):
    id: uuid.UUID
    address_line: str | None
    city: str | None
    state: str | None
    postal_code: str | None
    country_code: str
    is_primary: bool


class ContactOut(ORM):
    id: uuid.UUID
    kind: str
    value: str
    verification_status: str


class SourceOut(ORM):
    id: uuid.UUID
    source_type: str
    source_name: str
    source_url: str | None
    reliability: str
    collected_at: datetime


class LeadSummary(BaseModel):
    id: uuid.UUID
    name: str
    industry: str | None
    website: str | None
    city: str | None
    state: str | None
    country_code: str | None
    phone: str | None
    email: str | None
    verification_status: str
    website_status: str
    stage: str
    first_discovered_at: datetime
    source_count: int
    lead_score: int | None = None
    score_band: str | None = None


class LeadDetail(LeadSummary):
    description: str | None
    domain: str | None
    social_profiles: dict[str, Any]
    locations: list[LocationOut]
    contacts: list[ContactOut]
    sources: list[SourceOut]
    owner_id: uuid.UUID | None


class Page(BaseModel):
    items: list[Any]
    total: int
    page: int
    page_size: int


class LeadPatch(BaseModel):
    stage: str | None = None
    industry: str | None = Field(default=None, max_length=120)
    description: str | None = None
    owner_id: uuid.UUID | None = None


class ImportIssue(BaseModel):
    row: int
    level: str
    message: str


class ImportOut(BaseModel):
    batch_id: uuid.UUID
    total_rows: int
    created: int
    merged: int
    failed: int
    issues: list[ImportIssue]


Channel = Literal["email", "whatsapp", "sms", "phone", "linkedin"]


class SuppressionIn(BaseModel):
    channel: Channel | Literal["all"]
    value: str = Field(min_length=3, max_length=320)
    reason: Literal["opt_out", "complaint", "bounce", "legal", "manual"] = "opt_out"
    note: str | None = None


class SuppressionOut(ORM):
    id: uuid.UUID
    channel: str
    value: str
    reason: str
    note: str | None
    created_at: datetime


class ConsentIn(BaseModel):
    channel: Channel
    value: str = Field(min_length=3, max_length=320)
    status: Literal["granted", "withdrawn"]
    basis: Literal["express", "implied_existing_relationship", "inquiry", "conspicuous_publication", "other"] = "express"
    evidence: dict[str, Any] = Field(default_factory=dict)
    business_id: uuid.UUID | None = None
    expires_at: datetime | None = None
    retention_until: datetime | None = None


class ConsentOut(ORM):
    id: uuid.UUID
    channel: str
    value: str
    status: str
    basis: str
    evidence: dict[str, Any]
    business_id: uuid.UUID | None
    granted_at: datetime
    expires_at: datetime | None
    retention_until: datetime | None


class EligibilityIn(BaseModel):
    channel: Channel
    value: str
    country_code: str | None = None


class EligibilityOut(BaseModel):
    eligible: bool
    reasons: list[str]
