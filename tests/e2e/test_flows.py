"""Flujos end-to-end (sección 7) sobre la ventana completa de ``build_window()``,
BD temporal migrada, ``answer_dialogs`` y ``fake_gmail``. Solo el flujo 1 usa
WeasyPrint real.

Cuando un bug conocido corta un flujo, el flujo completo es ``xfail`` y hay una
variante "sin los pasos afectados" que recorre el resto (para no perder cobertura).
"""
from __future__ import annotations

import json
from urllib.parse import quote as urlquote

import pytest
from sqlalchemy import text

from tests.factories import make_client, make_quote, make_report, make_rut
from tests.frontend.conftest import flush_autosave, type_name, type_rut
from tests.support import type_text

pytestmark = pytest.mark.e2e


# ── helpers ──────────────────────────────────────────────────────────────────

def _q(db_engine, sql, **params):
    with db_engine.connect() as con:
        return con.execute(text(sql), params).all()


def _one(db_engine, sql, **params):
    rows = _q(db_engine, sql, **params)
    assert len(rows) == 1, rows
    return rows[0]


def _status(db_engine, doc_id) -> str:
    return _one(db_engine, "SELECT status FROM documents WHERE id = :i", i=doc_id)[0]


def _editor(ui, kind):
    from types import SimpleNamespace

    wgt = ui.quote_wgt if kind == "quote" else ui.report_wgt
    svc = ui.quote_svc if kind == "quote" else ui.report_svc
    return SimpleNamespace(widget=wgt, svc=svc, form=wgt.form, header=wgt.header, client=wgt.form.client_section)


def _search(term):
    from docpro_frontend.services.search_service import _run, _sanitize

    return {r["doc_id"] for r in _run(_sanitize(term), None, None)}


def _pdf_text(path) -> str:
    import pymupdf

    doc = pymupdf.open(path)
    try:
        return "\n".join(page.get_text() for page in doc)
    finally:
        doc.close()


def _clp(value) -> str:
    return f"{int(value):,}".replace(",", ".")


def _accept_composer(record):
    from PySide6.QtWidgets import QDialog

    def handler(dlg):
        record.append(dlg.get_data())
        return QDialog.DialogCode.Accepted

    return handler


# ═════════════════════════════════════════════════════════════════════════════
#  Flujo 1 — ciclo completo de cotización (WeasyPrint real)
# ═════════════════════════════════════════════════════════════════════════════

