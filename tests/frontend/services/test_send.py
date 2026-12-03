"""Envío desde los editores (FS-17, FS-19, FS-20, FS-21) y lo mismo para informes
(FS-34). FS-18 (no reenviar desde Enviado) está en ``test_editor_rules.py``."""
from __future__ import annotations

from urllib.parse import quote as urlquote

import pytest
from sqlalchemy import text

from tests.factories import make_client, make_quote, make_report

KINDS = {
    "quote": ("quote_editor", make_quote, "Cotización", "docpro_frontend.services.quote_service"),
    "report": ("report_editor", make_report, "Informe Técnico", "docpro_frontend.services.report_service"),
}



@pytest.fixture(params=["quote", "report"])
def finalized(request, session):
    """Editor (cotización o informe) abierto sobre un documento Finalizado."""
    kind = request.param
    fixture, factory, label, module = KINDS[kind]
    ed = request.getfixturevalue(fixture)
    client = make_client(session, email="compras@cliente.cl", commit=True)
    doc = factory(session, client=client, status="Finalizado", commit=True)
    ed.svc.open_existing(doc.document_id)
    return type("Ctx", (), {"kind": kind, "ed": ed, "doc": doc, "client": client, "label": label, "module": module})


def _status(db_engine, doc_id):
    with db_engine.connect() as con:
        return con.execute(text("SELECT status, sent_at FROM documents WHERE id = :i"), {"i": doc_id}).one()


def _logs(db_engine):
    with db_engine.connect() as con:
        return con.execute(text("SELECT document_id, recipient, subject FROM send_log")).all()


def _composer_handler(record, accept=True, edit=None):
    from PySide6.QtWidgets import QDialog

    def handler(dlg):
        record.append(dlg)
        if edit:
            edit(dlg)
        return QDialog.DialogCode.Accepted if accept else QDialog.DialogCode.Rejected

    return handler


# ── FS-17 / FS-34 ───────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("online", "connected", "expected"),
    [(False, True, "mailto"), (True, False, "mailto"), (True, True, "composer")],
    ids=["offline", "sin-cuenta", "online-conectado"],
)
def test_fs17_fs34_send_route(finalized, fake_gmail, answer_dialogs, online, connected, expected):
    """FS-17 / FS-34: offline → mailto; sin cuenta → mailto; online y conectado →
    compositor de Gmail."""
    from docpro_frontend.mail.views.email_composer_dialog import EmailComposerDialog

    fake_gmail.set_online(online)
    fake_gmail.set_connected(connected)
    opened = []
    answer_dialogs.handle(EmailComposerDialog, _composer_handler(opened, accept=False))
    if expected == "mailto":
        answer_dialogs.answer(answer_dialogs.REJECT)  # "Cancelar" en el aviso de mailto

    finalized.ed.header.send_requested.emit()

    if expected == "composer":
        assert len(opened) == 1
        assert opened[0].get_data()[0] == "compras@cliente.cl"
        assert opened[0].get_data()[1].startswith(f"{finalized.label} {finalized.doc.number}")
    else:
        assert opened == []
        rec = answer_dialogs.records[0]
        assert rec.text == ("Sin conexión a internet." if not online else "No hay una cuenta de Gmail vinculada.")
    fake_gmail.send.assert_not_called()


# ── FS-19 / FS-34 ───────────────────────────────────────────────────────────

def test_fs19_fs34_successful_send_logs_and_marks_sent(finalized, fake_gmail, db_engine, answer_dialogs):
    """FS-19 / FS-34: envío exitoso → 1 fila en send_log, status Enviado y sent_at."""
    from docpro_frontend.mail.views.email_composer_dialog import EmailComposerDialog

    answer_dialogs.handle(EmailComposerDialog, _composer_handler([]))
    finalized.ed.header.send_requested.emit()

    fake_gmail.send.assert_called_once()
    args = fake_gmail.send.call_args.args
    assert args[1] == "compras@cliente.cl"
    assert args[4].name.endswith(".pdf") and args[4].exists()
    logs = _logs(db_engine)
    assert len(logs) == 1 and logs[0][:2] == (finalized.doc.document_id, "compras@cliente.cl")
    status, sent_at = _status(db_engine, finalized.doc.document_id)
    assert status == "Enviado" and sent_at
    assert finalized.ed.svc._status == "Enviado"


def test_fs19_fs34_send_exception_leaves_no_log_nor_status(finalized, fake_gmail, db_engine, answer_dialogs):
    """FS-19 / FS-34: excepción en send → sin log ni cambio de estado; se informa el error."""
    from docpro_frontend.mail.views.email_composer_dialog import EmailComposerDialog

    fake_gmail.send.side_effect = RuntimeError("quota exceeded")
    answer_dialogs.handle(EmailComposerDialog, _composer_handler([]))
    answer_dialogs.answer("Cerrar")
    finalized.ed.header.send_requested.emit()

    assert _logs(db_engine) == []
    assert _status(db_engine, finalized.doc.document_id) == ("Finalizado", None)
    assert finalized.ed.svc._status == "Finalizado"
    assert "Error al enviar" in answer_dialogs.titles()


