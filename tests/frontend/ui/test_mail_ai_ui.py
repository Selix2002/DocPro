"""Compositor de correo (UI-70..72), botón "Mejorar redacción" y burbuja de
sugerencia (UI-80..84) y botón de versiones (UI-85)."""
from __future__ import annotations

import pytest


pytestmark = pytest.mark.ui


# ── UI-70..72: EmailComposerDialog ──────────────────────────────────────────

@pytest.fixture
def pdf(tmp_path):
    from tests.conftest import minimal_pdf_bytes

    path = tmp_path / "COT-0023_EmpresaPatagonia.pdf"
    path.write_bytes(minimal_pdf_bytes("COT-0023"))
    return path


@pytest.fixture
def composer(qtbot, pdf):
    from docpro_frontend.mail.views.email_composer_dialog import EmailComposerDialog

    def make(recipient="compras@cliente.cl", subject="Cotización COT-0023 - Empresa Patagonia",
             body="Estimado/a cliente,\n\nAdjunto la cotización."):
        dlg = EmailComposerDialog(recipient=recipient, subject=subject, body=body, pdf_path=pdf,
                                  accent_color="#B45309")
        qtbot.addWidget(dlg)
        return dlg

    return make


def _accepted(dlg) -> bool:
    from PySide6.QtWidgets import QDialog

    return dlg.result() == QDialog.DialogCode.Accepted


def test_ui70_prefill_and_pdf_attached(composer, pdf):
    """UI-70: destinatario, asunto y cuerpo precargados; el PDF aparece adjunto."""
    dlg = composer()
    recipient, subject, body, pdf_path, pdf_name, extras = dlg.get_data()
    assert recipient == "compras@cliente.cl"
    assert subject == "Cotización COT-0023 - Empresa Patagonia"
    assert body.startswith("Estimado/a cliente,")
    assert pdf_path == pdf and pdf_name == pdf.name and extras == []
    assert dlg._pdf_name_input.text() == pdf.name and dlg._pdf_row.isVisibleTo(dlg)


def test_ui70_from_quote_editor(quote_editor, session, answer_dialogs):
    """UI-70: abierto desde el editor, el compositor trae el correo del cliente, el
    asunto sugerido y el PDF del documento adjunto."""
    from docpro_frontend.mail.views.email_composer_dialog import EmailComposerDialog
    from tests.factories import make_client, make_quote

    client = make_client(session, name="Empresa Patagonia", email="compras@patagonia.cl")
    quote = make_quote(session, client=client, status="Finalizado", commit=True)
    seen = []

    def handler(dlg):
        seen.append(dlg.get_data())
        from PySide6.QtWidgets import QDialog

        return QDialog.DialogCode.Rejected

    answer_dialogs.handle(EmailComposerDialog, handler)
    quote_editor.svc.open_existing(quote.document_id)
    quote_editor.header.send_requested.emit()
    recipient, subject, body, pdf_path, pdf_name, _ = seen[0]
    assert recipient == "compras@patagonia.cl"
    assert subject == f"Cotización {quote.number} - Empresa Patagonia"
    assert subject in body
    assert pdf_path.exists() and pdf_name.startswith(quote.number) and pdf_name.endswith(".pdf")


def test_ui70_detach_and_reattach_pdf(composer, qtbot, pdf, answer_dialogs):
    """UI-70: desadjuntar el PDF lo quita; sin adjuntos no se acepta; volver a adjuntar lo repone."""
    dlg = composer()
    dlg._on_detach_pdf()
    assert dlg.get_data()[3] is None and dlg._reattach_btn.isVisibleTo(dlg)
    answer_dialogs.answer("Entendido")
    dlg.accept()
    assert "Sin adjuntos" in answer_dialogs.titles() and not _accepted(dlg)
    dlg._on_reattach_pdf()
    assert dlg.get_data()[3] == pdf


