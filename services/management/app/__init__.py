import os
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

import click
from flask import Flask, abort, request, session
from werkzeug.security import generate_password_hash

from . import audit, db, directory


def create_app(config=None):
    app = Flask(__name__)
    prod = os.environ.get("FC_ENV") == "production"
    # One name for the directory service password. The Windows installer and older installs wrote
    # LDAP_PASSWORD; every AD code path now reads FC_LDAP_PASSWORD, so the old name is mapped once here
    # instead of two code paths disagreeing about which secret they use.
    if not os.environ.get("FC_LDAP_PASSWORD") and os.environ.get("LDAP_PASSWORD"):
        os.environ["FC_LDAP_PASSWORD"] = os.environ["LDAP_PASSWORD"]
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
        DATABASE_URL=os.environ.get("DATABASE_URL", "sqlite:///file_control.db"),
        ENROLL_TOKEN=os.environ.get("ENROLL_TOKEN", ""),
        AD_GROUP_PREFIX=os.environ.get("AD_GROUP_PREFIX", "FC-"),
        ENABLE_DIRECTORY_WRITES=os.environ.get("ENABLE_DIRECTORY_WRITES", "0") == "1",
        # Off by default: a fresh installation monitors only. Turning this on is one of four gates
        # the automatic response needs (see response.py: confirmation, allowlist, emergency stop),
        # so no single setting can start cutting sessions or disabling accounts on its own.
        ENABLE_REMOTE_COMMANDS=os.environ.get("ENABLE_REMOTE_COMMANDS", "0") == "1",
        STAFF_REQUESTS_ENABLED=os.environ.get("STAFF_REQUESTS_ENABLED", "0") == "1",
        # Console-approved deletes: off unless an administrator turns it on.
        ENABLE_APPROVED_DELETE=os.environ.get("ENABLE_APPROVED_DELETE", "0") == "1",
        MAX_CONTENT_LENGTH=1024 * 1024,
        SERVICE_ROLE=os.environ.get("SERVICE_ROLE", "all"),
        AGENT_HEALTH_URL=os.environ.get("AGENT_HEALTH_URL", ""),
        CONSOLE_ENVIRONMENT=os.environ.get("CONSOLE_ENVIRONMENT", "local"),
        PUBLIC_CONSOLE_URL=os.environ.get("PUBLIC_CONSOLE_URL", "http://localhost:8080"),
        ENROLLMENT_ENABLED=os.environ.get("ENROLLMENT_ENABLED", "0") == "1",
        UPLOAD_APPROVAL_ENABLED=os.environ.get("UPLOAD_APPROVAL_ENABLED", "0") == "1",
        UPLOAD_STORAGE_ROOT=os.environ.get("UPLOAD_STORAGE_ROOT", "/var/lib/fileguard/uploads"),
        # Requests per window for the three network-facing endpoints. Zero turns a limit off.
        RATE_LIMIT_LOGIN=int(os.environ.get("RATE_LIMIT_LOGIN", "20")),
        RATE_LIMIT_LOGIN_WINDOW=int(os.environ.get("RATE_LIMIT_LOGIN_WINDOW", "300")),
        RATE_LIMIT_ENROLL=int(os.environ.get("RATE_LIMIT_ENROLL", "20")),
        RATE_LIMIT_ENROLL_WINDOW=int(os.environ.get("RATE_LIMIT_ENROLL_WINDOW", "300")),
        RATE_LIMIT_SOPHOS=int(os.environ.get("RATE_LIMIT_SOPHOS", "600")),
        RATE_LIMIT_SOPHOS_WINDOW=int(os.environ.get("RATE_LIMIT_SOPHOS_WINDOW", "60")),
        RATE_LIMIT_CONSOLE_LOGIN=int(os.environ.get("RATE_LIMIT_CONSOLE_LOGIN", "0")),
        RATE_LIMIT_CONSOLE_LOGIN_WINDOW=int(os.environ.get("RATE_LIMIT_CONSOLE_LOGIN_WINDOW", "300")),
        TRUST_PROXY_HEADERS=os.environ.get("TRUST_PROXY_HEADERS", "0") == "1",
        TRUSTED_PROXIES=os.environ.get("TRUSTED_PROXIES", ""),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=prod,
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
    )
    if config:
        app.config.update(config)
    if app.config["UPLOAD_APPROVAL_ENABLED"]:
        app.config["MAX_CONTENT_LENGTH"] = 11 * 1024 * 1024
    if prod:
        if len(app.config["SECRET_KEY"]) < 32 or app.config["SECRET_KEY"].startswith("replace_"):
            raise RuntimeError("Set a random SECRET_KEY of at least 32 characters in production")
        if len(app.config["ENROLL_TOKEN"]) < 32:
            raise RuntimeError("Set a random ENROLL_TOKEN of at least 32 characters in production")

    db.init_app(app)
    app.extensions["directory"] = directory.from_env()
    if prod and app.config["ENABLE_DIRECTORY_WRITES"] and isinstance(app.extensions["directory"], directory.MockDirectory):
        raise RuntimeError("Live directory approvals require a configured LDAPS connection")

    from .shares import register_cli
    register_cli(app)

    from .agent_api import api
    from .console_api import console
    from .routes import bp
    from .sophos import sophos_bp
    role = app.config["SERVICE_ROLE"]
    if role not in ("all", "console", "agent"):
        raise RuntimeError("SERVICE_ROLE must be all, console, or agent")
    if role in ("all", "console"):
        app.register_blueprint(bp)
        app.register_blueprint(console)
        app.register_blueprint(sophos_bp)
    if role in ("all", "agent"):
        app.register_blueprint(api)
    from .routes import healthz
    app.add_url_rule("/healthz", "healthz", healthz)

    @app.before_request
    def secure_cookie():
        # A TLS-terminating proxy reports the original scheme in X-Forwarded-Proto. The cookie is
        # marked Secure whenever the request itself arrived over TLS, so a stack left on the testing
        # defaults, or an FC_ENV nobody set, cannot quietly issue a cookie a browser sends in clear.
        scheme = request.headers.get("X-Forwarded-Proto", request.scheme)
        app.config["SESSION_COOKIE_SECURE"] = bool(prod) or scheme.split(",")[0].strip().lower() == "https"

    @app.before_request
    def refuse_cross_site_mutations():
        """A mutation must come from the console's own pages.

        The CSRF token already stops a forged form from working. This refuses the request before any
        view runs, and it also covers the JSON endpoints where a browser will send a cross-site POST
        even though it will not let the attacker read the reply. Agent clients send neither header
        and are authenticated by their device key, so they are unaffected.
        """
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return None
        site = (request.headers.get("Sec-Fetch-Site") or "").strip().lower()
        origin = request.headers.get("Origin")
        if not site and origin is None:
            return None
        if site == "cross-site":
            abort(403, "Cross-site requests are refused")
        if origin is None:
            return None
        allowed = {request.host.lower()}
        public = app.config.get("PUBLIC_CONSOLE_URL") or ""
        if public:
            netloc = urlsplit(public).netloc
            if netloc:
                allowed.add(netloc.lower())
        if origin.strip().lower() in ("", "null") or urlsplit(origin).netloc.lower() not in allowed:
            abort(403, "Cross-site requests are refused")
        return None

    @app.before_request
    def csrf_protect():
        # Agents use API keys, everything else that changes data needs the CSRF token.
        # The Sophos feed authenticates with its own shared token instead of a session and CSRF pair.
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and not request.path.startswith(
            ("/api/agent/", "/api/sophos/")
        ):
            sent, expected = request.headers.get("X-CSRF-Token") or request.form.get("csrf", ""), session.get("csrf", "")
            if not expected or not secrets.compare_digest(sent.encode(), expected.encode()):
                abort(400, "Bad CSRF token")

    @app.context_processor
    def inject():
        session.setdefault("csrf", secrets.token_hex(16))
        lang = session.get("lang", "ar")
        ctx = {"csrf": session["csrf"], "lang": lang,
               "remote_commands_enabled": app.config["ENABLE_REMOTE_COMMANDS"],
               "directory_writes_enabled": app.config["ENABLE_DIRECTORY_WRITES"]}
        if session.get("admin"):
            from . import services
            ctx.update(pending=services.pending_count(), device_count=services.device_count())
        return ctx

    @app.after_request
    def security_headers(resp):
        if request.path.startswith("/api/console/"):
            resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Content-Security-Policy"] = "default-src 'self'; font-src 'self' data:; style-src 'self' 'unsafe-inline'; img-src 'self' data:; script-src 'self'; frame-ancestors 'none'"
        return resp

    @app.cli.command("init-db")
    def init_db_cmd():
        """Create the tables (safe to run many times)."""
        db.init_schema()
        click.echo("database ready")

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin_cmd(username, password):
        """Create or reset an admin: flask --app app create-admin alice"""
        if len(password) < 12:
            raise click.ClickException("Use at least 12 characters")
        if not 1 <= len(username) <= 64:
            raise click.ClickException("Username must have 1–64 characters")
        with db.transaction():
            db.q("DELETE FROM admins WHERE username=?", (username,))
            db.q(
                "INSERT INTO admins (username, password_hash, created_at, role, active) "
                "VALUES (?,?,?,'admin',1)",
                (username, generate_password_hash(password), audit.now()),
            )
        audit.log("cli", "admin.create", username)
        click.echo("admin saved")

    return app

