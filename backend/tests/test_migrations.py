import os
import subprocess
import sys
import tempfile

from sqlalchemy import create_engine, inspect

from app.core.db import Base
from app import models  # noqa: F401


def test_alembic_head_matches_models():
    """The migration must create exactly the tables the models declare."""
    with tempfile.TemporaryDirectory() as d:
        url = f"sqlite:///{d}/m.db"
        env = {**os.environ, "DATABASE_URL": url}
        out = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], capture_output=True,
                             text=True, env=env, cwd=os.path.dirname(os.path.dirname(__file__)))
        assert out.returncode == 0, out.stderr
        insp = inspect(create_engine(url))
        tables = set(insp.get_table_names()) - {"alembic_version"}
        assert tables == set(Base.metadata.tables)
        idx = {i["name"] for i in insp.get_indexes("businesses")}
        assert "uq_business_org_domain" in idx
