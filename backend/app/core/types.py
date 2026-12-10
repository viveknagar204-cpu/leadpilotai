from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB

# JSONB on PostgreSQL, plain JSON elsewhere (used by the SQLite test suite).
JSONType = JSON().with_variant(JSONB(), "postgresql")
