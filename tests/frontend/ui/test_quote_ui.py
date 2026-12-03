"""Editor de cotizaciones: tabla de ítems (UI-10, UI-13), formulario (UI-15..17),
encabezado (UI-18, UI-23), sección de cliente (UI-19, UI-20) y diálogo de
cliente nuevo (UI-22)."""
from __future__ import annotations

import pytest

from tests.factories import make_client, make_quote
from tests.frontend.conftest import set_quote_obs, type_rut
from tests.support import is_whole, parse_clp, type_text

pytestmark = pytest.mark.ui

QTY, DESC, PRICE, SUB = 0, 1, 2, 3


@pytest.fixture
def table(qtbot):
    from docpro_frontend.quote.views.items_table import ItemsTable

    wgt = ItemsTable()
    qtbot.addWidget(wgt)
    return wgt


def _type_row(table, row: int, qty: str, price: str, desc: str = "Ítem") -> None:
    t = table._table
    type_text(t.cellWidget(row, QTY), qty)
    type_text(t.cellWidget(row, DESC), desc)
    type_text(t.cellWidget(row, PRICE), price)


def _subtotal(table, row: int) -> int:
    return parse_clp(table._table.item(row, SUB).text())


# ── UI-10 ───────────────────────────────────────────────────────────────────

def test_ui10_typing_qty_and_price_updates_subtotal_and_totals(table, qtbot):
    """UI-10: escribir cantidad y precio → subtotal y ``totals_changed(neto, iva, total)``."""
    table._append_empty_row()
    with qtbot.waitSignals([table.totals_changed] * 1, timeout=1000):
        _type_row(table, 0, "3", "12.500")
    assert _subtotal(table, 0) == 37_500

    emitted = []
    table.totals_changed.connect(lambda *a: emitted.append(a))
    table._append_empty_row()
    _type_row(table, 1, "2", "1.000")
    assert _subtotal(table, 1) == 2_000
    assert emitted[-1] == (39_500, 7_505, 47_005)


@pytest.mark.parametrize(
    ("qty", "price", "neto", "iva"),
    [
        pytest.param("2,5", "333", 833, 158, id="neto-fraccionario"),
        pytest.param("1", "1.001", 1_001, 190, id="iva-fraccionario"),
    ],
)
def test_ui10_totals_are_whole_pesos_half_up(table, qty, price, neto, iva):
    """UI-10: ``totals_changed`` emite pesos enteros con redondeo half-up."""
    emitted = []
    table.totals_changed.connect(lambda *a: emitted.append(a))
    table._append_empty_row()
    _type_row(table, 0, qty, price)
    n, i, t = emitted[-1]
    assert all(is_whole(v) for v in (n, i, t))
    assert (n, i, t) == (neto, iva, neto + iva)


# ── UI-13 ───────────────────────────────────────────────────────────────────

def test_ui13_add_and_remove_rows_recalculate_and_renumber(table, qtbot):
    """UI-13: agregar o eliminar filas recalcula totales y renumera posiciones;
    tras borrar una fila del medio, el botón × de cada fila borra la suya."""
    from PySide6.QtCore import Qt

    for i, (qty, price) in enumerate([("1", "100"), ("2", "200"), ("3", "300")]):
        with qtbot.waitSignal(table.data_changed, timeout=1000):
            qtbot.mouseClick(table._add_btn, Qt.MouseButton.LeftButton)
        _type_row(table, i, qty, price, desc=f"fila {i + 1}")
    assert [r["position"] for r in table.get_data()] == [1, 2, 3]
    assert table._totals._last[0] == 1_400

    emitted = []
    table.totals_changed.connect(lambda *a: emitted.append(a))
    with qtbot.waitSignal(table.data_changed, timeout=1000):
        qtbot.mouseClick(table._table.cellWidget(1, 4), Qt.MouseButton.LeftButton)
    data = table.get_data()
    assert [(r["position"], r["description"]) for r in data] == [(1, "fila 1"), (2, "fila 3")]
    assert emitted[-1][0] == 1_000

    qtbot.mouseClick(table._table.cellWidget(1, 4), Qt.MouseButton.LeftButton)
    assert [r["description"] for r in table.get_data()] == ["fila 1"]
    assert emitted[-1][0] == 100


# ── UI-15 ───────────────────────────────────────────────────────────────────

def test_ui15_iva_toggle_emits_field_changed_and_reaches_table(qtbot):
    """UI-15: el toggle IVA emite ``field_changed`` y se propaga a la tabla/totales."""
    from docpro_frontend.quote.views.quote_form import QuoteForm

    form = QuoteForm()
    qtbot.addWidget(form)
    form._items_table._append_empty_row()
    _type_row(form._items_table, 0, "1", "1.000")
    totals = form._items_table._totals

    with qtbot.waitSignal(form.field_changed, timeout=1000):
        form._iva_toggle.setChecked(False)
    assert totals._iva_row["label"].text() == "IVA (0%)"
    assert parse_clp(totals._total_row["value"].text()) == 1_000
    assert form.get_data()["show_iva"] is False

    with qtbot.waitSignal(form.field_changed, timeout=1000):
        form._iva_toggle.setChecked(True)
    assert totals._iva_row["label"].text() == "IVA (19%)"
    assert parse_clp(totals._total_row["value"].text()) == 1_190