def _flow1(ui, qtbot, db_engine, answer_dialogs, fake_gmail, tmp_path, *, qty="2.5"):
    from docpro_frontend.mail.views.email_composer_dialog import EmailComposerDialog
    from docpro_frontend.services.history_service import _fetch_history

    ui.dashboard.new_quote_requested.emit()
    assert ui.stack.currentWidget() is ui.quote_wgt
    ed = _editor(ui, "quote")

    rut = make_rut()
    type_rut(qtbot, ed.client, rut)
    type_name(qtbot, ed.client, "Minera Cerro Sombrero SpA")
    table = ed.form._items_table
    for row, (q, desc, price) in enumerate([(qty, "Horas de ingeniería", "10.000"), ("1.234", "Pernos M12", "1.000")]):
        table._append_empty_row()
        for col, value in ((0, q), (1, desc), (2, price)):
            type_text(table._table.cellWidget(row, col), value)

    # Esperar el autosave real (debounce de 800 ms).
    qtbot.waitUntil(lambda: ed.svc._doc_id is not None and not ed.svc._autosave_timer.isActive(), timeout=4000)
    doc_id = ed.svc._doc_id
    assert _one(db_engine, "SELECT rut FROM clients")[0] == rut
    assert _status(db_engine, doc_id) == "Borrador"
    assert [r[0] for r in _q(db_engine, "SELECT quantity FROM quote_items ORDER BY position")] == [2.5, 1234]
    neto, iva, total = _one(db_engine, "SELECT neto, iva, total FROM quotes")
    assert (neto, iva, total) == (1_259_000, 239_210, 1_498_210)

    # IVA off
    ed.form._iva_toggle.setChecked(False)
    flush_autosave(ed)
    neto, iva, total = _one(db_engine, "SELECT neto, iva, total FROM quotes")
    assert iva == 0 and total == neto

    # Finalizar
    answer_dialogs.answer("Finalizar")
    ed.header.finalize_requested.emit()
    assert _status(db_engine, doc_id) == "Finalizado"
    snaps = _q(db_engine, "SELECT snapshot_json FROM document_versions WHERE document_id = :i", i=doc_id)
    assert snaps and '"status": "Finalizado"' in snaps[-1][0]
    json.loads(snaps[-1][0])  # snapshot JSON válido
    assert table._table.cellWidget(0, 0).isReadOnly() and not ed.form._iva_toggle.isEnabled()

    # Exportar PDF (WeasyPrint real)
    out = tmp_path / "exportada.pdf"
    answer_dialogs.answer_file(out)
    ed.header.generate_pdf_requested.emit()
    pdf = _pdf_text(out)
    assert "I.V.A (0%)" in pdf
    assert pdf.count(f"$ {_clp(1_259_000)}") >= 2  # Neto y TOTAL

    # Enviar (Gmail online y conectado)
    sent = []
    answer_dialogs.handle(EmailComposerDialog, _accept_composer(sent))
    ed.header.send_requested.emit()
    fake_gmail.send.assert_called_once()
    assert _status(db_engine, doc_id) == "Enviado"
    assert len(_q(db_engine, "SELECT id FROM send_log WHERE document_id = :i", i=doc_id)) == 1
    assert ed.header._send_btn.isHidden()

    # Aprobar
    answer_dialogs.answer("Aprobar")
    ed.header.approve_requested.emit()
    assert _status(db_engine, doc_id) == "Aprobado"

    # Transiciones inválidas desde Aprobado: sin efecto.
    # (a) Desde la interfaz: los botones de estado no están disponibles y "Enviar" no hace nada.
    hdr = ed.header
    assert all(b.isHidden() for b in (hdr._finalize_btn, hdr._send_btn, hdr._approve_btn, hdr._reject_btn))
    hdr.send_requested.emit()
    # (b) Aunque llegue la petición y el usuario confirme, el estado no cambia.
    answer_dialogs.answer("Finalizar", "Aprobar", "Rechazar")
    for signal in ("finalize_requested", "approve_requested", "reject_requested"):
        getattr(hdr, signal).emit()
    # …y el usuario ve por qué: un error por cada acción rechazada por el backend.
    errors = [(r.title, r.text) for r in answer_dialogs.records if r.kind == "critical"]
    assert [t for t, _ in errors] == ["Error al finalizar", "Error al aprobar", "Error al rechazar"]
    assert all("estado Aprobado" in text for _, text in errors)
    assert _status(db_engine, doc_id) == "Aprobado"
    assert len(_q(db_engine, "SELECT id FROM send_log")) == 1
    fake_gmail.send.assert_called_once()

    hist = _fetch_history({"page": 0, "page_size": 20, "type_filter": None, "status_filter": "Aprobado",
                           "search": "", "sort": "Más reciente"})
    assert [r["doc_id"] for r in hist["rows"]] == [doc_id]


@pytest.mark.weasyprint
@pytest.mark.slow
@pytest.mark.parametrize("qty", ["2.5", "2,5"])
def test_e2e_flow1_quote_full_cycle(main_window, sync_pool, qtbot, db_engine, answer_dialogs, fake_gmail, tmp_path,
                                    qty):
    """Flujo 1: ciclo completo de cotización tal como lo describe el plan (cantidad
    2,5 escrita con punto o con coma, IVA off guardado como 0, transiciones
    inválidas desde Aprobado rechazadas por la interfaz y por el backend)."""
    _flow1(main_window, qtbot, db_engine, answer_dialogs, fake_gmail, tmp_path, qty=qty)


# ═════════════════════════════════════════════════════════════════════════════
#  Flujo 2 — cambio de RUT
# ═════════════════════════════════════════════════════════════════════════════

def _flow2(ui, qtbot, session, db_engine, kind, *, check_old_rut_gone=True):
    old_client = make_client(session, rut="12.345.678-5", name="Cliente Original")
    doc = (make_quote if kind == "quote" else make_report)(session, client=old_client)
    session.commit()
    n_docs = len(_q(db_engine, "SELECT id FROM documents"))

    ui.dashboard.document_opened.emit(doc.document_id, "cot" if kind == "quote" else "inf")
    ed = _editor(ui, kind)
    assert ed.svc._doc_id == doc.document_id
    new_rut = make_rut()
    type_rut(qtbot, ed.client, new_rut)
    type_name(qtbot, ed.client, "Cliente Nuevo del RUT")
    flush_autosave(ed)

    rows = _q(db_engine, "SELECT d.id, d.number, c.rut FROM documents d JOIN clients c ON c.id = d.client_id")
    assert len(rows) == n_docs
    row = next(r for r in rows if r[0] == doc.document_id)
    assert row[1] == doc.number and row[2] == new_rut
    assert doc.document_id in _search(new_rut)
    if check_old_rut_gone:
        assert doc.document_id not in _search("12.345.678-5")


