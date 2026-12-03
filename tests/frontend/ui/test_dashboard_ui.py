"""Dashboard: botones y tabs (UI-01) y desplegable de búsqueda (UI-03)."""
from __future__ import annotations

import pytest

from tests.factories import make_client, make_quote, make_report


@pytest.fixture
def dashboard(qtbot, db_engine, sync_pool):
    from docpro_frontend.dashboard_widget import DashboardWidget

    wgt = DashboardWidget()
    qtbot.addWidget(wgt)
    return wgt


def _button(widget, text_start: str):
    from PySide6.QtWidgets import QPushButton

    found = [b for b in widget.findChildren(QPushButton) if b.text().strip().lstrip("+↑ ").startswith(text_start)]
    assert len(found) == 1, [b.text() for b in widget.findChildren(QPushButton)]
    return found[0]


# ── UI-01 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("text", "signal"),
    [
        ("Nueva cotización", "new_quote_requested"),
        ("Nuevo informe", "new_report_requested"),
        ("Importar PDF", "import_pdf_requested"),
    ],
)
def test_ui01_action_buttons_emit_signals(dashboard, qtbot, text, signal):
    """UI-01: los botones de nueva cotización / nuevo informe / importar emiten su señal."""
    from PySide6.QtCore import Qt

    with qtbot.waitSignal(getattr(dashboard, signal), timeout=1000):
        qtbot.mouseClick(_button(dashboard, text), Qt.MouseButton.LeftButton)


def test_ui01_settings_button_emits_signal(dashboard, qtbot):
    """UI-01: el botón de Ajustes (⚙) emite ``settings_requested``."""
    from PySide6.QtCore import Qt

    with qtbot.waitSignal(dashboard.settings_requested, timeout=1000):
        qtbot.mouseClick(_button(dashboard, "⚙"), Qt.MouseButton.LeftButton)


@pytest.mark.parametrize(("tab", "index"), [("Historial", 1), ("Clientes", 2), ("Inicio", 0)])
def test_ui01_tabs_switch_view(dashboard, qtbot, session, tab, index):
    """UI-01: las tabs cambian la vista del cuerpo y emiten ``tab_changed(nombre)``."""
    from PySide6.QtCore import Qt

    make_quote(session, commit=True)
    if tab == "Inicio":
        qtbot.mouseClick(_button(dashboard, "Clientes"), Qt.MouseButton.LeftButton)
    with qtbot.waitSignal(dashboard.tab_changed, timeout=1000) as blocker:
        qtbot.mouseClick(_button(dashboard, tab), Qt.MouseButton.LeftButton)
    assert blocker.args == [tab]
    assert dashboard._body_stack.currentIndex() == index


# ── UI-03 ───────────────────────────────────────────────────────────────────

def test_ui03_dropdown_shows_rows_and_emits_type(qtbot):
    """UI-03: el desplegable muestra una fila por resultado y al activarla emite
    ``(doc_id, 'cot'/'inf')``."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

    from docpro_frontend.header.widgets.search_dropdown import SearchDropdown

    win = QWidget()
    qtbot.addWidget(win)
    field = QLineEdit(win)
    QVBoxLayout(win).addWidget(field)
    win.show()
    drop = SearchDropdown(win, field)
    results = [
        {"doc_id": 7, "doc_type": "cot", "number": "COT-0007", "client_name": "Alfa", "status": "Borrador"},
        {"doc_id": 9, "doc_type": "inf", "number": "IT-0009", "client_name": "Beta", "status": "Enviado"},
    ]
    drop.show_results(results)
    assert drop.isVisible() and len(drop._rows) == 2

    with qtbot.waitSignal(drop.result_selected, timeout=1000) as blocker:
        qtbot.mouseClick(drop._rows[1], Qt.MouseButton.LeftButton)
    assert blocker.args == [9, "inf"]

    drop.show_results(results)
    drop.navigate(+1)
    with qtbot.waitSignal(drop.result_selected, timeout=1000) as blocker:
        drop.activate_selected()
    assert blocker.args == [7, "cot"]

    drop.show_results([])
    assert drop._rows == [] and drop.isHidden()


def test_ui03_typing_in_dashboard_search_opens_document(dashboard, qtbot, session):
    """UI-03: escribir en el buscador del dashboard → resultados → clic →
    ``document_opened(id, tipo)`` con el tipo correcto."""
    from PySide6.QtCore import Qt

    client = make_client(session, name="Turbinas Australes")
    quote = make_quote(session, client=client)
    report = make_report(session, client=client)
    session.commit()

    dashboard.show()
    qtbot.waitExposed(dashboard)
    drop_ready = lambda: getattr(dashboard, "_search_drop", None) is not None and len(dashboard._search_drop._rows) == 2  # noqa: E731
    dashboard._header.search_field.setText("Australes")
    qtbot.waitUntil(drop_ready, timeout=3000)

    by_type = {row.result["doc_type"]: row for row in dashboard._search_drop._rows}
    assert set(by_type) == {"cot", "inf"}
    with qtbot.waitSignal(dashboard.document_opened, timeout=1000) as blocker:
        qtbot.mouseClick(by_type["inf"], Qt.MouseButton.LeftButton)
    assert blocker.args == [report.document_id, "inf"]
    assert by_type["cot"].result["doc_id"] == quote.document_id