def test_ui71_add_and_remove_extras(composer, tmp_path, answer_dialogs):
    """UI-71: agregar archivos extra (sin duplicados) y quitarlos."""
    from PySide6.QtWidgets import QPushButton

    a, b = tmp_path / "plano.dwg", tmp_path / "foto.jpg"
    a.write_bytes(b"x" * 10)
    b.write_bytes(b"y" * 10)
    dlg = composer()
    answer_dialogs.answer_file([a, b])
    dlg._on_add_file()
    answer_dialogs.answer_file([a])  # repetido: no se duplica
    dlg._on_add_file()
    assert dlg.get_data()[5] == [a, b]

    remove = [btn for btn in dlg._extras_container.findChildren(QPushButton) if btn.text() == "×"]
    assert len(remove) == 2
    remove[0].click()
    assert dlg.get_data()[5] == [b]


def test_ui71_over_25mb_warns_and_does_not_accept(composer, tmp_path, answer_dialogs):
    """UI-71: más de 25 MB en total → aviso y no acepta; al quitar el extra, acepta."""
    big = tmp_path / "grande.bin"
    with big.open("wb") as fh:
        fh.truncate(25 * 1024 * 1024)  # 25 MB + el PDF > límite (archivo disperso)
    dlg = composer()
    answer_dialogs.answer_file([big])
    dlg._on_add_file()
    answer_dialogs.answer("Entendido")
    dlg.accept()
    assert "Adjuntos demasiado grandes" in answer_dialogs.titles()
    assert not _accepted(dlg)

    dlg._remove_extra(big, dlg._extras_container.findChildren(type(dlg._extras_container))[0])
    dlg.accept()
    assert _accepted(dlg)


@pytest.mark.parametrize("recipient", ["", "   ", "compras", "compras@", "a@b", "dos@uno.cl tres@dos.cl"])
def test_ui72_empty_or_invalid_recipient_not_accepted(composer, answer_dialogs, recipient):
    """UI-72: destinatario vacío o inválido → no acepta."""
    dlg = composer(recipient=recipient)
    answer_dialogs.answer(answer_dialogs.REJECT)
    dlg.accept()
    assert not _accepted(dlg)


def test_ui72_valid_recipient_accepted(composer):
    """UI-72: un destinatario válido se acepta."""
    dlg = composer(recipient="compras@cliente.cl")
    dlg.accept()
    assert _accepted(dlg)


# ── UI-80..84: AiImproveButton / SuggestionBubble ───────────────────────────

@pytest.fixture
def ai(qtbot, db_engine, sync_pool, enc_dir, fake_groq, online):
    """Ventana con un QTextEdit y su AiImproveButton; API key guardada."""
    from PySide6.QtWidgets import QTextEdit, QVBoxLayout, QWidget

    from docpro_frontend.widgets.ai_improve_button import AiImproveButton

    enc_dir.save_groq_key("gsk_prueba")
    win = QWidget()
    qtbot.addWidget(win)
    layout = QVBoxLayout(win)
    field = QTextEdit()
    button = AiImproveButton(field)
    layout.addWidget(field)
    layout.addWidget(button)
    win.resize(500, 400)
    win.show()
    return type("Ai", (), {"win": win, "field": field, "button": button, "groq": fake_groq, "enc": enc_dir})


def _bubble(ai):
    return getattr(ai.win, "_groq_suggestion_bubble", None)


@pytest.mark.parametrize("text", ["", "   \n  "])
def test_ui80_empty_field_does_not_start_worker(ai, monkeypatch, text):
    """UI-80: campo vacío (o solo espacios) → no lanza el worker ni llama a Groq."""
    from docpro_frontend.services import worker as worker_mod

    started = []
    monkeypatch.setattr(worker_mod.Worker, "run", lambda self: started.append(self))
    ai.field.setPlainText(text)
    ai.button.click()
    assert started == [] and ai.groq.calls == []
    assert ai.button.isEnabled()