@pytest.mark.parametrize(
    "kind",
    [
        "quote",
        "report",
    ],
)
def test_e2e_flow2_rut_change(main_window, sync_pool, fake_weasyprint, qtbot, session, db_engine, kind):
    """Flujo 2: cambiar a un RUT nuevo válido conserva documento y número, asigna
    el cliente nuevo y la búsqueda encuentra el RUT nuevo y no el viejo."""
    _flow2(main_window, qtbot, session, db_engine, kind)


@pytest.mark.parametrize("kind", ["quote", "report"])
def test_e2e_flow2_rut_change_without_fts_cleanup(main_window, sync_pool, fake_weasyprint, qtbot, session,
                                                  db_engine, kind):
    """Flujo 2 (variante): igual pero sin exigir que el RUT viejo desaparezca del
    índice FTS (bug #4)."""
    _flow2(main_window, qtbot, session, db_engine, kind, check_old_rut_gone=False)


# ═════════════════════════════════════════════════════════════════════════════
#  Flujo 3 — informe técnico
# ═════════════════════════════════════════════════════════════════════════════

SECTIONS = [
    {"title": "Diagnóstico", "content": "Vibración elevada.", "subsections": [
        {"title": "Mediciones", "content": "7,1 mm/s"}, {"title": "Termografía", "content": "82 °C"},
    ]},
    {"title": "Trabajos realizados", "content": "Cambio de rodamiento.", "subsections": [
        {"title": "Alineación", "content": "Láser, 0,05 mm"},
    ]},
]


def _tree(db_engine, doc_id):
    rows = _q(db_engine, "SELECT id, parent_id, title FROM report_sections WHERE document_id = :i ORDER BY position, id",
              i=doc_id)
    by_id = {r[0]: r for r in rows}
    return sorted(
        ((by_id[r[1]][2] if r[1] in by_id else ""), r[2]) for r in rows
        if r[2] in {"Diagnóstico", "Mediciones", "Termografía", "Trabajos realizados", "Alineación"}
    )


