"""API: wiring, roles and audit."""
from sqlalchemy import select

from app.models import AuditLog
from tests.conftest import make_user

ENTITY = {"code": "ACME", "name": "Acme Ltd", "framework": "ind_as"}


def test_health_reports_database_ok(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_writing_requires_a_known_user(client):
    assert client.post("/api/entities", json=ENTITY).status_code == 401
    assert client.post("/api/entities", json=ENTITY, headers={"X-User-Id": "999999"}).status_code == 401


def test_read_only_users_cannot_write_but_can_read(client, db):
    viewer = make_user(db, "read_only")
    db.commit()  # a failed request rolls back, so save the user first (as a real database would have)
    headers = {"X-User-Id": str(viewer.id)}
    assert client.post("/api/entities", json=ENTITY, headers=headers).status_code == 403
    assert client.get("/api/entities", headers=headers).status_code == 200


def test_preparer_creates_entity_with_defaults_and_it_is_audited(client, db, preparer):
    headers = {"X-User-Id": str(preparer.id)}
    response = client.post("/api/entities", json=ENTITY, headers=headers)
    assert response.status_code == 201
    body = response.json()
    assert body["tax_regime"] == "normal"
    assert body["depreciation_convention"] == "exact_days"
    assert body["financial_year_start_month"] == 4
    assert body["caro_status"] == "not_assessed"
    audit = db.scalars(select(AuditLog).where(AuditLog.table_name == "entity", AuditLog.row_id == str(body["id"]))).one()
    assert audit.user_id == preparer.id and audit.action == "INSERT"


def test_duplicate_entity_code_is_a_clear_409(client, preparer):
    headers = {"X-User-Id": str(preparer.id)}
    assert client.post("/api/entities", json=ENTITY, headers=headers).status_code == 201
    assert client.post("/api/entities", json=ENTITY, headers=headers).status_code == 409


def test_invalid_framework_is_rejected(client, preparer):
    bad = {**ENTITY, "framework": "gaap"}
    assert client.post("/api/entities", json=bad, headers={"X-User-Id": str(preparer.id)}).status_code == 422