def test_ui81_click_disables_then_shows_bubble(ai, monkeypatch):
    """UI-81: al hacer clic el botón queda deshabilitado con "Mejorando…" mientras
    corre la petición; después aparece la burbuja con la sugerencia y el campo
    original no cambia."""
    from docpro_frontend.services.groq_service import GroqService

    during = []
    original = GroqService.improve_text

    def spy(self, *args, **kwargs):
        during.append((ai.button.isEnabled(), ai.button.text()))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(GroqService, "improve_text", spy)
    ai.groq.default_reply = "El equipo fue revisado y quedó operativo."
    ai.field.setPlainText("se reviso el equipo y quedo bien")
    ai.button.click()

    assert during == [(False, "Mejorando…")]
    assert ai.button.isEnabled() and "Mejorar redacción" in ai.button.text()
    bubble = _bubble(ai)
    assert bubble is not None and bubble.isVisible()
    assert bubble._preview.toPlainText().casefold() == "El equipo fue revisado y quedó operativo.".casefold()
    assert ai.field.toPlainText() == "se reviso el equipo y quedo bien"


def _apply_suggestion(ai, qtbot, reply):
    from PySide6.QtCore import Qt

    ai.groq.default_reply = reply
    ai.field.setPlainText("texto original con varias palabras")
    ai.button.click()
    bubble = _bubble(ai)
    qtbot.mouseClick(bubble._apply_btn, Qt.MouseButton.LeftButton)
    return bubble


def test_ui82_apply_replaces_whole_text(ai, qtbot):
    """UI-82: "Aplicar" reemplaza todo el texto del campo y oculta la burbuja."""
    bubble = _apply_suggestion(ai, qtbot, "Texto mejorado completo.")
    assert ai.field.toPlainText().casefold() == "texto mejorado completo."
    assert not bubble.isVisible()


def test_ui82_apply_writes_suggestion_in_uppercase(ai, qtbot):
    """UI-82 (decisión confirmada 2026-12-02): la sugerencia se muestra y se aplica
    en MAYÚSCULAS, de forma intencional."""
    bubble = _apply_suggestion(ai, qtbot, "Texto mejorado completo.")
    assert bubble._preview.toPlainText() == "TEXTO MEJORADO COMPLETO."
    assert ai.field.toPlainText() == "TEXTO MEJORADO COMPLETO."


def test_ui82_reject_keeps_text(ai, qtbot):
    """UI-82: "Rechazar" deja el campo intacto y oculta la burbuja."""
    from PySide6.QtCore import Qt

    ai.field.setPlainText("texto original")
    ai.button.click()
    bubble = _bubble(ai)
    qtbot.mouseClick(bubble._reject_btn, Qt.MouseButton.LeftButton)
    assert ai.field.toPlainText() == "texto original"
    assert not bubble.isVisible()


def test_ui83_fallback_model_is_silent_and_remembered(ai, db_engine):
    """UI-83: si el modelo elegido falla, responde otro sin avisar (no hay
    toast) y queda guardado como el modelo elegido (lo que muestra Ajustes)."""
    from sqlalchemy import text

    with db_engine.begin() as con:
        con.execute(text("INSERT OR REPLACE INTO settings (key, value) VALUES ('groq_model', :m)"),
                    {"m": "llama-3.3-70b-versatile"})
    ai.groq.replies["llama-3.3-70b-versatile"] = ai.groq.status_error(404)
    ai.field.setPlainText("texto")
    ai.button.click()

    assert [c["model"] for c in ai.groq.calls] == ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"]
    assert not hasattr(ai.win, "_groq_fallback_toast")
    assert _bubble(ai).isVisible()
    with db_engine.connect() as con:
        stored = con.execute(text("SELECT value FROM settings WHERE key = 'groq_model'")).scalar()
    assert stored == "openai/gpt-oss-120b"

    # La siguiente petición ya parte del modelo que respondió.
    ai.groq.calls.clear()
    ai.field.setPlainText("otro texto")
    ai.button.click()
    assert [c["model"] for c in ai.groq.calls] == ["openai/gpt-oss-120b"]


def test_ui83_no_api_key_informs_and_reenables(ai, answer_dialogs):
    """UI-83: sin API key → se avisa al usuario (v1.0.5: QMessageBox "API key no
    configurada" en lugar del tooltip del plan) y el botón queda rehabilitado."""
    (ai.enc._dir / "groq_key.enc").unlink()
    assert ai.enc.load_groq_key() is None
    ai.field.setPlainText("texto")
    ai.button.click()
    assert "API key no configurada" in answer_dialogs.titles()
    assert ai.groq.calls == []
    assert ai.button.isEnabled() and "Mejorar redacción" in ai.button.text()


