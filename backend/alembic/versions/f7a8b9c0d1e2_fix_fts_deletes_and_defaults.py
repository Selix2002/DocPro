"""fix FTS stale tokens, literal defaults and searchable observations

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-12-03

1. FTS5 (bug #4). ``fts_documents`` was contentless (``content=''``) and the
   triggers issued ``'delete'`` commands with empty values instead of the
   originally indexed ones: stale tokens stayed in the index (old observations,
   old RUTs, deleted documents) and a deleted document could even corrupt it
   (``database disk image is malformed`` on ``ORDER BY rank``).
   The table is recreated with ``contentless_delete=1`` (SQLite >= 3.43), which
   allows ``DELETE FROM fts_documents WHERE rowid = ?``. Every trigger now
   deletes the document's row by rowid and re-inserts it from the canonical
   tables. On an older SQLite the table stores its content instead (same
   ``DELETE`` semantics).
2. Literal defaults (bug #28). ``status`` defaulted to ``'Borrador'`` with the
   quotes included and every ``created_at``/``updated_at``/``sent_at`` to the
   text ``'CURRENT_TIMESTAMP'``. The DDL in ``sqlite_master`` is patched in place
   (same technique as ``d3e4f5a6b7c8``: rebuilding ``documents`` cascades).
   New default: UTC ISO 8601 with ``Z``, the format used by the app.
3. Observations (v1.0.5). The quote editor only saved ``observations_json`` and
   left ``observations`` NULL, so the observations disappeared from search.
   ``observations`` now holds the plain text of the tree; existing rows are
   filled here.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f7a8b9c0d1e2"
down_revision: Union[str, Sequence[str], None] = "e6f7a8b9c0d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = "doc_type, doc_number, client_name, client_rut, section_content"

_SECTION_CONTENT = """
    CASE d.type
        WHEN 'quote' THEN
            COALESCE((SELECT observations FROM quotes WHERE document_id = d.id), '')
        ELSE
            COALESCE((
                SELECT GROUP_CONCAT(rs.title || ' ' || COALESCE(rs.content, ''), ' ')
                FROM report_sections rs WHERE rs.document_id = d.id
            ), '')
    END
"""

_TRIGGERS = (
    "fts_documents_ai", "fts_documents_au", "fts_documents_ad",
    "fts_sections_ai", "fts_sections_au", "fts_sections_ad",
    "fts_quotes_ai", "fts_quotes_au", "fts_clients_au",
)


def _delete(rowid_expr: str) -> str:
    return f"DELETE FROM fts_documents WHERE rowid = {rowid_expr};"


def _reindex(where: str) -> str:
    return f"""
        INSERT INTO fts_documents(rowid, {_COLUMNS})
        SELECT d.id, d.type, d.number, c.name, c.rut, {_SECTION_CONTENT}
        FROM documents d JOIN clients c ON c.id = d.client_id
        WHERE {where};
    """


_NEW_TRIGGERS = {
    "fts_documents_ai": f"AFTER INSERT ON documents BEGIN {_delete('NEW.id')} {_reindex('d.id = NEW.id')} END",
    "fts_documents_au": (
        f"AFTER UPDATE ON documents BEGIN {_delete('OLD.id')} {_delete('NEW.id')} "
        f"{_reindex('d.id = NEW.id')} END"
    ),
    "fts_documents_ad": f"AFTER DELETE ON documents BEGIN {_delete('OLD.id')} END",
    "fts_sections_ai": (
        f"AFTER INSERT ON report_sections BEGIN {_delete('NEW.document_id')} "
        f"{_reindex('d.id = NEW.document_id')} END"
    ),
    "fts_sections_au": (
        f"AFTER UPDATE ON report_sections BEGIN {_delete('OLD.document_id')} {_delete('NEW.document_id')} "
        f"{_reindex('d.id IN (OLD.document_id, NEW.document_id)')} END"
    ),
    "fts_sections_ad": (
        f"AFTER DELETE ON report_sections BEGIN {_delete('OLD.document_id')} "
        f"{_reindex('d.id = OLD.document_id')} END"
    ),
    "fts_quotes_ai": (
        f"AFTER INSERT ON quotes BEGIN {_delete('NEW.document_id')} "
        f"{_reindex('d.id = NEW.document_id')} END"
    ),
    "fts_quotes_au": (
        f"AFTER UPDATE OF observations ON quotes BEGIN {_delete('NEW.document_id')} "
        f"{_reindex('d.id = NEW.document_id')} END"
    ),
    "fts_clients_au": (
        "AFTER UPDATE OF name, rut ON clients BEGIN "
        "DELETE FROM fts_documents WHERE rowid IN (SELECT id FROM documents WHERE client_id = NEW.id); "
        f"{_reindex('d.client_id = NEW.id')} END"
    ),
}

# Triggers anteriores (baa89440b9ab + e5f6a7b8c9d0), para el downgrade.
_OLD_SECTIONS_REINDEX = f"""
    INSERT INTO fts_documents(rowid, {_COLUMNS})
    SELECT d.id, d.type, d.number, c.name, c.rut,
        COALESCE((
            SELECT GROUP_CONCAT(rs.title || ' ' || COALESCE(rs.content, ''), ' ')
            FROM report_sections rs WHERE rs.document_id = d.id
        ), '')
    FROM documents d JOIN clients c ON d.client_id = c.id
