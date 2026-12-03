"""Fixtures de pantallas del frontend: editores de cotización e informe y Ajustes,
sobre la BD temporal, con pool síncrono, Gmail simulado y WeasyPrint simulado."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests.support import type_text


def _editor(qtbot, widget_cls, service_cls, gmail):
    widget = widget_cls()
    qtbot.addWidget(widget)
    svc = service_cls(widget, gmail.service)
    editor = SimpleNamespace(widget=widget, svc=svc, form=widget.form, header=widget.header)
    editor.client = widget.form.client_section
    return editor


@pytest.fixture
def quote_editor(qtbot, db_engine, sync_pool, fake_gmail, fake_weasyprint):
    from docpro_frontend.quote.views.quote_widget import QuoteWidget
    from docpro_frontend.services.quote_service import QuoteService

    editor = _editor(qtbot, QuoteWidget, QuoteService, fake_gmail)
    yield editor
    editor.svc._autosave_timer.stop()


@pytest.fixture
def quote_editor_async(qtbot, db_engine, fake_gmail, fake_weasyprint):
    """Como ``quote_editor`` pero con el ``QThreadPool`` real (para carreras)."""
    from PySide6.QtCore import QThreadPool

    from docpro_frontend.quote.views.quote_widget import QuoteWidget
    from docpro_frontend.services.quote_service import QuoteService

    editor = _editor(qtbot, QuoteWidget, QuoteService, fake_gmail)
    yield editor
    editor.svc._autosave_timer.stop()
    QThreadPool.globalInstance().waitForDone(10_000)


@pytest.fixture
def report_editor(qtbot, db_engine, sync_pool, fake_gmail, fake_weasyprint):
    from docpro_frontend.report.views.report_widget import ReportWidget
    from docpro_frontend.services.report_service import ReportService

    editor = _editor(qtbot, ReportWidget, ReportService, fake_gmail)
    yield editor
    editor.svc._autosave_timer.stop()


@pytest.fixture
def settings_screen(qtbot, db_engine, sync_pool, isolated_env):
    """``SettingsWidget`` + ``SettingsService`` (sin ``load_all`` todavía: el test
    prepara la BD y luego llama a ``screen.svc.load_all()``)."""
    from docpro_frontend.services.settings_service import SettingsService
    from docpro_frontend.settings.views.settings_widget import SettingsWidget

    widget = SettingsWidget()
    qtbot.addWidget(widget)
    svc = SettingsService(widget)
    numbering = widget.content.numbering_form
    return SimpleNamespace(
        widget=widget,
        svc=svc,
        numbering=numbering,
        quote_row=numbering._quotes,
        report_row=numbering._reports,
    )


def type_rut(qtbot, client_section, rut: str) -> None:
    """Escribe el RUT como un usuario (textEdited → rut_entered en cada tecla)."""
    client_section._rut_input.clear()
    type_text(client_section._rut_input, rut)


def type_name(qtbot, client_section, name: str) -> None:
    client_section._name["input"].clear()
    type_text(client_section._name["input"], name)


def set_quote_obs(form, text: str) -> None:
    """Escribe ``text`` en la primera subsección de observaciones de la cotización
    (v1.0.5+: tarjetas ``ObsSubsectionCard``); la crea si no hay ninguna. Emite
    ``field_changed`` igual que al escribir a mano."""
    if not form._obs_cards:
        form._add_obs_card()
    form._obs_cards[0]._body.setPlainText(text)


def quote_obs_text(db_engine, doc_id: int | None = None) -> str | None:
    """Contenido de la primera subsección guardada en ``quotes.observations_json``."""
    import json

    from sqlalchemy import text as sql

    query = "SELECT observations_json FROM quotes" + (" WHERE document_id = :i" if doc_id else "")
    with db_engine.connect() as con:
        raw = con.execute(sql(query), {"i": doc_id} if doc_id else {}).scalar()
    return json.loads(raw)[0]["content"] if raw else None


def flush_autosave(editor) -> None:
    """Ejecuta el autosave ya, sin esperar los 800 ms del timer."""
    editor.svc._autosave_timer.stop()
    editor.svc._do_autosave()
