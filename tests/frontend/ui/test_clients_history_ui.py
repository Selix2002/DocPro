"""Clientes (UI-40, UI-41, UI-42) e historial (UI-50), dentro del dashboard."""
from __future__ import annotations

import pytest
from sqlalchemy import text

from tests.factories import make_client, make_quote, make_report
from tests.support import visible_texts

pytestmark = pytest.mark.ui


@pytest.fixture
def dashboard(qtbot, db_engine, sync_pool):
    from docpro_frontend.dashboard_widget import DashboardWidget

    wgt = DashboardWidget()
    qtbot.addWidget(wgt)
    return wgt


def _click(qtbot, btn):
    from PySide6.QtCore import Qt

    qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)


def _spy_load(monkeypatch, service):
    calls = []
    original = service.load

    def spy(**kw):
        calls.append(kw)
        return original(**kw)

    monkeypatch.setattr(service, "load", spy)
    return calls


def _pagination_buttons(bar):
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QPushButton

    # La barra recrea sus botones con deleteLater(): se procesan los borrados pendientes.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    btns = bar.findChildren(QPushButton)
    prev = next(b for b in btns if b.text().startswith("←"))
    nxt = next(b for b in btns if b.text().endswith("→"))
    return prev, nxt


# ── UI-40 ───────────────────────────────────────────────────────────────────

def test_ui40_toggle_grid_and_list(dashboard, qtbot, session, monkeypatch):
    """UI-40: alternar grid/lista cambia la vista y recarga con su tamaño de página."""
    for _ in range(3):
        make_client(session)
    session.commit()
    dashboard._on_tab_changed("Clientes")
    clients = dashboard._clients_wgt
    calls = _spy_load(monkeypatch, dashboard._clients_service)
    assert clients._stack.currentIndex() == 0

    _click(qtbot, clients._filter_bar._list_btn)
    assert clients._stack.currentIndex() == 1
    assert calls[-1]["page_size"] == 15 and calls[-1]["page"] == 0
    _click(qtbot, clients._filter_bar._grid_btn)
    assert clients._stack.currentIndex() == 0
    assert calls[-1]["page_size"] == 12


def test_ui40_filter_reloads_with_params(dashboard, qtbot, session, monkeypatch):
    """UI-40: escribir en el filtro (debounce 300 ms) → ``load(params)`` con la
    búsqueda, en la página 0; la grilla muestra solo los clientes que coinciden."""
    from docpro_frontend.clients.widgets.client_card import ClientCard

    make_client(session, name="Hidráulica Austral")
    make_client(session, name="Eléctrica Norte")
    session.commit()
    dashboard._on_tab_changed("Clientes")
    dashboard._clients_page = 3
    calls = _spy_load(monkeypatch, dashboard._clients_service)
    clients = dashboard._clients_wgt

    clients._filter_bar._search.setText("Austral")
    qtbot.waitUntil(lambda: len(calls) == 1, timeout=2000)
    assert calls[0] == {"page": 0, "search": "Austral", "sort": "Más reciente", "page_size": 12}
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # tarjetas viejas (deleteLater)
    names = [c._name_lbl.text() for c in clients._grid.findChildren(ClientCard) if c._client_id]
    assert "Hidráulica Austral" in names and "Eléctrica Norte" not in names


def test_ui40_pagination_disabled_at_edges(dashboard, qtbot, session, monkeypatch):
    """UI-40: "← Anterior" deshabilitado en la primera página y "Siguiente →" en la
    última; al pulsar se carga la página pedida."""
    for _ in range(14):
        make_client(session)
    session.commit()
    dashboard._on_tab_changed("Clientes")
    bar = dashboard._clients_wgt._pagination
    prev, nxt = _pagination_buttons(bar)
    assert not prev.isEnabled() and nxt.isEnabled()

    calls = _spy_load(monkeypatch, dashboard._clients_service)
    _click(qtbot, nxt)
    assert calls[-1]["page"] == 1
    prev, nxt = _pagination_buttons(bar)
    assert prev.isEnabled() and not nxt.isEnabled()


# ── UI-41 ───────────────────────────────────────────────────────────────────

def _fill(dlg, rut=None, name=None, email=None):
    from tests.support import type_text

    if rut is not None:
        dlg._rut["input"].clear()
        type_text(dlg._rut["input"], rut)
    if name is not None:
        dlg._name["input"].setText(name)
    if email is not None:
        dlg._email["input"].setText(email)


def _handler(fill_kw, seen):
    def handler(dlg):
        seen.append(dlg)
        _fill(dlg, **fill_kw)
        dlg._on_save()
        return dlg.result()

    return handler


def _clients(db_engine):
    with db_engine.connect() as con:
        return con.execute(text("SELECT rut, name, email FROM clients ORDER BY id")).all()


