"""Trigger ``documents_updated_at`` y formato de ``updated_at``.

Decisión confirmada: los valores existentes en hora local se quedan así; BT-04
solo exige UTC ISO ``…Z`` en las escrituras nuevas.

Nota: ``strftime('now')`` de SQLite usa el reloj real (time-machine no lo
afecta). Por eso los documentos se crean en una fecha simulada del pasado y se
comprueba que el trigger o la edición la cambian.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest
import time_machine
from sqlalchemy import text

from tests.factories import make_client, make_quote, make_report, report_section_inputs

PAST = datetime(2025, 3, 10, 15, 30, tzinfo=UTC)
UTC_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _updated_at(session, doc_id):
    session.flush()
    return session.execute(text("SELECT updated_at FROM documents WHERE id = :i"), {"i": doc_id}).scalar()


def test_bt01_status_update_refreshes_updated_at(session):
    """BT-01: UPDATE de status sin tocar updated_at → el trigger cambia updated_at (UTC …Z)."""
    with time_machine.travel(PAST, tick=False):
        doc_id = make_quote(session).document_id
    before = _updated_at(session, doc_id)

    session.execute(text("UPDATE documents SET status = 'Finalizado' WHERE id = :i"), {"i": doc_id})
    after = _updated_at(session, doc_id)
    assert after != before
    assert UTC_ISO.match(after)


def test_bt02_explicit_updated_at_is_kept_without_recursion(session):
    """BT-02: UPDATE con updated_at explícito → el trigger no lo pisa y no hay recursión."""
    doc_id = make_quote(session).document_id
    session.execute(
        text("UPDATE documents SET status = 'Finalizado', updated_at = '2020-01-02T03:04:05Z' WHERE id = :i"),
        {"i": doc_id},
    )
    assert _updated_at(session, doc_id) == "2020-01-02T03:04:05Z"


def _edit_quote_items(session, doc_id):
    from docpro_backend.dtos import QuoteInput, QuoteItemInput
    from docpro_backend.services import quote_service

    quote_service.update_quote(session, doc_id, QuoteInput(
        client_id=0, number="", issue_date="2026-12-01", observations="Incluye traslado a faena.",
        items=[QuoteItemInput(quantity=9, description="Ítem editado", unit_price=1000)],
    ))


def _edit_quote_observations(session, doc_id):
    from docpro_backend.dtos import QuoteInput, QuoteItemInput
    from docpro_backend.services import quote_service

    q = quote_service.get_quote(session, doc_id)
    quote_service.update_quote(session, doc_id, QuoteInput(
        client_id=0, number="", issue_date=q.issue_date, observations="Observación nueva",
        items=[QuoteItemInput(quantity=i.quantity, description=i.description, unit_price=i.unit_price) for i in q.items],
    ))


def _edit_report_sections(session, doc_id):
    from docpro_backend.services import report_service

    report_service.update_sections(session, doc_id, report_section_inputs([{"title": "Nueva", "content": "Texto"}]))


@pytest.mark.parametrize(
    ("kind", "edit"),
    [
        pytest.param("quote", _edit_quote_items, id="items"),
        pytest.param("quote", _edit_quote_observations, id="observaciones"),
        pytest.param("report", _edit_report_sections, id="secciones"),
    ],
)
def test_bt03_content_edit_refreshes_updated_at(session, kind, edit):
    """BT-03: editar ítems, observaciones o secciones actualiza documents.updated_at."""
    with time_machine.travel(PAST, tick=False):
        doc_id = (make_quote(session) if kind == "quote" else make_report(session)).document_id
    before = _updated_at(session, doc_id)

    edit(session, doc_id)
    assert _updated_at(session, doc_id) != before


NOW = datetime(2026, 6, 1, 16, 0, 0, tzinfo=UTC)


def _create_quote(session):
    return make_quote(session).document_id


def _create_report(session):
    from docpro_backend.dtos.reports import ReportInput
    from docpro_backend.services import report_service

    return report_service.create_report(session, ReportInput(client_id=make_client(session).id, number="")).document_id


@pytest.mark.parametrize("create", [_create_quote, _create_report], ids=["cotizacion", "informe"])
def test_bt04_new_writes_use_utc_iso_z(session, create):
    """BT-04: created_at y updated_at de documentos nuevos en UTC ISO …Z (la hora del
    instante en UTC, no la local)."""
    with time_machine.travel(NOW, tick=False):
        doc_id = create(session)
    row = session.execute(text("SELECT created_at, updated_at FROM documents WHERE id = :i"), {"i": doc_id}).one()
    assert row == ("2026-06-01T16:00:00Z", "2026-06-01T16:00:00Z")


def test_bt04_status_and_restore_writes_use_utc_iso_z(session):
    """BT-04: las rutas que ya escriben UTC (update_status, trigger) usan …Z."""
    from docpro_backend.repositories import DocumentRepository

    doc_id = make_quote(session).document_id
    doc = DocumentRepository(session).update_status(doc_id, "Finalizado")
    assert UTC_ISO.match(doc.finalized_at)
    assert UTC_ISO.match(_updated_at(session, doc_id))
