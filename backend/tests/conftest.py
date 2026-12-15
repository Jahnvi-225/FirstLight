"""Shared pytest fixtures.

Legacy connector routers (metrics/logs/shoppulse/github) are admin-gated in
production. Connector tests exercise connector behavior, not authz, so we
override require_admin with a synthetic admin user for the whole suite.
Endpoints using get_current_user/get_optional_user directly (projects,
investigations, auth) still enforce real tokens.
"""

import pytest

from src.api.deps import require_admin
from src.main import app
from src.persistence.models import User


@pytest.fixture(autouse=True)
def _admin_override():
    fake_admin = User(id=0, email="jahnvi.mechlin11@gmail.com", password_hash="")
    app.dependency_overrides[require_admin] = lambda: fake_admin
    yield
    app.dependency_overrides.pop(require_admin, None)