# ── UI-16 ───────────────────────────────────────────────────────────────────

def test_ui16_set_readonly_disables_every_input(qtbot):
    """UI-16: ``set_readonly(True)`` deshabilita fecha, observaciones, ítems, botón IA
    y toggle IVA; ``set_readonly(False)`` los rehabilita."""
    from docpro_frontend.quote.views.quote_form import QuoteForm

    form = QuoteForm()
    qtbot.addWidget(form)
    form._items_table._append_empty_row()
    set_quote_obs(form, "Observación")
    items = form._items_table

    def state():
        card = form._obs_cards[0]
        cells = [items._table.cellWidget(0, c) for c in (QTY, DESC, PRICE)]
        return {
            "fecha": form._issue_date.isEnabled(),
            "obs": not card._body.isReadOnly() and not card._title_edit.isReadOnly(),
            "obs_add": not form._obs_add_btn.isHidden(),
            "ia": card._ai_btn.isEnabled(),
            "items": all(not w.isReadOnly() for w in cells),
            "items_add": items._add_btn.isEnabled(),
            "items_del": items._table.cellWidget(0, 4).isEnabled(),
            "iva": form._iva_toggle.isEnabled(),
        }

    form.set_readonly(True)
    assert state() == dict.fromkeys(state(), False)
    form.set_readonly(False)
    assert state() == dict.fromkeys(state(), True)


# ── UI-17 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("status", ["Borrador", "Finalizado", "Aprobado"])
def test_ui17_number_field_locked_for_saved_documents(quote_editor, session, status):
    """UI-17: al abrir un documento ya guardado el campo de número es de solo lectura."""
    quote = make_quote(session, status=status, commit=True)
    quote_editor.svc.open_existing(quote.document_id)
    assert quote_editor.form._number_input.isReadOnly()


@pytest.mark.parametrize("status", ["Borrador", "Finalizado", "Aprobado"])
def test_ui17_edit_number_button_only_in_borrador(quote_editor, session, status):
    """UI-17: el número de un documento guardado solo se cambia con ✎, que aparece
    únicamente en Borrador."""
    quote = make_quote(session, status=status, commit=True)
    quote_editor.svc.open_existing(quote.document_id)
    assert quote_editor.header._edit_num_btn.isHidden() == (status != "Borrador")


# ── UI-18 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("status", "visible"),
    [
        ("Borrador", {"finalize", "delete"}),
        ("Finalizado", {"send"}),
        ("Enviado", {"approve", "reject"}),
        ("Aprobado", set()),
        ("Rechazado", set()),
    ],
)
def test_ui18_header_buttons_by_status(qtbot, status, visible):
    """UI-18: botones de acción de estado visibles según el estado."""
    from docpro_frontend.quote.views.quote_header import QuoteHeader

    header = QuoteHeader()
    qtbot.addWidget(header)
    header.set_status(status)
    buttons = {
        "finalize": header._finalize_btn, "delete": header._delete_btn, "send": header._send_btn,
        "approve": header._approve_btn, "reject": header._reject_btn,
    }
    assert {name for name, btn in buttons.items() if not btn.isHidden()} == visible


# ── UI-19 ───────────────────────────────────────────────────────────────────

@pytest.fixture
def client_section(qtbot):
    from docpro_frontend.quote.views.client_section import ClientSection

    sec = ClientSection()
    qtbot.addWidget(sec)
    sec.ruts, sec.changes = [], []
    sec.rut_entered.connect(sec.ruts.append)
    sec.client_data_changed.connect(lambda: sec.changes.append(1))
    return sec


def test_ui19_rut_entered_from_three_chars(client_section):
    """UI-19: con 1 carácter no emite; desde el 3.º emite ``rut_entered`` (ya formateado)."""
    type_text(client_section._rut_input, "1")
    assert client_section.ruts == []
    type_text(client_section._rut_input, "23")
    assert client_section.ruts[-1] == "12-3"


def test_ui19_two_typed_chars_do_not_query(client_section):
    """UI-19: 2 caracteres tecleados no bastan para consultar."""
    type_text(client_section._rut_input, "12")
    assert client_section.ruts == []


def test_ui19_fill_client_is_silent(client_section):
    """UI-19: ``fill_client`` y ``set_rut`` no emiten ``rut_entered`` ni
    ``client_data_changed`` (las señales usan ``textEdited``)."""
    client_section.fill_client(name="Otro", address="Calle 1", email="a@b.cl", phone="123")
    client_section.set_rut("11.111.111-1")
    assert client_section.ruts == [] and client_section.changes == []
    assert client_section.get_client_data()["name"] == "Otro"


# ── UI-20 ───────────────────────────────────────────────────────────────────

def _badge(ed) -> str | None:
    b = ed.client._rut_badge
    return b.text() if not b.isHidden() else None


