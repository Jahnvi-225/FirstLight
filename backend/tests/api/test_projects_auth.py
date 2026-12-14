"""Phase 8 tests: multi-user, multi-project isolation and auth.

Covers the spec scenarios that don't require live infrastructure:
- register/login/me
- multiple projects per user with independent integrations
- cross-user isolation (read/write/delete/investigate)
- project-scoped investigation ownership enforcement
- credential non-disclosure
- integration delete API

Live connectivity probes are exercised separately (they need real
Prometheus/Loki endpoints); here we verify config isolation and that
unavailable integrations produce honest statuses.
"""

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient

from src.main import app
from src.persistence.db import dispose_db, init_db, override_engine_for_tests

client = TestClient(app)


@pytest.fixture(scope="module", autouse=True)
def _test_db(tmp_path_factory):
    db = tmp_path_factory.mktemp("authdb") / "auth_test.db"
    override_engine_for_tests(f"sqlite+aiosqlite:///{db}")
    asyncio.run(init_db())
    yield
    asyncio.run(dispose_db())


def _email(tag: str) -> str:
    return f"{tag}-{uuid.uuid4().hex[:8]}@test.dev"


def register(tag: str) -> dict:
    email = _email(tag)
    resp = client.post("/api/v1/auth/register", json={
        "email": email, "password": "password123", "confirm_password": "password123",
    })
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return {"token": body["access_token"], "user": body["user"], "email": email}


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def create_project(token: str, name: str, **extra) -> dict:
    resp = client.post("/api/v1/projects", headers=auth(token), json={
        "name": name, "environment": "development", **extra,
    })
    assert resp.status_code == 201, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
def test_register_login_me_flow():
    u = register("flow")
    assert u["user"]["email"] == u["email"]

    me = client.get("/api/v1/auth/me", headers=auth(u["token"]))
    assert me.status_code == 200
    assert me.json()["email"] == u["email"]

    # token persists across calls (stateless JWT)
    me2 = client.get("/api/v1/auth/me", headers=auth(u["token"]))
    assert me2.status_code == 200


def test_duplicate_email_rejected():
    u = register("dup")
    resp = client.post("/api/v1/auth/register", json={
        "email": u["email"], "password": "password123", "confirm_password": "password123",
    })
    assert resp.status_code == 409


def test_wrong_password_rejected():
    u = register("badpw")
    resp = client.post("/api/v1/auth/login", json={
        "email": u["email"], "password": "wrong-password",
    })
    assert resp.status_code == 401


def test_passwords_not_stored_or_returned():
    u = register("hash")
    me = client.get("/api/v1/auth/me", headers=auth(u["token"]))
    assert "password" not in me.text.lower()


def test_protected_routes_require_auth():
    assert client.get("/api/v1/projects").status_code == 401
    assert client.post("/api/v1/projects", json={"name": "x"}).status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401


# ---------------------------------------------------------------------------
# Projects CRUD + multiple projects
# ---------------------------------------------------------------------------
def test_user_can_create_multiple_projects():
    u = register("multi")
    p1 = create_project(u["token"], "Project One")
    p2 = create_project(u["token"], "Project Two", profile="shoppulse")
    p3 = create_project(u["token"], "Project Three", environment="production")

    listed = client.get("/api/v1/projects", headers=auth(u["token"]))
    assert listed.status_code == 200
    ids = {p["id"] for p in listed.json()}
    assert {p1["id"], p2["id"], p3["id"]} <= ids
    assert p2["profile"] == "shoppulse"
    assert p1["profile"] == "generic"


def test_project_update_and_delete():
    u = register("crud")
    p = create_project(u["token"], "To Edit")

    upd = client.patch(f"/api/v1/projects/{p['id']}", headers=auth(u["token"]),
                       json={"name": "Edited", "environment": "staging"})
    assert upd.status_code == 200
    assert upd.json()["name"] == "Edited"
    assert upd.json()["environment"] == "staging"

    assert client.delete(f"/api/v1/projects/{p['id']}", headers=auth(u["token"])).status_code == 204
    assert client.get(f"/api/v1/projects/{p['id']}", headers=auth(u["token"])).status_code == 404


# ---------------------------------------------------------------------------
# Integrations: independent config + credential non-disclosure
# ---------------------------------------------------------------------------
def test_integrations_are_project_specific():
    u = register("integ")
    p1 = create_project(u["token"], "Has Prometheus A")
    p2 = create_project(u["token"], "Has Prometheus B")

    for pid, url in ((p1["id"], "http://prom-a.internal:9090"),
                     (p2["id"], "http://prom-b.internal:9090")):
        r = client.put(f"/api/v1/projects/{pid}/integrations/prometheus",
                       headers=auth(u["token"]),
                       json={"endpoint_url": url, "auth_type": "none"})
        assert r.status_code == 200

    g1 = client.get(f"/api/v1/projects/{p1['id']}", headers=auth(u["token"])).json()
    g2 = client.get(f"/api/v1/projects/{p2['id']}", headers=auth(u["token"])).json()
    u1 = [i for i in g1["integrations"] if i["integration_type"] == "prometheus"][0]
    u2 = [i for i in g2["integrations"] if i["integration_type"] == "prometheus"][0]
    assert u1["endpoint_url"] == "http://prom-a.internal:9090"
    assert u2["endpoint_url"] == "http://prom-b.internal:9090"


