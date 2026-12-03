"""RUT en el formulario (UI-21) y fecha de emisión del informe al reabrir (UI-32)."""
from __future__ import annotations

import pytest

from tests.factories import make_client, make_rut
from tests.frontend.conftest import flush_autosave, type_name, type_rut
from tests.support import visible_texts

pytestmark = pytest.mark.ui

_WARN = r"inv[aá]lid|verificador"


def test_ui21_existing_client_with_invalid_dv_warns_without_blocking(quote_editor, session, qtbot):
    """UI-21: un RUT existente con DV inválido autocompleta el cliente y muestra
    un aviso visible, sin bloquear."""
    make_client(session, rut="11.111.111-2", name="Cliente Antiguo Ñandú", commit=True)
    ed = quote_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, "11.111.111-2")

    assert ed.client.get_client_data()["name"] == "Cliente Antiguo Ñandú"
    assert ed.svc._current_client_id is not None
    assert visible_texts(ed.client, _WARN)


def test_ui21_existing_client_valid_rut_has_no_warning(quote_editor, session, qtbot):
    """UI-21 (contraparte): un RUT válido existente autocompleta sin aviso."""
    rut = make_rut()
    make_client(session, rut=rut, name="Cliente Válido", commit=True)
    ed = quote_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, rut)

    assert ed.client.get_client_data()["name"] == "Cliente Válido"
    assert not visible_texts(ed.client, _WARN)


def test_ui21_new_rut_with_invalid_dv_shows_error(quote_editor, qtbot):
    """UI-21: un RUT nuevo con DV inválido muestra un error visible."""
    ed = quote_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, "12.345.678-9")
    assert visible_texts(ed.client, _WARN)


def test_ui32_report_issue_date_survives_reopen(report_editor, qtbot):
    """UI-32: al reabrir un informe, la fecha de emisión mostrada es la guardada, no la de hoy."""
    ed = report_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, make_rut())
    type_name(qtbot, ed.client, "Cliente Fecha")
    ed.form._meta_row.set_issue_date("2025-06-15")
    flush_autosave(ed)
    doc_id = ed.svc._doc_id
    assert doc_id is not None

    ed.svc.open_new()
    ed.svc.open_existing(doc_id)
    assert ed.form._meta_row.get_issue_date() == "2025-06-15"


def test_ui21_hint_hides_when_rut_is_cleared(quote_editor, qtbot):
    """UI-21: el error de DV desaparece al borrar el RUT (menos de 3 caracteres)."""
    ed = quote_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, "12.345.678-9")
    assert visible_texts(ed.client, _WARN)
    type_rut(qtbot, ed.client, "1")
    assert not visible_texts(ed.client, _WARN)


def test_ui21_report_new_rut_with_invalid_dv_is_not_saved(report_editor, qtbot, db_engine):
    """UI-21 / FS-08 en informes: un RUT nuevo con DV inválido no se guarda y se avisa."""
    from sqlalchemy import text

    ed = report_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, "12.345.678-9")
    type_name(qtbot, ed.client, "Cliente Inválido")
    flush_autosave(ed)
    with db_engine.connect() as con:
        assert con.execute(text("SELECT COUNT(*) FROM documents")).scalar() == 0
    assert visible_texts(ed.client, _WARN)


def test_ui21_existing_invalid_rut_still_saves(quote_editor, session, qtbot, db_engine):
    """UI-21: con un cliente existente de DV inválido, el autosave sí guarda."""
    from sqlalchemy import text

    make_client(session, rut="11.111.111-2", name="Cliente Antiguo", commit=True)
    ed = quote_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, "11.111.111-2")
    ed.svc._on_field_changed()
    flush_autosave(ed)
    with db_engine.connect() as con:
        assert con.execute(text("SELECT COUNT(*) FROM documents")).scalar() == 1