@pytest.mark.parametrize("typed", ["12.345.678-5", "12345678-5", "123456785"])
def test_ui20_existing_rut_any_format_fills_fields(quote_editor, session, qtbot, typed):
    """UI-20: RUT existente (escrito en cualquier formato) → campos llenos y badge
    "Encontrado"."""
    client = make_client(session, rut="12.345.678-5", name="Grúas del Estrecho", email="ops@gruas.cl", commit=True)
    ed = quote_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, typed)
    data = ed.client.get_client_data()
    assert (data["name"], data["email"]) == ("Grúas del Estrecho", "ops@gruas.cl")
    assert _badge(ed) == "✓ Encontrado"
    assert ed.svc._current_client_id == client.id


def test_ui20_existing_rut_stored_without_format_is_found(quote_editor, session, qtbot):
    """UI-20: un cliente guardado con RUT sin puntos (datos antiguos) también se encuentra."""
    make_client(session, rut="12345678-5", name="Grúas del Estrecho", commit=True)
    ed = quote_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, "12.345.678-5")
    assert _badge(ed) == "✓ Encontrado"


def test_ui20_unknown_rut_shows_new_and_keeps_fields(quote_editor, qtbot):
    """UI-20: RUT inexistente → badge "Nuevo" y los campos escritos se conservan."""
    from tests.frontend.conftest import type_name

    ed = quote_editor
    ed.svc.open_new()
    type_name(qtbot, ed.client, "Cliente Escrito")
    type_rut(qtbot, ed.client, "76.100.175-2")
    assert _badge(ed) == "+ Nuevo"
    assert ed.client.get_client_data()["name"] == "Cliente Escrito"
    assert ed.svc._current_client_id is None


# ── UI-22 ───────────────────────────────────────────────────────────────────

@pytest.fixture
def new_client_dialog(qtbot):
    from docpro_frontend.quote.views.new_client_dialog import NewClientDialog

    def make(rut: str):
        dlg = NewClientDialog(rut=rut)
        qtbot.addWidget(dlg)
        saved = []
        dlg.client_saved.connect(saved.append)
        return dlg, saved

    return make


def _click_save(qtbot, dlg):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton

    btn = next(b for b in dlg.findChildren(QPushButton) if b.text() == "Crear cliente")
    qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)


def test_ui22_required_name(new_client_dialog, qtbot):
    """UI-22: sin nombre no acepta; con nombre emite ``client_saved`` con los datos y acepta."""
    from PySide6.QtWidgets import QDialog

    dlg, saved = new_client_dialog("12.345.678-5")
    assert dlg._rut["input"].isReadOnly()
    _click_save(qtbot, dlg)
    assert saved == [] and dlg.result() != QDialog.DialogCode.Accepted

    dlg._name["input"].setText("  Nueva Empresa SpA ")
    dlg._email["input"].setText("hola@nueva.cl")
    _click_save(qtbot, dlg)
    assert saved == [{"rut": "12.345.678-5", "name": "Nueva Empresa SpA", "address": None,
                      "email": "hola@nueva.cl", "phone": None}]
    assert dlg.result() == QDialog.DialogCode.Accepted


def test_ui22_invalid_rut_is_rejected(new_client_dialog, qtbot):
    """UI-22: con un RUT de DV inválido el diálogo no acepta."""
    dlg, saved = new_client_dialog("12.345.678-9")
    dlg._name["input"].setText("Empresa")
    _click_save(qtbot, dlg)
    assert saved == []


# ── UI-23 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("state", "label"),
    [("idle", ""), ("saving", "Guardando…"), ("saved", "Guardado"), ("error", "Error al guardar")],
)
def test_ui23_autosave_labels(qtbot, state, label):
    """UI-23: etiqueta de autosave por estado."""
    from docpro_frontend.quote.views.quote_header import QuoteHeader

    header = QuoteHeader()
    qtbot.addWidget(header)
    header.set_autosave_state(state)
    assert header._autosave_lbl.text() == label


def test_ui23_ctrl_s_launches_preview(quote_editor, session, qtbot, monkeypatch):
    """UI-23: Ctrl+S (atajo estándar de guardar) lanza la vista previa."""
    import importlib

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeySequence

    mod = importlib.import_module("docpro_frontend.services.quote_service")
    quote = make_quote(session, commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    renders = []
    monkeypatch.setattr(mod, "_render_pdf_preview", lambda d, s: renders.append(d))

    # Con QT_QPA_PLATFORM=offscreen no hay ventana activa y Qt no despacha atajos:
    # se verifica la combinación asociada y se dispara ``activated`` del QShortcut.
    shortcut = ed.svc._ctrl_s
    assert shortcut.key() == QKeySequence(QKeySequence.StandardKey.Save)
    assert shortcut.key().toString() == QKeySequence(Qt.Modifier.CTRL | Qt.Key.Key_S).toString()
    assert shortcut.parent() is ed.widget
    shortcut.activated.emit()
    assert renders == [quote.document_id]
