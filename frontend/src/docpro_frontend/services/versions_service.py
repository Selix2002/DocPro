"""Historial de versiones de un documento (panel 🕓 del editor).

Funciones de BD para ejecutar en un ``Worker``: listar las versiones guardadas y
restaurar una (solo en ``Borrador``; lo valida el repositorio).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class VersionRow:
    version_num: int
    created_at: str  # hora local, "dd/mm/aaaa hh:mm"
    status: str      # estado del documento en ese snapshot


def _local_time(raw: str | None) -> str:
    """``created_at`` se guarda en UTC (CURRENT_TIMESTAMP de SQLite)."""
    if not raw:
        return ""
    try:
        dt = datetime.strptime(raw[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return raw
    return dt.replace(tzinfo=timezone.utc).astimezone().strftime("%d/%m/%Y %H:%M")


def load_versions(doc_id: int) -> list[VersionRow]:
    from docpro_backend.db.session import SessionLocal
    from docpro_backend.repositories.documents.document_versions import DocumentVersionRepository

    session = SessionLocal()
    try:
        rows = []
        for v in DocumentVersionRepository(session).list_versions(doc_id):
            try:
                status = json.loads(v.snapshot_json).get("document", {}).get("status", "")
            except (ValueError, AttributeError):
                status = ""
            rows.append(VersionRow(v.version_num, _local_time(v.created_at), status))
        return rows
    finally:
        session.close()


def restore_version(doc_id: int, version_num: int) -> int:
    from docpro_backend.db.session import SessionLocal
    from docpro_backend.repositories.documents.document_versions import DocumentVersionRepository

    session = SessionLocal()
    try:
        DocumentVersionRepository(session).restore(doc_id, version_num)
        session.commit()
        return version_num
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
