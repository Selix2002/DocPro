"""Numeración en Ajustes y dashboard (FS-43, FS-44, UI-02, UI-65).

Regla: el contador es el próximo número; si está ocupado se asigna el primer
libre ≥ contador, y eso es lo que muestran Ajustes y el dashboard. Guardar un
contador por debajo de lo existente pide confirmación y renombra con sufijo.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text

from tests.factories import make_quote
from tests.support import label_texts, visible_texts

pytestmark = pytest.mark.ui


def _setup(session, existing=(), counter=None):
    from docpro_backend.repositories import SettingRepository

    for n in existing:
        make_quote(session, number=f"COT-{n:04d}")
    if counter is not None:
        SettingRepository(session).set("quote_number", str(counter))
    session.commit()


def _next_number():
    from docpro_backend.db.session import SessionLocal
    from docpro_backend.services.number_service import next_number

    s = SessionLocal()
    try:
        return next_number(s, "quote")
    finally:
        s.rollback()
        s.close()


def _shown(row) -> str:
    return row._next_lbl.text().removeprefix("Próxima: ")


def _numbers(db_engine):
    with db_engine.connect() as con:
        return [r[0] for r in con.execute(text("SELECT number FROM documents WHERE type='quote' ORDER BY id"))]


def _counter(db_engine):
    with db_engine.connect() as con:
        return con.execute(text("SELECT value FROM settings WHERE key='quote_number'")).scalar()


# ── FS-43 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("existing", "counter", "expected"),
    [
        pytest.param((), None, "COT-0001", id="sin-contador"),
        pytest.param((), 30, "COT-0030", id="contador-30"),
        pytest.param((5, 7), 5, "COT-0006", id="hueco"),
    ],
)
def test_fs43_shown_next_equals_assigned(settings_screen, session, existing, counter, expected):
    """FS-43: "Próxima" mostrada en Ajustes == número que se asigna; contador ausente → 1."""
    _setup(session, existing, counter)
    settings_screen.svc.load_all()

    assert _shown(settings_screen.quote_row) == expected
    assert _next_number() == expected


# ── FS-44 ───────────────────────────────────────────────────────────────────

def test_fs44_lower_counter_confirmed_renames_with_suffix(settings_screen, session, db_engine, answer_dialogs):
    """FS-44: guardar un contador por debajo de lo existente pide confirmación; al
    confirmar, los existentes ≥ contador se renombran con sufijo."""
    _setup(session, existing=(1, 2, 3), counter=4)
    settings_screen.svc.load_all()
    settings_screen.quote_row._num_input.setText("1")

    answer_dialogs.answer(answer_dialogs.ACCEPT)
    settings_screen.svc.save_all()

    assert answer_dialogs.records, "no se pidió confirmación"
    assert _numbers(db_engine) == ["COT-0001-A", "COT-0002-A", "COT-0003-A"]
    assert _next_number() == "COT-0001"


def test_fs44_lower_counter_cancelled_changes_nothing(settings_screen, session, db_engine, answer_dialogs):
    """FS-44: si se cancela la confirmación, ni el contador ni los números cambian."""
    _setup(session, existing=(1, 2, 3), counter=4)
    settings_screen.svc.load_all()
    settings_screen.quote_row._num_input.setText("1")

    answer_dialogs.answer(answer_dialogs.REJECT)
    settings_screen.svc.save_all()

    assert answer_dialogs.records, "no se pidió confirmación"
    assert _numbers(db_engine) == ["COT-0001", "COT-0002", "COT-0003"]
    assert _counter(db_engine) == "4"


def test_fs44_counter_above_existing_saves_without_confirmation(settings_screen, session, db_engine, answer_dialogs):
    """FS-44 (contraparte): un contador por encima de lo existente se guarda sin diálogo."""
    _setup(session, existing=(1, 2), counter=3)
    settings_screen.svc.load_all()
    settings_screen.quote_row._num_input.setText("10")
    settings_screen.svc.save_all()

    assert answer_dialogs.records == []
    assert _counter(db_engine) == "10"
    assert _numbers(db_engine) == ["COT-0001", "COT-0002"]


# ── UI-02 ───────────────────────────────────────────────────────────────────

def test_ui02_dashboard_next_equals_settings_next(qtbot, settings_screen, session, sync_pool):
    """UI-02: "Próxima" del dashboard == "Próxima" de Ajustes."""
    from docpro_frontend.dashboard_widget import DashboardWidget

    _setup(session, existing=(1, 2, 3), counter=10)
    dashboard = DashboardWidget()
    qtbot.addWidget(dashboard)
    dashboard.refresh()
    settings_screen.svc.load_all()

    dash = [t.removeprefix("Próxima: ") for t in label_texts(dashboard, r"^Próxima: COT-")]
    assert dash == [_shown(settings_screen.quote_row)] == ["COT-0010"]


# ── UI-65 ───────────────────────────────────────────────────────────────────

def test_ui65_counter_row_shows_counter_as_next():
    """UI-65: la fila del contador muestra el contador como "Próxima"."""
    from docpro_frontend.settings.widgets.counter_row import CounterRow

    row = CounterRow("Cotizaciones", "COT-", 30)
    try:
        assert row._next_lbl.text() == "Próxima: COT-0030"
        row._num_input.setText("7")
        assert row._next_lbl.text() == "Próxima: COT-0007"
    finally:
        row.deleteLater()


def test_ui65_lower_value_shows_rename_warning(settings_screen, session):
    """UI-65: un valor por debajo de lo existente muestra un aviso de renombrado."""
    _setup(session, existing=(1, 2, 3, 4, 5), counter=6)
    settings_screen.svc.load_all()
    row = settings_screen.quote_row
    assert not visible_texts(row, r"renombr")

    row._num_input.setText("2")
    assert visible_texts(row, r"renombr")


# ── Casos complementarios (FS-43 / FS-44 / UI-65) ───────────────────────────

def test_fs44_hole_unchanged_counter_does_not_rename(settings_screen, session, db_engine, answer_dialogs):
    """FS-44: con un hueco (COT-0005 y COT-0007, contador 5) Ajustes carga "0006";
    guardar sin tocar el contador no pide confirmación ni renombra COT-0007."""
    _setup(session, existing=(5, 7), counter=5)
    settings_screen.svc.load_all()
    assert _shown(settings_screen.quote_row) == "COT-0006"

    assert settings_screen.svc.save_all() is True
    assert answer_dialogs.records == []
    assert _numbers(db_engine) == ["COT-0005", "COT-0007"]
    assert _next_number() == "COT-0006"


def test_fs44_cancel_keeps_user_in_settings(main_window, sync_pool, session, db_engine, answer_dialogs):
    """FS-44: si se cancela el renombrado al pulsar Guardar, la app se queda en
    Ajustes con los cambios pendientes; nada se guarda."""
    _setup(session, existing=(1, 2, 3), counter=4)
    ui = main_window
    ui.dashboard.settings_requested.emit()
    ui.settings.content.company_form._name.setText("Otro nombre")
    ui.settings.content.numbering_form._quotes._num_input.setText("2")

    answer_dialogs.answer("Cancelar")
    ui.settings.save_requested.emit()

    assert answer_dialogs.titles() == ["Renombrar documentos"]
    assert ui.stack.currentWidget() is ui.settings
    assert ui.settings_svc.has_unsaved_changes()
    assert _numbers(db_engine) == ["COT-0001", "COT-0002", "COT-0003"]
    with db_engine.connect() as con:
        assert con.execute(text("SELECT name FROM company_profile")).scalar() != "Otro nombre"


def test_ui65_warning_hides_when_value_restored(settings_screen, session):
    """UI-65: el aviso de renombrado desaparece al volver al valor cargado o al
    subir por encima de lo existente."""
    _setup(session, existing=(1, 2, 3), counter=4)
    settings_screen.svc.load_all()
    row = settings_screen.quote_row
    row._num_input.setText("2")
    assert visible_texts(row, r"renombr")
    row._num_input.setText("4")
    assert not visible_texts(row, r"renombr")
    row._num_input.setText("9")
    assert not visible_texts(row, r"renombr")