def _flow3(ui, qtbot, session, db_engine, answer_dialogs, fake_gmail, fake_weasyprint, tmp_path, *, check_date_and_version=True):
    from PySide6.QtCore import QDate

    client = make_client(session, rut="12.345.678-5", name="Planta Sur Ltda", email="mantencion@plantasur.cl",
                         commit=True)
    ui.dashboard.new_report_requested.emit()
    ed = _editor(ui, "report")
    type_rut(qtbot, ed.client, "123456785")  # otro formato → autocompleta
    assert ed.client.get_client_data()["name"] == "Planta Sur Ltda"
    assert ed.svc._current_client_id == client.id

    ed.form._meta_row._issue_date.setDate(QDate(2026, 11, 15))
    type_text(ed.form._trabajo._local_input, "Sala de bombas")
    type_text(ed.form._trabajo._equipment_input, "Bomba KSB")
    ed.form._sections_list.set_data(SECTIONS)
    ed.form._sections_list.field_changed.emit()
    flush_autosave(ed)
    doc_id = ed.svc._doc_id
    assert doc_id is not None
    versions_before = len(_q(db_engine, "SELECT id FROM document_versions WHERE document_id = :i", i=doc_id))

    # Salir y volver a abrir
    ed.svc._on_back()
    assert ui.stack.currentWidget() is ui.dashboard
    ui.dashboard.document_opened.emit(doc_id, "inf")
    versions_after = len(_q(db_engine, "SELECT id FROM document_versions WHERE document_id = :i", i=doc_id))
    if check_date_and_version:
        assert ed.form._meta_row._issue_date.date() == QDate(2026, 11, 15)
        assert versions_after == versions_before + 1

    # Finalizar + PDF
    answer_dialogs.answer("Finalizar")
    ed.header.finalize_requested.emit()
    assert _status(db_engine, doc_id) == "Finalizado"
    answer_dialogs.answer_file(tmp_path / "informe.pdf")
    ed.header.generate_pdf_requested.emit()
    html = fake_weasyprint.last_html
    import re

    plain = re.sub(r"<[^>]+>", " ", html)
    for title in ("Diagnóstico", "Mediciones", "Termografía", "Trabajos realizados", "Alineación"):
        assert title in plain
    assert re.search(r"\b1\.1\b", plain) and re.search(r"\b1\.2\b", plain) and re.search(r"\b2\.1\b", plain)
    if check_date_and_version:
        assert "15/11/2026" in plain

    # Duplicar → jerarquía preservada
    answer_dialogs.answer("Duplicar")
    ed.header.duplicate_requested.emit()
    dup_id = ed.svc._doc_id
    assert dup_id != doc_id and _status(db_engine, dup_id) == "Borrador"
    assert _tree(db_engine, dup_id) == _tree(db_engine, doc_id) != []

    # Enviar offline → mailto → "Marcar como Enviado"
    ui.dashboard.document_opened.emit(doc_id, "inf")
    fake_gmail.set_online(False)
    answer_dialogs.answer("Abrir cliente de correo", "Marcar como Enviado")
    ed.header.send_requested.emit()
    assert _status(db_engine, doc_id) == "Enviado"
    assert len(_q(db_engine, "SELECT id FROM send_log WHERE document_id = :i", i=doc_id)) == 1
    fake_gmail.open_url.assert_called_once()
    url = bytes(fake_gmail.open_url.call_args.args[0].toEncoded()).decode()
    number = _one(db_engine, "SELECT number FROM documents WHERE id = :i", i=doc_id)[0]
    assert url == f"mailto:mantencion@plantasur.cl?subject={urlquote(f'Informe Técnico {number} - Planta Sur Ltda')}"


def test_e2e_flow3_report(main_window, sync_pool, fake_weasyprint, qtbot, session, db_engine, answer_dialogs,
                          fake_gmail, tmp_path):
    """Flujo 3: informe técnico completo (fecha conservada, una versión nueva al
    salir, PDF con numeración y fecha, duplicado, envío por mailto)."""
    _flow3(main_window, qtbot, session, db_engine, answer_dialogs, fake_gmail, fake_weasyprint, tmp_path)


def test_e2e_flow3_report_without_date_and_version_checks(main_window, sync_pool, fake_weasyprint, qtbot, session,
                                                          db_engine, answer_dialogs, fake_gmail, tmp_path):
    """Flujo 3 (variante): sin exigir la fecha de emisión guardada (bug #13) ni
    exactamente una versión nueva al salir (bug #12 / versionado)."""
    _flow3(main_window, qtbot, session, db_engine, answer_dialogs, fake_gmail, fake_weasyprint, tmp_path,
           check_date_and_version=False)


# ═════════════════════════════════════════════════════════════════════════════
#  Flujo 4 — numeración y reseteo
# ═════════════════════════════════════════════════════════════════════════════

def _guard_cancel_stays(ui, answer_dialogs):
    ui.dashboard.settings_requested.emit()
    ui.settings.content.company_form._name.setText("Cambio sin guardar")
    answer_dialogs.answer("Cancelar")
    ui.settings.back_requested.emit()
    assert ui.stack.currentWidget() is ui.settings
    assert "Cambios sin guardar" in answer_dialogs.titles()


