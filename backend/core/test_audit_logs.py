"""Tests for the Security & Administration Audit Trail API and audit hooks."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app import app
from backend.core.database import init_db, list_audit_events, record_audit_event
from backend.core.security import create_access_token


def _token(username: str, role: str, user_id: int = 1) -> str:
    return create_access_token(
        {
            "sub": username,
            "user_id": user_id,
            "role": role,
            "allowed_facilities": ["*"],
        }
    )


def test_audit_logs_rbac_enforced():
    init_db()
    client = TestClient(app)

    viewer_hdr = {"Authorization": f"Bearer {_token('viewer_test', 'viewer', 99)}"}
    op_hdr = {"Authorization": f"Bearer {_token('op_test', 'operator', 98)}"}
    admin_hdr = {"Authorization": f"Bearer {_token('admin', 'admin', 1)}"}

    assert client.get("/api/settings/audit-logs", headers=viewer_hdr).status_code == 403
    assert client.get("/api/settings/audit-logs", headers=op_hdr).status_code == 403

    r_ok = client.get("/api/settings/audit-logs", headers=admin_hdr)
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert "events" in body
    assert isinstance(body["events"], list)


def test_audit_logs_record_user_connection_and_auth_without_leaking_secrets():
    init_db()
    client = TestClient(app)
    admin_hdr = {"Authorization": f"Bearer {_token('admin', 'admin', 1)}"}

    secret_pw = "SuperSecret!Pass#987654"
    vault_secret = "VaultTopSecret!Token#112233"

    # 1. Failed login records auth failure without logging password
    r_bad = client.post(
        "/api/auth/login",
        json={"username": "nonexistent_audit_user", "password": secret_pw},
    )
    assert r_bad.status_code == 401

    # 2. Create, update, and delete a user
    r_create = client.post(
        "/api/auth/users",
        headers=admin_hdr,
        json={
            "username": "audit_demo_clerk",
            "password": secret_pw,
            "role": "operator",
            "allowed_facilities": ["ADMT"],
            "must_change_password": True,
        },
    )
    assert r_create.status_code == 200
    uid = r_create.json()["user"]["id"]

    r_upd = client.put(
        f"/api/auth/users/{uid}",
        headers=admin_hdr,
        json={
            "role": "viewer",
            "allowed_facilities": ["ADMT", "MKP"],
            "new_password": secret_pw + "2",
        },
    )
    assert r_upd.status_code == 200

    r_del = client.delete(f"/api/auth/users/{uid}", headers=admin_hdr)
    assert r_del.status_code == 200

    # 3. Update a connection with a secret — secret must NEVER appear in audit log
    r_conn = client.put(
        "/api/settings/connections/dhis2_online",
        headers=admin_hdr,
        json={
            "name": "DHIS2 Online",
            "base_url": "https://dhis2.example.org/dhis",
            "username": "sync_bot",
            "secret": vault_secret,
        },
    )
    assert r_conn.status_code == 200

    # 4. Query filtered audit trail via API
    r_all = client.get("/api/settings/audit-logs?limit=100", headers=admin_hdr)
    assert r_all.status_code == 200
    events = r_all.json()["events"]
    actions = {e["action"] for e in events}
    assert "login_failed" in actions
    assert "user_created" in actions
    assert "user_updated" in actions
    assert "user_deleted" in actions
    assert "connection_updated" in actions

    # Ensure raw secrets are strictly absent across all audit fields
    serialized = str(events)
    assert secret_pw not in serialized
    assert vault_secret not in serialized

    # Verify category filter
    r_users = client.get("/api/settings/audit-logs?category=users&limit=50", headers=admin_hdr)
    assert r_users.status_code == 200
    user_events = r_users.json()["events"]
    assert len(user_events) >= 3
    assert all(e["category"] == "users" for e in user_events)

    # Verify search filter
    r_search = client.get("/api/settings/audit-logs?search=dhis2_online&limit=50", headers=admin_hdr)
    assert r_search.status_code == 200
    assert any(e["target"] == "dhis2_online" for e in r_search.json()["events"])


def test_direct_record_and_list_audit_events():
    init_db()
    record_audit_event(
        actor="tester",
        role="admin",
        category="jobs",
        action="job_resumed",
        target="job-123",
        status="success",
        details="new_job_id=job-456",
    )
    rows = list_audit_events(category="jobs", search="job-456", limit=10)
    assert len(rows) >= 1
    assert rows[0]["action"] == "job_resumed"
    assert rows[0]["target"] == "job-123"
