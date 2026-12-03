"""Editor de informes: secciones (UI-30), trabajo efectuado y observaciones
(UI-31) y encabezado (UI-33)."""
from __future__ import annotations

import pytest

from tests.support import type_text

pytestmark = pytest.mark.ui


@pytest.fixture
def sections(qtbot):
    from docpro_frontend.report.views.sections_list import SectionsList

    wgt = SectionsList()
    qtbot.addWidget(wgt)
    wgt.set_data([])
    return wgt


def _titles(sections) -> list[tuple[int, str]]:
    return [(s["position"], s["title"]) for s in sections.get_data()]


def _click(qtbot, btn):
    from PySide6.QtCore import Qt

    qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)


# ── UI-30 ───────────────────────────────────────────────────────────────────

def test_ui30_add_remove_and_reorder_sections(sections, qtbot):
    """UI-30: agregar, eliminar y reordenar secciones; posiciones consecutivas y
    ▲/▼ deshabilitados en los extremos."""
    for title in ("Diagnóstico", "Trabajos", "Recomendaciones"):
        with qtbot.waitSignal(sections.field_changed, timeout=1000):
            _click(qtbot, sections._add_btn)
        type_text(sections._blocks[-1]._title_edit, title)
    assert _titles(sections) == [(1, "Diagnóstico"), (2, "Trabajos"), (3, "Recomendaciones")]
    first, _, last = sections._blocks
    assert not first._up_btn.isEnabled() and not last._down_btn.isEnabled()

    with qtbot.waitSignal(sections.field_changed, timeout=1000):
        _click(qtbot, last._up_btn)
    assert _titles(sections) == [(1, "Diagnóstico"), (2, "Recomendaciones"), (3, "Trabajos")]
    assert [b._num_label.text() for b in sections._blocks] == ["1", "2", "3"]
    assert not sections._blocks[-1]._down_btn.isEnabled() and sections._blocks[1]._down_btn.isEnabled()

    _click(qtbot, sections._blocks[0]._down_btn)
    assert _titles(sections) == [(1, "Recomendaciones"), (2, "Diagnóstico"), (3, "Trabajos")]

    from PySide6.QtWidgets import QPushButton

    delete = next(b for b in sections._blocks[1].findChildren(QPushButton) if b.toolTip() == "Eliminar sección")
    with qtbot.waitSignal(sections.field_changed, timeout=1000):
        _click(qtbot, delete)
    assert _titles(sections) == [(1, "Recomendaciones"), (2, "Trabajos")]
    assert not sections._blocks[0]._up_btn.isEnabled() and not sections._blocks[1]._down_btn.isEnabled()


def test_ui30_add_and_remove_subsections_keep_consecutive_positions(sections, qtbot):
    """UI-30: subsecciones agregadas y eliminadas → posiciones 1..n consecutivas."""
    from PySide6.QtWidgets import QPushButton

    block = sections.add_section("Trabajos")
    for i in range(3):
        with qtbot.waitSignal(sections.field_changed, timeout=1000):
            _click(qtbot, block._add_sub_btn)
        type_text(block._subsections[-1]._title_edit, f"Sub {i + 1}")
    subs = block.get_data()["subsections"]
    assert [(s["position"], s["title"]) for s in subs] == [(1, "Sub 1"), (2, "Sub 2"), (3, "Sub 3")]

    middle = block._subsections[1]
    delete = [b for b in middle.findChildren(QPushButton) if b.text() in ("✕", "×")]
    assert len(delete) == 1
    with qtbot.waitSignal(sections.field_changed, timeout=1000):
        _click(qtbot, delete[0])
    subs = block.get_data()["subsections"]
    assert [(s["position"], s["title"]) for s in subs] == [(1, "Sub 1"), (2, "Sub 3")]


def test_ui30_set_data_roundtrip(sections):
    """UI-30: ``set_data`` → ``get_data`` conserva títulos, contenido y subsecciones."""
    data = [
        {"title": "Diagnóstico", "content": "Falla en rodamiento", "subsections": [
            {"title": "Medición", "content": "Vibración 7 mm/s"},
        ]},
        {"title": "Recomendaciones", "content": None, "subsections": []},
    ]
    sections.set_data(data)
    got = sections.get_data()
    assert [(s["position"], s["title"], s["content"]) for s in got] == [
        (1, "Diagnóstico", "Falla en rodamiento"), (2, "Recomendaciones", None),
    ]
    assert got[0]["subsections"] == [{"position": 1, "title": "Medición", "content": "Vibración 7 mm/s"}]


def test_ui30_reorder_subsections(sections, qtbot):
    """UI-30: las subsecciones se reordenan (interfaz mínima supuesta:
    ``SubsectionCard.move_up_requested`` / ``move_down_requested``, como en SectionBlock)."""
    block = sections.add_section("Trabajos")
    block.add_subsection("A")
    block.add_subsection("B")
    block._subsections[1].move_up_requested.emit()
    subs = block.get_data()["subsections"]
    assert [(s["position"], s["title"]) for s in subs] == [(1, "B"), (2, "A")]


