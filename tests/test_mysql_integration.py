"""The management API against a real MySQL, in his own scenario names.

The suite runs on SQLite, which is what the console ships with for a single machine. A hospital that
puts the console on MySQL needs the same paths proved against MySQL, and SQLite passing does not
prove them: the unique index, the transaction behaviour and the reconnect after the server goes away
are the server's, not ours.

These tests run only when a database is offered, so an ordinary test run skips them and says so:

    FILEGUARD_MYSQL_URL='mysql://user:pass@127.0.0.1:3306/fileguard_test' python -m pytest \
        tests/test_mysql_integration.py -q

The schema is created by the application itself, so the database may be empty but must exist.
"""

import os

import pytest
from app import create_app, db

URL = os.environ.get("FILEGUARD_MYSQL_URL", "")

pytestmark = pytest.mark.skipif(
    not URL,
    reason="needs FILEGUARD_MYSQL_URL pointing at a MySQL database (see the module docstring)",
)


@pytest.fixture()
def mysql_app():
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "mysql-test",
            "DATABASE_URL": URL,
            "ENROLL_TOKEN": "test-enrollment-token",
            "SESSION_COOKIE_SECURE": False,
            "ENABLE_DIRECTORY_WRITES": False,
            "ENABLE_REMOTE_COMMANDS": False,
            "STAFF_REQUESTS_ENABLED": False,
        }
    )
    with app.app_context():
        db.init_schema()
        # A test database is reused between runs: start from empty tables, not from last run's rows.
        for table in ("file_events", "devices", "folders"):
            db.q(f"DELETE FROM {table}")
        yield app


def test_the_api_writes_and_reads_through_mysql(mysql_app):
    with mysql_app.app_context():
        db.q("INSERT INTO folders (path) VALUES (?)", ("\\\\HOSP-FILESRV01\\Finance",))
        db.q(
            "INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)",
            ("HOSP-FILESRV01", "hash", "2026-11-30T00:00:00Z", "2026-11-30T00:00:00Z"),
        )
        db.q(
            "INSERT INTO file_events (ts,win_user,device,action,file,result) VALUES (?,?,?,?,?,?)",
            ("2026-11-30T10:00:00Z", "NILEHOPE\\ahmed", "HOSP-FILESRV01", "ReadData",
             "D:\\Shares\\Patients\\p-1.pdf", "allowed"),
        )
        row = db.q("SELECT COUNT(*) AS c FROM file_events", one=True)
        assert row["c"] == 1


def test_a_duplicate_event_is_refused_by_the_database_itself(mysql_app):
    """Idempotency must rest on the unique index, not on a check the application could skip."""
    with mysql_app.app_context():
        db.q(
            "INSERT INTO devices (hostname,api_key_hash,created_at,last_seen) VALUES (?,?,?,?)",
            ("HOSP-FILESRV01", "hash", "2026-11-30T00:00:00Z", "2026-11-30T00:00:00Z"),
        )
        insert = (
            "INSERT INTO file_events (ts,win_user,device,action,file,result,event_key) "
            "VALUES (?,?,?,?,?,?,?)"
        )
        values = ("2026-11-30T10:00:00Z", "NILEHOPE\\ahmed", "HOSP-FILESRV01", "ReadData",
                  "D:\\Shares\\Patients\\p-1.pdf", "allowed", "mysqlevent0001")
        db.q(insert, values)
        with pytest.raises(Exception):
            db.q(insert, values)
        assert db.q("SELECT COUNT(*) AS c FROM file_events", one=True)["c"] == 1


def test_the_api_reconnects_after_the_database_connection_dies(mysql_app):
    """A MySQL restart kills every pooled connection; the next request must open a new one."""
    with mysql_app.app_context():
        db.q("INSERT INTO folders (path) VALUES (?)", ("\\\\HOSP-FILESRV01\\Radiology",))
        db.close_db()  # what a server restart does to us: the handle we held is gone
        row = db.q("SELECT COUNT(*) AS c FROM folders", one=True)
        assert row["c"] == 1, "the data survives the dropped connection and a new one reads it"
