"""CSV exports hand a spreadsheet text, never a formula."""

import csv
import io

from app import audit, db

FORMULA = "=cmd|' /C calc'!A0"


def sign_in(client):
    token = client.get("/api/console/session").json["csrf"]
    client.post(
        "/api/console/login",
        json={"username": "admin", "password": "TestPassword123!"},
        headers={"X-CSRF-Token": token},
    )
    return client.get("/api/console/session").json["csrf"]


def rows_of(response):
    return list(csv.reader(io.StringIO(response.get_data(as_text=True))))


def test_the_audit_export_neutralises_a_formula_in_a_recorded_field(app, client):
    with app.app_context():
        audit.log(FORMULA, "console.login", "+1+1", "success")
    sign_in(client)
    response = client.get("/api/console/audit/export")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "'" + FORMULA in body
    assert "'+1+1" in body
    for row in rows_of(response)[1:]:
        for value in row:
            assert not value.startswith(("=", "+", "@")), value


def test_the_file_activity_export_neutralises_a_formula_in_a_file_name(app, client):
    with app.app_context():
        db.q(
            "INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)",
            (audit.now(), "-3+3", "LAB01", "write", FORMULA + ".xlsx", "observed"),
        )
    sign_in(client)
    response = client.get("/api/console/events/export")
    assert response.status_code == 200
    rows = rows_of(response)
    header = rows[0]
    values = rows[1]
    row = dict(zip(header, values, strict=True))
    assert row["file"] == "'" + FORMULA + ".xlsx"
    assert row["win_user"] == "'-3+3"
    assert row["device"] == "LAB01"


def test_ordinary_text_is_exported_unchanged(app, client):
    with app.app_context():
        db.q(
            "INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)",
            (audit.now(), "nurse.ahmed", "LAB01", "read", r"\\LAB01\Pharmacy\report.docx", "observed"),
        )
    sign_in(client)
    rows = rows_of(client.get("/api/console/events/export"))
    row = dict(zip(rows[0], rows[1], strict=True))
    assert row["win_user"] == "nurse.ahmed"
    assert row["file"] == r"\\LAB01\Pharmacy\report.docx"