"""
_OLD_EMPTY_DELETE = (
    f"INSERT INTO fts_documents(fts_documents, rowid, {_COLUMNS}) VALUES('delete', {{}}, '', '', '', '', '');"
)
_OLD_TRIGGERS = {
    "fts_documents_ai": f"""AFTER INSERT ON documents BEGIN
        INSERT INTO fts_documents(rowid, {_COLUMNS})
        SELECT NEW.id, NEW.type, NEW.number, c.name, c.rut, ''
        FROM clients c WHERE c.id = NEW.client_id;
    END""",
    "fts_documents_au": f"""AFTER UPDATE ON documents BEGIN
        INSERT INTO fts_documents(fts_documents, rowid, {_COLUMNS})
        VALUES('delete', OLD.id, OLD.type, OLD.number, '', '', '');
        INSERT INTO fts_documents(rowid, {_COLUMNS})
        SELECT NEW.id, NEW.type, NEW.number, c.name, c.rut,
            {_SECTION_CONTENT.replace('d.type', 'NEW.type').replace('= d.id', '= NEW.id')}
        FROM clients c WHERE c.id = NEW.client_id;
    END""",
    "fts_documents_ad": f"""AFTER DELETE ON documents BEGIN
        INSERT INTO fts_documents(fts_documents, rowid, {_COLUMNS})
        VALUES('delete', OLD.id, OLD.type, OLD.number, '', '', '');
    END""",
    "fts_sections_ai": f"""AFTER INSERT ON report_sections BEGIN
        {_OLD_EMPTY_DELETE.format('NEW.document_id')}
        {_OLD_SECTIONS_REINDEX} WHERE d.id = NEW.document_id;
    END""",
    "fts_sections_au": f"""AFTER UPDATE ON report_sections BEGIN
        {_OLD_EMPTY_DELETE.format('NEW.document_id')}
        {_OLD_SECTIONS_REINDEX} WHERE d.id = NEW.document_id;
    END""",
    "fts_sections_ad": f"""AFTER DELETE ON report_sections BEGIN
        {_OLD_EMPTY_DELETE.format('OLD.document_id')}
        {_OLD_SECTIONS_REINDEX} WHERE d.id = OLD.document_id;
    END""",
    "fts_quotes_ai": f"""AFTER INSERT ON quotes BEGIN
        {_OLD_EMPTY_DELETE.format('NEW.document_id')}
        INSERT INTO fts_documents(rowid, {_COLUMNS})
        SELECT d.id, d.type, d.number, c.name, c.rut, COALESCE(NEW.observations, '')
        FROM documents d JOIN clients c ON d.client_id = c.id
        WHERE d.id = NEW.document_id;
    END""",
    "fts_quotes_au": f"""AFTER UPDATE OF observations ON quotes BEGIN
        {_OLD_EMPTY_DELETE.format('NEW.document_id')}
        INSERT INTO fts_documents(rowid, {_COLUMNS})
        SELECT d.id, d.type, d.number, c.name, c.rut, COALESCE(NEW.observations, '')
        FROM documents d JOIN clients c ON d.client_id = c.id
        WHERE d.id = NEW.document_id;
    END""",
    "fts_clients_au": f"""AFTER UPDATE OF name, rut ON clients BEGIN
        INSERT INTO fts_documents(fts_documents, rowid, {_COLUMNS})
        SELECT 'delete', d.id, d.type, d.number, OLD.name, OLD.rut, {_SECTION_CONTENT}
        FROM documents d WHERE d.client_id = OLD.id;
        INSERT INTO fts_documents(rowid, {_COLUMNS})
        SELECT d.id, d.type, d.number, NEW.name, NEW.rut, {_SECTION_CONTENT}
        FROM documents d WHERE d.client_id = NEW.id;
    END""",
}

# ── Defaults ────────────────────────────────────────────────────────────────

_UTC_NOW = "(strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"
_DEFAULT_PATCHES = {
    "documents": [
        ("DEFAULT '''Borrador'''", "DEFAULT 'Borrador'"),
        ("DEFAULT 'CURRENT_TIMESTAMP'", f"DEFAULT {_UTC_NOW}"),
    ],
    "clients": [("DEFAULT 'CURRENT_TIMESTAMP'", f"DEFAULT {_UTC_NOW}")],
    "document_versions": [("DEFAULT 'CURRENT_TIMESTAMP'", f"DEFAULT {_UTC_NOW}")],
    "section_templates": [("DEFAULT 'CURRENT_TIMESTAMP'", f"DEFAULT {_UTC_NOW}")],
    "send_log": [("DEFAULT 'CURRENT_TIMESTAMP'", f"DEFAULT {_UTC_NOW}")],
}


def _patch_table_sql(conn, patches: dict[str, list[tuple[str, str]]], reverse: bool = False) -> None:
    """Reemplaza texto en el DDL de ``sqlite_master`` (sin reconstruir tablas)."""
    conn.execute(sa.text("PRAGMA writable_schema = ON"))
    changed = False
    for table, pairs in patches.items():
        for find, replace in pairs:
            if reverse:
                find, replace = replace, find
            result = conn.execute(
                sa.text(
                    "UPDATE sqlite_master SET sql = REPLACE(sql, :find, :replace) "
                    "WHERE type = 'table' AND name = :table AND instr(sql, :find) > 0"
                ),
                {"find": find, "replace": replace, "table": table},
            )
            changed = changed or result.rowcount > 0
    if changed:
        # Obliga a las demás conexiones a releer el esquema.
        version = conn.execute(sa.text("PRAGMA schema_version")).scalar()
        conn.execute(sa.text(f"PRAGMA schema_version = {int(version) + 1}"))
    conn.execute(sa.text("PRAGMA writable_schema = OFF"))
    rows = conn.execute(sa.text("PRAGMA integrity_check")).fetchall()
    if rows[0][0] != "ok":
        raise RuntimeError(f"integrity_check failed after schema patch: {rows}")


# ── Observaciones ───────────────────────────────────────────────────────────

def _plain_text(tree) -> str | None:
    """Mismo resultado que ``quote_service.observations_plain_text`` (copiado:
    una migración no debe depender del código de la app)."""
    parts: list[str] = []

    def walk(nodes):
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            for key in ("title", "content"):
                value = (node.get(key) or "").strip()
                if value:
                    parts.append(value)
            walk(node.get("children"))

    walk(tree)
    return "\n".join(parts) or None


def _fill_observations(conn) -> None:
    rows = conn.execute(sa.text(
        "SELECT document_id, observations_json FROM quotes WHERE observations_json IS NOT NULL"
    )).fetchall()
    for doc_id, raw in rows:
        try:
            tree = json.loads(raw)
        except (TypeError, ValueError):
            continue
        conn.execute(
            sa.text("UPDATE quotes SET observations = :o WHERE document_id = :d"),
            {"o": _plain_text(tree), "d": doc_id},
        )


# ── FTS ─────────────────────────────────────────────────────────────────────

def _drop_fts(conn) -> None:
    for name in _TRIGGERS:
        conn.execute(sa.text(f"DROP TRIGGER IF EXISTS {name}"))
    conn.execute(sa.text("DROP TABLE IF EXISTS fts_documents"))


def _create_fts(conn, contentless_delete: bool) -> None:
    if contentless_delete:
        options = "content='', contentless_delete=1, tokenize='unicode61'"
    else:
        options = "content='', tokenize='unicode61'"
    conn.execute(sa.text(f"CREATE VIRTUAL TABLE fts_documents USING fts5({_COLUMNS}, {options})"))


def _supports_contentless_delete() -> bool:
    return sqlite3.sqlite_version_info >= (3, 43, 0)


def upgrade() -> None:
    conn = op.get_bind()
    _drop_fts(conn)
    _fill_observations(conn)
    _patch_table_sql(conn, _DEFAULT_PATCHES)

    if _supports_contentless_delete():
        _create_fts(conn, contentless_delete=True)
    else:  # SQLite antiguo: tabla con contenido (admite DELETE por rowid)
        conn.execute(sa.text(f"CREATE VIRTUAL TABLE fts_documents USING fts5({_COLUMNS}, tokenize='unicode61')"))
    conn.execute(sa.text(_reindex("1 = 1")))
    for name, body in _NEW_TRIGGERS.items():
        conn.execute(sa.text(f"CREATE TRIGGER {name} {body}"))


def downgrade() -> None:
    conn = op.get_bind()
    _drop_fts(conn)
    _patch_table_sql(conn, _DEFAULT_PATCHES, reverse=True)
    _create_fts(conn, contentless_delete=False)
    conn.execute(sa.text(_reindex("1 = 1")))
    for name, body in _OLD_TRIGGERS.items():
        conn.execute(sa.text(f"CREATE TRIGGER {name} {body}"))
