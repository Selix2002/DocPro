"""BV-03 (y FS-16): al terminar una sesión de edición con cambios se crea una
versión; sin cambios, ninguna.

Salir del editor (decisión confirmada) = "← Volver", abrir otro documento desde
el editor y cerrar la app. Se ejercita sobre la ventana completa
(``build_window``) con pool síncrono.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import text

from tests.factories import make_quote, make_report
from tests.frontend.conftest import flush_autosave, set_quote_obs


def _count(db_engine, doc_id) -> int:
    with db_engine.connect() as con:
        return con.execute(text("SELECT COUNT(*) FROM document_versions WHERE document_id = :i"), {"i": doc_id}).scalar()


def _seed(session, kind):
    a = (make_quote(session) if kind == "quote" else make_report(session)).document_id
    b = (make_quote(session) if kind == "quote" else make_report(session)).document_id
    session.commit()
    return a, b


def _svc(ui, kind):
    return ui.quote_svc if kind == "quote" else ui.report_svc


def _edit(ui, kind):
    svc = _svc(ui, kind)
    if kind == "quote":
        set_quote_obs(svc._form, "Cambio hecho en esta sesión de edición")
    else:
        svc._form._obs.setPlainText("Cambio hecho en esta sesión de edición")
    flush_autosave(SimpleNamespace(svc=svc))


def _exit_back(ui, kind, other):
    _svc(ui, kind)._on_back()


def _exit_open_other(ui, kind, other):
    _svc(ui, kind).open_existing(other)


def _exit_close_app(ui, kind, other):
    ui.window.close()


EXITS = [
    pytest.param(_exit_back, id="volver"),
    pytest.param(_exit_open_other, id="abrir-otro"),
    pytest.param(_exit_close_app, id="cerrar-app"),
]


@pytest.mark.parametrize("kind", ["quote", "report"])
@pytest.mark.parametrize("exit_editor", EXITS)
def test_bv03_exit_with_changes_adds_one_version(main_window, sync_pool, session, db_engine, kind, exit_editor):
    """BV-03 / FS-16: sesión de edición con cambios (autosave incluido) + salir → +1
    versión, creada al salir (durante la sesión no se versiona)."""
    a, b = _seed(session, kind)
    ui = main_window
    _svc(ui, kind).open_existing(a)
    before = _count(db_engine, a)

    _edit(ui, kind)
    assert _count(db_engine, a) == before, "el autosave no debe versionar"
    exit_editor(ui, kind, b)
    assert _count(db_engine, a) == before + 1


@pytest.mark.parametrize("kind", ["quote", "report"])
@pytest.mark.parametrize("exit_editor", EXITS)
def test_bv03_exit_without_changes_adds_no_version(main_window, sync_pool, session, db_engine, kind, exit_editor):
    """BV-03 / FS-16: abrir y salir sin cambios → +0 versiones."""
    a, b = _seed(session, kind)
    ui = main_window
    _svc(ui, kind).open_existing(a)
    before = _count(db_engine, a)

    exit_editor(ui, kind, b)
    assert _count(db_engine, a) == before