def test_e2e_flow4_numbering_reset(main_window, sync_pool, fake_weasyprint, qtbot, session, db_engine, answer_dialogs):
    """Flujo 4: con COT-0001..0005, fijar el contador en 1 → confirmar → guardar:
    los existentes pasan a ``COT-000N-A``, "Próxima: COT-0001" en Ajustes y
    dashboard, la nueva cotización recibe COT-0001, la búsqueda encuentra
    COT-0003-A y ``send_log`` y snapshots quedan intactos. Luego, la guardia."""
    from tests.support import label_texts

    ui = main_window
    client = make_client(session)
    quotes = [make_quote(session, client=client, number=f"COT-{i:04d}") for i in range(1, 6)]
    session.commit()
    with db_engine.begin() as con:
        con.execute(text("INSERT INTO send_log (document_id, recipient, subject, sent_at) "
                         "VALUES (:d, 'a@b.cl', 'Cotización COT-0003', '2026-11-01T10:00:00Z')"),
                    {"d": quotes[2].document_id})
    log_before = _q(db_engine, "SELECT * FROM send_log")
    snaps_before = _q(db_engine, "SELECT * FROM document_versions ORDER BY id")

    ui.dashboard.settings_requested.emit()
    row = ui.settings.content.numbering_form._quotes
    row._num_input.setText("1")
    answer_dialogs.answer(answer_dialogs.ACCEPT)
    ui.settings_svc.save_all()
    assert sorted(r[0] for r in _q(db_engine, "SELECT number FROM documents")) == [
        f"COT-{i:04d}-A" for i in range(1, 6)
    ]
    ui.settings_svc.load_all()
    assert row._next_lbl.text().removeprefix("Próxima: ") == "COT-0001"
    ui.settings.save_requested.emit()
    assert ui.stack.currentWidget() is ui.dashboard
    assert [t.removeprefix("Próxima: ") for t in label_texts(ui.dashboard, r"^Próxima: COT-")] == ["COT-0001"]

    ui.dashboard.new_quote_requested.emit()
    ed = _editor(ui, "quote")
    type_rut(qtbot, ed.client, client.rut)
    flush_autosave(ed)
    assert _one(db_engine, "SELECT number FROM documents WHERE id = :i", i=ed.svc._doc_id)[0] == "COT-0001"
    assert quotes[2].document_id in _search("COT-0003-A")
    assert _q(db_engine, "SELECT * FROM send_log") == log_before
    assert _q(db_engine, "SELECT * FROM document_versions ORDER BY id")[: len(snaps_before)] == snaps_before

    ed.svc._on_back()
    _guard_cancel_stays(ui, answer_dialogs)


def test_e2e_flow4_guard_only(main_window, sync_pool, answer_dialogs):
    """Flujo 4 (variante): solo la segunda parte — cambio sin guardar en Ajustes +
    "← Inicio" → diálogo de guardia → Cancelar se queda."""
    _guard_cancel_stays(main_window, answer_dialogs)


# ═════════════════════════════════════════════════════════════════════════════
#  Flujo 5 — backup y restauración
# ═════════════════════════════════════════════════════════════════════════════

def _flow5(ui, qtbot, session, db_engine, answer_dialogs, tmp_path, backup_path=None):
    client = make_client(session, name="Respaldo SpA")
    keep = make_quote(session, client=client, observations="turbina Francis")
    victim = make_quote(session, client=client, observations="bomba sumergible")
    session.commit()

    totals = []
    ui.dashboard._service.loaded.connect(lambda data: totals.append(data["totales"]["cotizaciones"]))

    ui.dashboard.settings_requested.emit()
    if backup_path is None:
        backup_path = tmp_path / "respaldo.db"
        answer_dialogs.answer_file(backup_path)
        ui.settings_svc._on_backup_export()
        assert backup_path.exists()

    ui.settings.back_requested.emit()
    ui.dashboard.document_opened.emit(victim.document_id, "cot")
    answer_dialogs.answer("Eliminar")
    ui.quote_svc._header.delete_requested.emit()
    assert _q(db_engine, "SELECT id FROM documents WHERE id = :i", i=victim.document_id) == []
    assert ui.stack.currentWidget() is ui.dashboard

    ui.dashboard.settings_requested.emit()
    answer_dialogs.answer_file(backup_path).answer(answer_dialogs.ACCEPT)
    ui.settings_svc._on_backup_restore()
    ui.settings.back_requested.emit()
    assert ui.stack.currentWidget() is ui.dashboard

    from docpro_backend.db.engine import get_engine

    with get_engine().connect() as con:
        ids = {r[0] for r in con.execute(text("SELECT id FROM documents"))}
    assert {keep.document_id, victim.document_id} <= ids
    assert victim.document_id in _search("sumergible")
    assert totals and totals[-1] == len(ids)
    return victim


def test_e2e_flow5_backup_and_restore(main_window, sync_pool, fake_weasyprint, qtbot, session, db_engine,
                                      answer_dialogs, tmp_path):
    """Flujo 5: exportar backup → borrar una cotización → restaurar: vuelve, la
    búsqueda funciona y el dashboard se refresca sin reiniciar."""
    _flow5(main_window, qtbot, session, db_engine, answer_dialogs, tmp_path)


