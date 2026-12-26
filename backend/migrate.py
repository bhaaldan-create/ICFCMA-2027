from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


def ensure_schema(engine: Engine) -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "mcp_clients" not in tables:
        return
    columns = {col["name"] for col in inspector.get_columns("mcp_clients")}
    statements = []
    if "redirect_uris" not in columns:
        statements.append("ALTER TABLE mcp_clients ADD COLUMN redirect_uris TEXT DEFAULT ''")
    if "token_endpoint_auth_method" not in columns:
        statements.append(
            "ALTER TABLE mcp_clients ADD COLUMN token_endpoint_auth_method VARCHAR(40) DEFAULT 'client_secret_post'"
        )
    if not statements:
        return
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))
