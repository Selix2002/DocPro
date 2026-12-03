"""Reglas P0 en los servicios del editor: RUT inválido al autoguardar (FS-08),
no reenviar desde Enviado (FS-18), cambio de RUT en informe (FS-31) y fecha de
emisión del informe (FS-32)."""
from __future__ import annotations

import pytest
from sqlalchemy import text

from tests.factories import make_client, make_quote, make_report, make_rut
from tests.frontend.conftest import flush_autosave, type_name, type_rut
from tests.support import visible_texts


def _count(db_engine, table):
    with db_engine.connect() as con:
        return con.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()


# ── FS-08 ───────────────────────────────────────────────────────────────────

def test_fs08_new_rut_with_invalid_dv_is_not_saved(quote_editor, qtbot, db_engine):
    """FS-08: RUT nuevo con DV inválido → el autosave no guarda nada y se muestra
    un error de validación."""
    ed = quote_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, "12.345.678-9")  # el DV correcto es 5
    type_name(qtbot, ed.client, "Cliente Inválido SpA")
    flush_autosave(ed)

    assert _count(db_engine, "clients") == 0
    assert _count(db_engine, "documents") == 0
    assert visible_texts(ed.widget, r"inv[aá]lid|verificador|error")


def test_fs08_new_valid_rut_is_saved(quote_editor, qtbot, db_engine):
    """FS-08 (contraparte): un RUT nuevo válido sí crea cliente y cotización."""
    ed = quote_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, make_rut())
    type_name(qtbot, ed.client, "Cliente Válido SpA")
    flush_autosave(ed)

    assert _count(db_engine, "clients") == 1
    assert _count(db_engine, "documents") == 1


# ── FS-18 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("network", ["online-conectado", "offline", "sin-cuenta"])
def test_fs18_cannot_resend_from_enviado(quote_editor, session, db_engine, fake_gmail, answer_dialogs, network):
    """FS-18: desde Enviado no se puede reenviar, ni vía Gmail ni vía mailto."""
    if network == "offline":
        fake_gmail.set_online(False)
    elif network == "sin-cuenta":
        fake_gmail.set_connected(False)
    quote = make_quote(session, status="Enviado", commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    logs_before = _count(db_engine, "send_log")

    ed.header.send_requested.emit()

    fake_gmail.send.assert_not_called()
    fake_gmail.open_url.assert_not_called()
    assert answer_dialogs.records == []
    assert _count(db_engine, "send_log") == logs_before
    with db_engine.connect() as con:
        status = con.execute(text("SELECT status FROM documents WHERE id = :i"), {"i": quote.document_id}).scalar()
    assert status == "Enviado"


# ── FS-31 ───────────────────────────────────────────────────────────────────

def test_fs31_report_rut_change_reassigns_client(report_editor, session, qtbot, db_engine):
    """FS-31: cambiar a un RUT nuevo en un informe existente reasigna el cliente
    sin crear otro documento (mismo document_id y número)."""
    report = make_report(session, commit=True)
    ed = report_editor
    ed.svc.open_existing(report.document_id)

    new_rut = make_rut()
    type_rut(qtbot, ed.client, new_rut)
    type_name(qtbot, ed.client, "Nuevo Cliente Ñuble")
    flush_autosave(ed)

    with db_engine.connect() as con:
        docs = con.execute(text("SELECT id, number, client_id FROM documents")).all()
        new_client = con.execute(text("SELECT id FROM clients WHERE rut = :r"), {"r": new_rut}).scalar()
    assert len(docs) == 1
    assert docs[0][:2] == (report.document_id, report.number)
    assert docs[0][2] == new_client != report.client_id
    assert ed.svc._doc_id == report.document_id


# ── FS-32 ───────────────────────────────────────────────────────────────────

def test_fs32_report_issue_date_is_persisted(report_editor, qtbot, db_engine):
    """FS-32: la fecha de emisión elegida en el formulario se persiste al autoguardar.

    Interfaz mínima supuesta: ``get_report(...).issue_date``."""
    from docpro_backend.db.session import SessionLocal
    from docpro_backend.services.report_service import get_report

    ed = report_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, make_rut())
    type_name(qtbot, ed.client, "Cliente Informe")
    ed.form._meta_row.set_issue_date("2025-06-15")
    flush_autosave(ed)

    doc_id = ed.svc._doc_id
    assert doc_id is not None
    s = SessionLocal()
    try:
        assert get_report(s, doc_id).issue_date == "2025-06-15"
    finally:
        s.close()


def test_fs31_report_rut_change_to_existing_client_reassigns(report_editor, session, qtbot, db_engine):
    """FS-31: cambiar el RUT de un informe al de otro cliente ya existente reasigna
    el documento a ese cliente (mismo document_id y número)."""
    report = make_report(session, commit=True)
    other = make_client(session, name="Otro Cliente")
    session.commit()
    ed = report_editor
    ed.svc.open_existing(report.document_id)

    type_rut(qtbot, ed.client, other.rut)
    flush_autosave(ed)

    with db_engine.connect() as con:
        docs = con.execute(text("SELECT id, number, client_id FROM documents")).all()
    assert docs == [(report.document_id, report.number, other.id)]