def test_e2e_flow5_restore_old_revision_backup(main_window, sync_pool, fake_weasyprint, qtbot, session, db_engine,
                                               answer_dialogs, tmp_path, db_at_revision, isolated_env):
    """Flujo 5 (variante del plan): un backup de una revisión antigua se migra al
    restaurar y la app sigue funcionando."""
    from tests.conftest import alembic_head, current_revision

    old = db_at_revision("e5f6a7b8c9d0")
    ui = main_window
    ui.dashboard.settings_requested.emit()
    answer_dialogs.answer_file(old).answer(answer_dialogs.ACCEPT)
    ui.settings_svc._on_backup_restore()
    assert current_revision(isolated_env.db_path) == alembic_head()
    ui.settings.back_requested.emit()
    ui.dashboard.new_quote_requested.emit()
    ed = _editor(ui, "quote")
    type_rut(qtbot, ed.client, make_rut())
    type_name(qtbot, ed.client, "Tras Restaurar")
    flush_autosave(ed)
    assert ed.svc._doc_id is not None


# ═════════════════════════════════════════════════════════════════════════════
#  Flujo 6 — smoke de pantallas
# ═════════════════════════════════════════════════════════════════════════════

def test_e2e_flow6_screens_smoke(main_window, sync_pool, fake_weasyprint, qtbot, session, isolated_env, enc_dir,
                                 answer_dialogs, tmp_path):
    """Flujo 6: recorrer dashboard, historial, clientes, ajustes, cotización
    nueva/borrador/aprobada, informe nuevo/existente, compositor y burbuja de IA,
    capturando cada pantalla con ``grab()``: sin excepciones y sin escrituras en la
    BD (hash igual antes y después). Sin comparación de píxeles."""
    from PySide6.QtWidgets import QTextEdit

    from docpro_frontend.mail.views.email_composer_dialog import EmailComposerDialog
    from docpro_frontend.widgets.suggestion_bubble import SuggestionBubble
    from tests.conftest import minimal_pdf_bytes, snapshot_paths

    ui = main_window
    client = make_client(session, name="Muestra SpA", email="muestra@x.cl")
    draft = make_quote(session, client=client)
    approved = make_quote(session, client=client, status="Aprobado")
    report = make_report(session, client=client)
    make_report(session, client=client, status="Enviado")
    session.commit()
    ui.window.resize(1280, 800)
    ui.window.show()
    qtbot.waitExposed(ui.window)

    before = snapshot_paths([isolated_env.db_path])
    shots = {}

    def shot(name, widget=None):
        pix = (widget or ui.window).grab()
        assert not pix.isNull() and pix.width() > 0, name
        shots[name] = pix

    shot("dashboard")
    for tab in ("Historial", "Clientes", "Inicio"):
        ui.dashboard._on_tab_changed(tab)
        shot(tab.lower())
    ui.dashboard.settings_requested.emit()
    shot("ajustes")
    ui.settings.back_requested.emit()

    ui.dashboard.new_quote_requested.emit()
    shot("cotizacion-nueva")
    ui.quote_svc._on_back()
    for name, doc in (("cotizacion-borrador", draft), ("cotizacion-aprobada", approved)):
        ui.dashboard.document_opened.emit(doc.document_id, "cot")
        shot(name)
        ui.quote_svc._autosave_timer.stop()
        ui.quote_svc._on_back()
    ui.dashboard.new_report_requested.emit()
    shot("informe-nuevo")
    ui.report_svc._on_back()
    ui.dashboard.document_opened.emit(report.document_id, "inf")
    shot("informe-existente")
    ui.report_svc._autosave_timer.stop()
    ui.report_svc._on_back()

    pdf = tmp_path / "muestra.pdf"
    pdf.write_bytes(minimal_pdf_bytes())
    composer = EmailComposerDialog(recipient="muestra@x.cl", subject="Cotización", body="Hola", pdf_path=pdf,
                                   accent_color="#B45309")
    qtbot.addWidget(composer)
    shot("compositor", composer)
    field = QTextEdit(ui.window)
    field.setPlainText("texto")
    bubble = SuggestionBubble(ui.window)
    bubble.show_suggestion(field, "Texto sugerido por la IA.")
    shot("burbuja-ia", bubble)

    assert len(shots) == 12
    assert snapshot_paths([isolated_env.db_path]) == before