# ── UI-31 ───────────────────────────────────────────────────────────────────

@pytest.fixture
def trabajo(qtbot):
    from docpro_frontend.report.views.trabajo_section import TrabajoSection

    wgt = TrabajoSection()
    qtbot.addWidget(wgt)
    return wgt


def test_ui31_trabajo_fixed_and_extra_fields(trabajo, qtbot):
    """UI-31: campos fijos (local, fecha, tipo de equipo) y extra (agregar, editar, quitar)."""
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QPushButton

    type_text(trabajo._local_input, "Planta Sur")
    type_text(trabajo._equipment_input, "Compresor Atlas")
    trabajo._fecha.setDate(QDate(2026, 11, 20))
    add = next(b for b in trabajo.findChildren(QPushButton) if b.text() == "+ Agregar campo")
    for label, value in (("Horómetro", "1200 h"), ("Técnico", "J. Soto")):
        with qtbot.waitSignal(trabajo.field_changed, timeout=1000):
            _click(qtbot, add)
        row = trabajo._extra_rows[-1]
        row["label"].setText(label)
        type_text(row["value"], value)

    data = trabajo.get_data()
    assert (data["local"], data["fecha"], data["equipment_type"]) == ("Planta Sur", "2026-11-20", "Compresor Atlas")
    assert data["extra_fields"] == [{"label": "Horómetro", "value": "1200 h"}, {"label": "Técnico", "value": "J. Soto"}]

    first_delete = trabajo._extra_rows[0]["widget"].findChild(QPushButton)
    with qtbot.waitSignal(trabajo.field_changed, timeout=1000):
        _click(qtbot, first_delete)
    assert trabajo.get_data()["extra_fields"] == [{"label": "Técnico", "value": "J. Soto"}]

    trabajo.set_readonly(True)
    assert trabajo._local_input.isReadOnly() and not trabajo._fecha.isEnabled()
    assert trabajo._extra_rows[0]["value"].isReadOnly()


def test_ui31_trabajo_set_data_roundtrip(trabajo):
    """UI-31: ``set_data`` → ``get_data`` conserva campos fijos y extra."""
    data = {"local": "Bodega 3", "fecha": "2026-10-05", "equipment_type": "Grupo electrógeno",
            "extra_fields": [{"label": "Serie", "value": "GX-77"}]}
    trabajo.set_data(data)
    assert trabajo.get_data() == data


def test_ui31_observations_optional_on_off(report_editor, qtbot):
    """UI-31: Observaciones es opcional: apagado por defecto (``None``); al activarla
    emite ``field_changed`` y su texto se incluye; ``reset`` la vuelve a apagar."""
    from PySide6.QtWidgets import QPushButton

    form = report_editor.form
    report_editor.svc.open_new()
    assert form.get_data()["observations"] is None
    assert not form._obs_active_frame.isVisibleTo(form)

    activate = [b for b in form._obs_inactive_widget.findChildren(QPushButton)]
    assert len(activate) == 1
    with qtbot.waitSignal(form.field_changed, timeout=1000):
        _click(qtbot, activate[0])
    assert form._obs_active_frame.isVisibleTo(form) and not form._obs_inactive_widget.isVisibleTo(form)
    form._obs.setPlainText("Equipo queda operativo")
    assert form.get_data()["observations"] == "Equipo queda operativo"

    form.reset()
    assert form.get_data()["observations"] is None
    assert form._obs_inactive_widget.isVisibleTo(form)


# ── UI-33 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("status", "visible"),
    [
        ("Borrador", {"finalize", "delete"}),
        ("Finalizado", {"send"}),
        ("Enviado", set()),
        ("Aprobado", set()),
        ("Rechazado", set()),
    ],
)
def test_ui33_report_header_buttons_by_status(qtbot, status, visible):
    """UI-33: misma matriz que UI-18, sin aprobar/rechazar (los informes no los tienen)."""
    from docpro_frontend.report.views.report_header import ReportHeader

    header = ReportHeader()
    qtbot.addWidget(header)
    header.set_status(status)
    buttons = {"finalize": header._finalize_btn, "delete": header._delete_btn, "send": header._send_btn}
    assert {name for name, btn in buttons.items() if not btn.isHidden()} == visible
    assert not hasattr(header, "_approve_btn") and not hasattr(header, "_reject_btn")


def test_ui30_subsection_move_buttons_follow_position(sections):
    """UI-30: ▲ deshabilitado en la primera subsección y ▼ en la última; al mover,
    los botones se recalculan."""
    block = sections.add_section("Trabajos")
    for t in ("A", "B", "C"):
        block.add_subsection(t)
    subs = block._subsections
    assert not subs[0]._up_btn.isEnabled() and subs[0]._down_btn.isEnabled()
    assert not subs[2]._down_btn.isEnabled()

    subs[0].move_down_requested.emit()
    assert [s["title"] for s in block.get_data()["subsections"]] == ["B", "A", "C"]
    assert not block._subsections[0]._up_btn.isEnabled()
    assert block._subsections[1]._up_btn.isEnabled()
