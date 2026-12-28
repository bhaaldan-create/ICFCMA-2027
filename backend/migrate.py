from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


def ensure_schema(engine: Engine) -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    statements = []
    if "mcp_clients" in tables:
        columns = {col["name"] for col in inspector.get_columns("mcp_clients")}
        if "redirect_uris" not in columns:
            statements.append("ALTER TABLE mcp_clients ADD COLUMN redirect_uris TEXT DEFAULT ''")
        if "token_endpoint_auth_method" not in columns:
            statements.append(
                "ALTER TABLE mcp_clients ADD COLUMN token_endpoint_auth_method VARCHAR(40) DEFAULT 'client_secret_post'"
            )
    if statements:
        with engine.begin() as conn:
            for statement in statements:
                conn.execute(text(statement))
    _ensure_correspondence_outbox_fk(engine)
    _ensure_committee_columns(engine)
    _ensure_publisher_columns(engine)
    _ensure_gmail_sync_columns(engine)
    _ensure_outbox_columns(engine)


def _ensure_correspondence_outbox_fk(engine: Engine) -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "correspondence" not in tables or "email_outbox" not in tables:
        return
    foreign_keys = inspector.get_foreign_keys("correspondence")
    if any(
        fk.get("referred_table") == "email_outbox" and "email_outbox_id" in (fk.get("constrained_columns") or [])
        for fk in foreign_keys
    ):
        return
    with engine.connect() as conn:
        conn = conn.execution_options(isolation_level="AUTOCOMMIT")
        conn.execute(text("PRAGMA foreign_keys=OFF"))
        conn.execute(
            text(
                """
                CREATE TABLE correspondence_new (
                    id INTEGER PRIMARY KEY,
                    submission_id INTEGER,
                    kind VARCHAR(40) NOT NULL,
                    to_address VARCHAR(255) NOT NULL,
                    subject VARCHAR(255) NOT NULL,
                    body TEXT NOT NULL,
                    status VARCHAR(40) NOT NULL,
                    email_outbox_id INTEGER,
                    created_at DATETIME NOT NULL,
                    FOREIGN KEY(submission_id) REFERENCES submissions(id),
                    FOREIGN KEY(email_outbox_id) REFERENCES email_outbox(id)
                )
                """
            )
        )
        conn.execute(
            text(
                """
                UPDATE correspondence
                SET email_outbox_id = NULL
                WHERE email_outbox_id IS NOT NULL
                  AND email_outbox_id NOT IN (SELECT id FROM email_outbox)
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO correspondence_new (
                    id, submission_id, kind, to_address, subject, body, status, email_outbox_id, created_at
                )
                SELECT id, submission_id, kind, to_address, subject, body, status, email_outbox_id, created_at
                FROM correspondence
                """
            )
        )
        conn.execute(text("DROP TABLE correspondence"))
        conn.execute(text("ALTER TABLE correspondence_new RENAME TO correspondence"))
        conn.execute(text("PRAGMA foreign_keys=ON"))


COMMITTEE_COLUMNS = {
    "email": "TEXT DEFAULT ''",
    "academic_rank": "TEXT DEFAULT ''",
    "given_name": "TEXT DEFAULT ''",
    "surname": "TEXT DEFAULT ''",
    "scopus_id": "TEXT DEFAULT ''",
    "acceptance_status": "TEXT DEFAULT 'pending_response'",
    "acceptance_evidence": "TEXT DEFAULT ''",
    "publication_consent": "TEXT DEFAULT 'unknown'",
    "reviewer_capacity": "INTEGER",
    "edas_status": "TEXT DEFAULT 'unknown'",
    "thank_you_status": "TEXT DEFAULT 'unknown'",
    "source_notes": "TEXT DEFAULT ''",
    "participation_role": "TEXT DEFAULT 'scientific'",
    "invitation_date": "TEXT DEFAULT ''",
    "college": "TEXT DEFAULT ''",
    "department": "TEXT DEFAULT ''",
    "scopus_documents": "INTEGER",
    "h_index": "INTEGER",
    "citations": "INTEGER",
    "openalex_works": "INTEGER",
    "metrics_source": "TEXT DEFAULT ''",
    "metrics_checked_on": "TEXT DEFAULT ''",
}


PUBLISHER_COLUMNS = {
    "series_or_journal": "TEXT DEFAULT ''",
    "contact_person": "TEXT DEFAULT ''",
    "submission_date": "TEXT DEFAULT ''",
    "response_date": "TEXT DEFAULT ''",
    "requirements": "TEXT DEFAULT ''",
    "estimated_costs": "TEXT DEFAULT ''",
    "indexing_evidence": "TEXT DEFAULT ''",
    "contract_status": "TEXT DEFAULT 'none'",
    "next_action": "TEXT DEFAULT ''",
}


def _ensure_committee_columns(engine: Engine) -> None:
    inspector = inspect(engine)
    if "committee_members" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("committee_members")}
    statements = [
        f"ALTER TABLE committee_members ADD COLUMN {name} {ddl}"
        for name, ddl in COMMITTEE_COLUMNS.items()
        if name not in existing
    ]
    if not statements:
        return
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def _ensure_publisher_columns(engine: Engine) -> None:
    inspector = inspect(engine)
    if "publishers" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("publishers")}
    statements = [
        f"ALTER TABLE publishers ADD COLUMN {name} {ddl}"
        for name, ddl in PUBLISHER_COLUMNS.items()
        if name not in existing
    ]
    if not statements:
        return
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def _ensure_outbox_columns(engine: Engine) -> None:
    inspector = inspect(engine)
    if "email_outbox" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("email_outbox")}
    statements = []
    if "gmail_message_id" not in existing:
        statements.append("ALTER TABLE email_outbox ADD COLUMN gmail_message_id VARCHAR(64) DEFAULT ''")
    if "thread_id" not in existing:
        statements.append("ALTER TABLE email_outbox ADD COLUMN thread_id VARCHAR(64) DEFAULT ''")
    if not statements:
        return
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def _ensure_gmail_sync_columns(engine: Engine) -> None:
    inspector = inspect(engine)
    if "gmail_sync_state" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("gmail_sync_state")}
    if "backfill_version" in existing:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE gmail_sync_state ADD COLUMN backfill_version INTEGER DEFAULT 0"))