def test_fs19_fs34_db_failure_does_not_send_email(finalized, fake_gmail, db_engine, answer_dialogs, monkeypatch):
    """FS-19 / FS-34: si no se puede registrar el envío en la BD, el correo no sale
    (no queda un correo enviado sin registro)."""
    from docpro_backend.repositories.mail.send_log import SendLogRepository
    from docpro_frontend.mail.views.email_composer_dialog import EmailComposerDialog

    def boom(self, *a, **kw):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(SendLogRepository, "log_send", boom)
    answer_dialogs.handle(EmailComposerDialog, _composer_handler([]))
    answer_dialogs.answer("Cerrar")
    finalized.ed.header.send_requested.emit()

    fake_gmail.send.assert_not_called()
    assert _status(db_engine, finalized.doc.document_id)[0] == "Finalizado"


# ── FS-20 / FS-34 ───────────────────────────────────────────────────────────

def test_fs20_fs34_mailto_mark_as_sent(finalized, fake_gmail, db_engine, answer_dialogs):
    """FS-20 / FS-34: abre ``mailto:`` con el asunto codificado; "Marcar como Enviado"
    → log + Enviado."""
    fake_gmail.set_connected(False)
    answer_dialogs.answer("Abrir cliente de correo", "Marcar como Enviado")
    finalized.ed.header.send_requested.emit()

    fake_gmail.open_url.assert_called_once()
    url = bytes(fake_gmail.open_url.call_args.args[0].toEncoded()).decode()
    expected_subject = urlquote(f"{finalized.label} {finalized.doc.number} - {finalized.client.name}")
    assert url == f"mailto:compras@cliente.cl?subject={expected_subject}"
    if finalized.kind == "quote":
        assert "?subject=Cotizaci%C3%B3n%20" in url
    logs = _logs(db_engine)
    assert len(logs) == 1 and logs[0][0] == finalized.doc.document_id
    assert _status(db_engine, finalized.doc.document_id)[0] == "Enviado"
    assert finalized.ed.svc._status == "Enviado"


def test_fs20_fs34_mailto_no_leaves_everything(finalized, fake_gmail, db_engine, answer_dialogs):
    """FS-20 / FS-34: "No" al marcar como enviado → ni log ni cambio de estado."""
    fake_gmail.set_online(False)
    answer_dialogs.answer("Abrir cliente de correo", "No")
    finalized.ed.header.send_requested.emit()

    fake_gmail.open_url.assert_called_once()
    assert _logs(db_engine) == []
    assert _status(db_engine, finalized.doc.document_id)[0] == "Finalizado"


def test_fs20_fs34_mailto_cancel_opens_nothing(finalized, fake_gmail, db_engine, answer_dialogs):
    """FS-20 / FS-34: "Cancelar" en el aviso → no abre el cliente de correo."""
    fake_gmail.set_online(False)
    answer_dialogs.answer("Cancelar")
    finalized.ed.header.send_requested.emit()
    fake_gmail.open_url.assert_not_called()
    assert _logs(db_engine) == []


@pytest.mark.parametrize("status", ["Borrador", "Enviado"])
def test_fs20_fs34_mailto_only_from_finalizado(request, session, fake_gmail, db_engine, answer_dialogs, status):
    """FS-20 / FS-34: el envío (y por tanto "Marcar como Enviado") solo se ofrece desde Finalizado."""
    for kind, (fixture, factory, _label, _mod) in KINDS.items():
        ed = request.getfixturevalue(fixture)
        doc = factory(session, status=status, commit=True)
        ed.svc.open_existing(doc.document_id)
        fake_gmail.set_online(False)
        ed.header.send_requested.emit()
        assert _status(db_engine, doc.document_id)[0] == status, kind
    assert answer_dialogs.records == []
    fake_gmail.open_url.assert_not_called()
    assert _logs(db_engine) == []


# ── FS-21 ───────────────────────────────────────────────────────────────────

def test_fs21_preview_double_buffer_and_lock(quote_editor, session, monkeypatch):
    """FS-21: la vista previa alterna slot 0/1; con el bloqueo activo no se lanza
    otro render; un error desbloquea."""
    import importlib

    mod = importlib.import_module("docpro_frontend.services.quote_service")
    original = mod._render_pdf_preview
    slots = []

    def spy(doc_id, slot):
        slots.append(slot)
        return original(doc_id, slot)

    monkeypatch.setattr(mod, "_render_pdf_preview", spy)
    quote = make_quote(session, commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)  # primer render al cargar
    ed.svc._on_ctrl_s()
    ed.svc._on_ctrl_s()
    assert slots == [1, 0, 1]
    assert ed.svc._preview_locked is False

    ed.svc._preview_locked = True
    ed.svc._on_ctrl_s()
    assert slots == [1, 0, 1]

    ed.svc._preview_locked = False
    monkeypatch.setattr(mod, "_render_pdf_preview", lambda d, s: (_ for _ in ()).throw(RuntimeError("pango")))
    ed.svc._on_ctrl_s()
    assert ed.svc._preview_locked is False
    monkeypatch.setattr(mod, "_render_pdf_preview", spy)
    ed.svc._on_ctrl_s()
    assert slots == [1, 0, 1, 0]