def test_ui84_offline_button_disabled_before_click(qtbot, offline):
    """UI-84: sin conexión el botón ya está deshabilitado antes del clic."""
    from PySide6.QtWidgets import QTextEdit

    from docpro_frontend.widgets.ai_improve_button import AiImproveButton

    field = QTextEdit()
    qtbot.addWidget(field)
    field.setPlainText("texto")
    button = AiImproveButton(field)
    qtbot.addWidget(button)
    button.show()
    qtbot.wait(50)
    assert not button.isEnabled()


# ── UI-85: botón de versiones ───────────────────────────────────────────────

@pytest.mark.parametrize("kind", ["quote", "report"])
def test_ui85_versions_button_disabled_until_saved(qtbot, kind):
    """UI-85: el botón 🕓 empieza deshabilitado (no hay documento guardado)."""
    if kind == "quote":
        from docpro_frontend.quote.views.quote_header import QuoteHeader as Header
    else:
        from docpro_frontend.report.views.report_header import ReportHeader as Header

    header = Header()
    qtbot.addWidget(header)
    assert header._history_btn.text() == "🕓"
    assert not header._history_btn.isEnabled()


def test_ui85_versions_panel_lists_and_restores_only_in_borrador(quote_editor, session):
    """UI-85: con el panel implementado, el botón se habilita en documentos guardados,
    lista las versiones y solo permite restaurar en Borrador (interfaz mínima
    supuesta: ``header.versions_requested`` y ``svc._versions_panel``)."""
    from tests.factories import make_quote

    quote = make_quote(session, commit=True)
    quote_editor.svc.open_existing(quote.document_id)
    assert quote_editor.header._history_btn.isEnabled()
    quote_editor.header.versions_requested.emit()
    panel = quote_editor.svc._versions_panel
    assert panel.isVisible()


def test_ui85_versions_panel_restore_in_borrador(quote_editor, session, db_engine, answer_dialogs):
    """UI-85: el panel lista las versiones (la más reciente primero) y, en Borrador,
    restaurar reemplaza el contenido y recarga el editor."""
    from sqlalchemy import text

    from docpro_backend.services import quote_service
    from tests.factories import make_quote

    quote = make_quote(session, commit=True)
    with db_engine.begin() as con:
        con.execute(text("UPDATE quotes SET observations = 'cambiada' WHERE document_id = :i"),
                    {"i": quote.document_id})
    from docpro_backend.db.session import SessionLocal
    s = SessionLocal()
    try:
        quote_service.save_exit_version(s, quote.document_id)
        s.commit()
    finally:
        s.close()

    svc = quote_editor.svc
    svc.open_existing(quote.document_id)
    quote_editor.header.versions_requested.emit()
    panel = svc._versions_panel
    assert panel.version_count() == 2
    assert panel._list.item(0).text().startswith("v2")
    assert panel.restore_enabled()

    panel._list.setCurrentRow(1)  # v1
    answer_dialogs.answer("Restaurar")
    panel._restore_btn.click()

    with db_engine.connect() as con:
        obs = con.execute(text("SELECT observations FROM quotes WHERE document_id = :i"),
                          {"i": quote.document_id}).scalar()
    assert obs != "cambiada"
    assert not panel.isVisible()
    assert svc._doc_id == quote.document_id


def test_ui85_versions_panel_blocks_restore_when_not_borrador(quote_editor, session):
    """UI-85: en un documento Finalizado el panel lista pero no deja restaurar."""
    from tests.factories import make_quote

    quote = make_quote(session, status="Finalizado", commit=True)
    quote_editor.svc.open_existing(quote.document_id)
    quote_editor.header.versions_requested.emit()
    panel = quote_editor.svc._versions_panel
    assert panel.version_count() >= 1
    assert not panel.restore_enabled()
    assert "Borrador" in panel._hint.text()


def test_ui85_versions_button_disabled_for_new_document(report_editor):
    """UI-85: un documento nuevo (sin guardar) no tiene versiones: 🕓 deshabilitado."""
    report_editor.svc.open_new()
    assert not report_editor.header._history_btn.isEnabled()
