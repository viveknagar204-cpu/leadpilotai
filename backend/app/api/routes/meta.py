from dataclasses import asdict

from fastapi import APIRouter, Depends

from app.api.deps import READ, Principal, require_roles
from app.countries.registry import COUNTRIES

router = APIRouter(tags=["meta"])


@router.get("/countries")
def countries(_: Principal = Depends(require_roles(*READ))):
    return [asdict(c) for c in COUNTRIES.values()]