def test_credentials_never_returned():
    u = register("creds")
    p = create_project(u["token"], "Secret Project")
    client.put(f"/api/v1/projects/{p['id']}/integrations/prometheus",
               headers=auth(u["token"]),
               json={"endpoint_url": "http://prom:9090", "auth_type": "bearer",
                     "credentials": {"token": "super-secret-token-123"}})

    resp = client.get(f"/api/v1/projects/{p['id']}", headers=auth(u["token"]))
    assert resp.status_code == 200
    assert "super-secret-token-123" not in resp.text
    assert "encrypted_credentials" not in resp.text
    assert "credentials" not in resp.text


def test_integration_delete():
    u = register("intdel")
    p = create_project(u["token"], "Del Integ")
    client.put(f"/api/v1/projects/{p['id']}/integrations/loki",
               headers=auth(u["token"]),
               json={"endpoint_url": "http://loki:3100", "auth_type": "none"})

    assert client.delete(
        f"/api/v1/projects/{p['id']}/integrations/loki",
        headers=auth(u["token"])).status_code == 204

    g = client.get(f"/api/v1/projects/{p['id']}", headers=auth(u["token"])).json()
    assert not any(i["integration_type"] == "loki" for i in g["integrations"])


def test_unavailable_integration_reports_status_not_crash():
    u = register("unavail")
    p = create_project(u["token"], "Dead Endpoint")
    client.put(f"/api/v1/projects/{p['id']}/integrations/prometheus",
               headers=auth(u["token"]),
               json={"endpoint_url": "http://127.0.0.1:1", "auth_type": "none"})

    resp = client.post(f"/api/v1/projects/{p['id']}/integrations/prometheus/test",
                       headers=auth(u["token"]), json={})
    assert resp.status_code == 200
    assert resp.json()["status"] in {"connection_failed", "invalid_url", "auth_failed"}


# ---------------------------------------------------------------------------
# Cross-user isolation
# ---------------------------------------------------------------------------
def test_users_cannot_access_each_others_projects():
    alice = register("alice")
    bob = register("bob")
    p = create_project(alice["token"], "Alice Secret Project")

    # read
    assert client.get(f"/api/v1/projects/{p['id']}", headers=auth(bob["token"])).status_code == 404
    # bob's list must not contain it
    bob_list = client.get("/api/v1/projects", headers=auth(bob["token"])).json()
    assert all(x["id"] != p["id"] for x in bob_list)
    # write
    assert client.patch(f"/api/v1/projects/{p['id']}", headers=auth(bob["token"]),
                        json={"name": "hijacked"}).status_code == 404
    # integrations
    assert client.put(f"/api/v1/projects/{p['id']}/integrations/prometheus",
                      headers=auth(bob["token"]),
                      json={"endpoint_url": "http://evil:9090"}).status_code == 404
    assert client.delete(f"/api/v1/projects/{p['id']}/integrations/prometheus",
                         headers=auth(bob["token"])).status_code == 404
    # delete
    assert client.delete(f"/api/v1/projects/{p['id']}", headers=auth(bob["token"])).status_code == 404
    # status probe
    assert client.get(f"/api/v1/projects/{p['id']}/status",
                      headers=auth(bob["token"])).status_code == 404
    # project still intact for alice
    assert client.get(f"/api/v1/projects/{p['id']}", headers=auth(alice["token"])).status_code == 200


# ---------------------------------------------------------------------------
# Project-scoped investigations
# ---------------------------------------------------------------------------
def test_project_scoped_investigation_queued_with_project_id():
    u = register("invproj")
    p = create_project(u["token"], "Investigated Project")

    resp = client.post("/api/v1/investigations", headers=auth(u["token"]), json={
        "incident_description": "something is broken in prod",
        "project_id": p["id"],
    })
    assert resp.status_code == 202, resp.text
    inv_id = resp.json()["investigation_id"]

    detail = client.get(f"/api/v1/investigations/{inv_id}", headers=auth(u["token"]))
    assert detail.status_code == 200
    assert detail.json()["project_id"] == p["id"]

    # list filter
    lst = client.get(f"/api/v1/investigations?project_id={p['id']}",
                     headers=auth(u["token"])).json()
    assert any(i["id"] == inv_id for i in lst["items"])


def test_cannot_investigate_another_users_project():
    alice = register("inv-alice")
    bob = register("inv-bob")
    p = create_project(alice["token"], "Alice Investigated")

    resp = client.post("/api/v1/investigations", headers=auth(bob["token"]), json={
        "incident_description": "trying to investigate alice's project",
        "project_id": p["id"],
    })
    assert resp.status_code == 404


def test_project_investigation_requires_auth():
    resp = client.post("/api/v1/investigations", json={
        "incident_description": "no auth project investigation",
        "project_id": "prj_doesnotexist",
    })
    assert resp.status_code == 401


def test_nonexistent_project_rejected():
    u = register("invghost")
    resp = client.post("/api/v1/investigations", headers=auth(u["token"]), json={
        "incident_description": "ghost project",
        "project_id": "prj_ghost0000000",
    })
    assert resp.status_code == 404


def test_concurrent_investigations_keep_project_isolation():
    """Two investigations on different projects must persist distinct
    project_ids - the queue stores them independently (execution-context
    isolation is covered by the signed-context-token design)."""
    u = register("concurrent")
    p1 = create_project(u["token"], "Concurrent A")
    p2 = create_project(u["token"], "Concurrent B")

    ids = []
    for pid in (p1["id"], p2["id"]):
        resp = client.post("/api/v1/investigations", headers=auth(u["token"]), json={
            "incident_description": f"incident for {pid}",
            "project_id": pid,
        })
        assert resp.status_code == 202
        ids.append(resp.json()["investigation_id"])

    for inv_id, expected in zip(ids, (p1["id"], p2["id"])):
        detail = client.get(f"/api/v1/investigations/{inv_id}",
                            headers=auth(u["token"])).json()
        assert detail["project_id"] == expected