def test_ui41_create_client(dashboard, db_engine, answer_dialogs):
    """UI-41: crear cliente desde el diálogo (RUT formateado al escribir)."""
    from docpro_frontend.clients.views.client_form_dialog import ClientFormDialog

    seen = []
    answer_dialogs.handle(ClientFormDialog, _handler({"rut": "123456785", "name": "Nuevo SpA", "email": "a@b.cl"}, seen))
    dashboard._clients_wgt.new_client_requested.emit()
    assert seen[0]._rut["input"].text() == "12.345.678-5"
    assert _clients(db_engine) == [("12.345.678-5", "Nuevo SpA", "a@b.cl")]


def test_ui41_edit_client_keeps_rut(dashboard, session, db_engine, answer_dialogs):
    """UI-41: editar cliente: RUT de solo lectura, el resto se actualiza."""
    from docpro_frontend.clients.views.client_form_dialog import ClientFormDialog

    client = make_client(session, rut="12.345.678-5", name="Antiguo", commit=True)
    seen = []
    answer_dialogs.handle(ClientFormDialog, _handler({"name": "Renombrado", "email": "nuevo@x.cl"}, seen))
    dashboard._clients_wgt.edit_requested.emit(client.id, {"rut": client.rut, "name": client.name})
    assert seen[0]._rut["input"].isReadOnly()
    assert _clients(db_engine) == [("12.345.678-5", "Renombrado", "nuevo@x.cl")]


@pytest.mark.parametrize("typed", ["12.345.678-5", "12345678-5", "123456785"])
def test_ui41_duplicate_rut_any_format_shows_error(dashboard, session, db_engine, answer_dialogs, typed):
    """UI-41: un RUT ya existente (escrito en cualquier formato) muestra un error y
    no crea otro cliente."""
    from docpro_frontend.clients.views.client_form_dialog import ClientFormDialog

    make_client(session, rut="12.345.678-5", name="Existente", commit=True)
    answer_dialogs.handle(ClientFormDialog, _handler({"rut": typed, "name": "Duplicado"}, []))
    answer_dialogs.answer("Cerrar")
    dashboard._clients_wgt.new_client_requested.emit()
    assert "No se pudo completar la operación" in answer_dialogs.titles()
    assert [r[1] for r in _clients(db_engine)] == ["Existente"]


def test_ui41_invalid_dv_is_rejected(dashboard, db_engine, answer_dialogs):
    """UI-41: un RUT con DV inválido no se acepta."""
    from docpro_frontend.clients.views.client_form_dialog import ClientFormDialog

    answer_dialogs.handle(ClientFormDialog, _handler({"rut": "12.345.678-9", "name": "DV Malo"}, []))
    dashboard._clients_wgt.new_client_requested.emit()
    assert _clients(db_engine) == []


def test_ui41_edit_client_with_legacy_invalid_rut_saves(dashboard, session, db_engine, answer_dialogs):
    """UI-41: un cliente antiguo con DV inválido se puede seguir editando (el RUT
    es de solo lectura y no se revalida)."""
    from docpro_frontend.clients.views.client_form_dialog import ClientFormDialog

    client = make_client(session, rut="11.111.111-2", name="Antiguo", commit=True)
    answer_dialogs.handle(ClientFormDialog, _handler({"name": "Renombrado"}, []))
    dashboard._clients_wgt.edit_requested.emit(client.id, {"rut": client.rut, "name": client.name})
    assert [r[:2] for r in _clients(db_engine)] == [("11.111.111-2", "Renombrado")]


def test_ui41_malformed_rut_warns(dashboard, db_engine, answer_dialogs):
    """UI-41: un RUT con formato inválido muestra "RUT inválido" y no se guarda."""
    from docpro_frontend.clients.views.client_form_dialog import ClientFormDialog

    answer_dialogs.handle(ClientFormDialog, _handler({"rut": "1-", "name": "Formato Malo"}, []))
    dashboard._clients_wgt.new_client_requested.emit()
    assert "RUT inválido" in answer_dialogs.titles()
    assert _clients(db_engine) == []


# ── UI-42 ───────────────────────────────────────────────────────────────────

def _card(qtbot, **row):
    from docpro_frontend.clients.widgets.client_card import ClientCard

    card = ClientCard()
    qtbot.addWidget(card)
    base = {"client_id": 5, "name": "Ferretería Ñandú", "rut": "12.345.678-5", "email": None,
            "phone": None, "doc_count": 2, "created_at_label": "hoy"}
    base.update(row)
    card.set_data(base)
    return card


def test_ui42_new_quote_button_emits_client_id(qtbot):
    """UI-42: "Nueva cotización" emite el id del cliente; el dashboard lo reenvía
    como ``create_quote_for_client(id)``."""
    from PySide6.QtWidgets import QPushButton

    card = _card(qtbot)
    btn = next(b for b in card.findChildren(QPushButton) if b.text() == "Nueva cotización")
    with qtbot.waitSignal(card.new_doc_clicked, timeout=1000) as blocker:
        _click(qtbot, btn)
    assert blocker.args == [5]


def test_ui42_dashboard_forwards_create_quote_for_client(dashboard, qtbot, session):
    """UI-42: desde la grilla del dashboard, el botón llega a ``create_quote_for_client``."""
    from PySide6.QtWidgets import QPushButton

    from docpro_frontend.clients.widgets.client_card import ClientCard

    client = make_client(session, commit=True)
    dashboard._on_tab_changed("Clientes")
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    card = next(c for c in dashboard._clients_wgt._grid.findChildren(ClientCard) if c._client_id == client.id)
    btn = next(b for b in card.findChildren(QPushButton) if b.text() == "Nueva cotización")
    with qtbot.waitSignal(dashboard.create_quote_for_client, timeout=1000) as blocker:
        _click(qtbot, btn)
    assert blocker.args == [client.id]


def test_ui42_invalid_rut_badge(qtbot):
    """UI-42: una tarjeta con RUT de DV inválido muestra un badge "RUT inválido"."""
    card = _card(qtbot, rut="12.345.678-9")
    assert visible_texts(card, r"RUT inválido")


def test_ui42_valid_rut_has_no_badge(qtbot):
    """UI-42: con RUT válido no hay badge de RUT inválido."""
    card = _card(qtbot)
    assert visible_texts(card, r"RUT inválido") == []


# ── UI-50 ───────────────────────────────────────────────────────────────────

def _seed(session, n_quotes=4, n_reports=3):
    client = make_client(session, name="Historial SpA")
    quotes = [make_quote(session, client=client) for _ in range(n_quotes)]
    reports = [make_report(session, client=client) for _ in range(n_reports)]
    session.commit()
    return quotes, reports


def test_ui50_filters_go_back_to_page_zero(dashboard, qtbot, session, monkeypatch):
    """UI-50: estando en otra página, cambiar un filtro vuelve a la página 0."""
    _seed(session)
    dashboard._on_tab_changed("Historial")
    history = dashboard._history_wgt
    calls = _spy_load(monkeypatch, dashboard._history_service)

    history.page_changed.emit(1)
    assert calls[-1]["page"] == 1 and dashboard._history_page == 1
    _click(qtbot, history._filter_bar._type_btns["report"])
    assert calls[-1]["page"] == 0 and calls[-1]["type_filter"] == "report"
    assert dashboard._history_page == 0
    _click(qtbot, history._filter_bar._status_btns["Borrador"])
    assert calls[-1]["page"] == 0 and calls[-1]["status_filter"] == "Borrador"


def test_ui50_pagination(dashboard, qtbot, session):
    """UI-50: 7 documentos con 5 por página → 2 páginas; extremos deshabilitados."""
    from docpro_frontend.history.widgets.history_row import HistoryRow

    _seed(session)
    dashboard._on_tab_changed("Historial")
    history = dashboard._history_wgt
    from PySide6.QtCore import QCoreApplication, QEvent

    def rows():
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # filas viejas (deleteLater)
        return history._table.findChildren(HistoryRow)

    assert len(rows()) == 5
    prev, nxt = _pagination_buttons(history._pagination)
    assert not prev.isEnabled() and nxt.isEnabled()

    _click(qtbot, nxt)
    qtbot.waitUntil(lambda: len(rows()) == 2, timeout=2000)
    prev, nxt = _pagination_buttons(history._pagination)
    assert prev.isEnabled() and not nxt.isEnabled()


@pytest.mark.parametrize("kind", ["quote", "report"])
def test_ui50_row_opens_document_with_type(dashboard, qtbot, session, kind):
    """UI-50: clic en una fila → ``document_opened(id, 'cot'/'inf')``."""
    from PySide6.QtCore import Qt

    from docpro_frontend.history.widgets.history_row import HistoryRow

    quotes, reports = _seed(session, n_quotes=1, n_reports=1)
    target = (quotes if kind == "quote" else reports)[0]
    dashboard._on_tab_changed("Historial")
    row = next(r for r in dashboard._history_wgt._table.findChildren(HistoryRow) if r._doc_id == target.document_id)
    with qtbot.waitSignal(dashboard.document_opened, timeout=1000) as blocker:
        qtbot.mouseClick(row, Qt.MouseButton.LeftButton)
    assert blocker.args == [target.document_id, "cot" if kind == "quote" else "inf"]
