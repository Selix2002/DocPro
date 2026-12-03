"""Autosave del editor de informes (FS-30) y conversión de secciones (FS-33)."""
from __future__ import annotations

import json

from sqlalchemy import text

from tests.factories import make_rut
from tests.frontend.conftest import flush_autosave, type_name, type_rut


def _apply(sections, trabajo=None):
    """Llama a ``_apply_sections`` y devuelve los ``SectionInput`` generados."""
    from docpro_frontend.services.report_service import _apply_sections

    captured = []
    _apply_sections(None, 1, sections, lambda s, d, inputs: captured.extend(inputs) or inputs, trabajo)
    return captured


# ── FS-30 ───────────────────────────────────────────────────────────────────

def test_fs30_autosave_creates_client_and_report_with_trabajo(report_editor, qtbot, db_engine):
    """FS-30: el autosave crea cliente + informe, con "Trabajo efectuado" como sección
    raíz en position=0 y sus datos en ``content_json``."""
    ed = report_editor
    ed.svc.open_new()
    rut = make_rut()
    type_rut(qtbot, ed.client, rut)
    type_name(qtbot, ed.client, "Minera Ñirehuao")
    ed.form._trabajo.set_data({"local": "Planta Cabo Negro", "fecha": "2026-11-28", "equipment_type": "Bomba"})
    ed.form._sections_list.set_data([{"title": "Diagnóstico", "content": "Rodamiento dañado"}])
    flush_autosave(ed)

    with db_engine.connect() as con:
        client = con.execute(text("SELECT id FROM clients WHERE rut = :r"), {"r": rut}).scalar()
        doc = con.execute(text("SELECT id, type, client_id FROM documents")).one()
        trabajo = con.execute(
            text("SELECT parent_id, position, content_json FROM report_sections WHERE title = 'Trabajo efectuado'")
        ).one()
        titles = [r[0] for r in con.execute(text("SELECT title FROM report_sections ORDER BY position"))]
    assert doc[1:] == ("report", client)
    assert ed.svc._doc_id == doc[0]
    assert trabajo[:2] == (None, 0)
    assert json.loads(trabajo[2]) == {"local": "Planta Cabo Negro", "fecha": "2026-11-28", "tipo_equipo": "Bomba"}
    assert titles[0] == "Trabajo efectuado" and "Diagnóstico" in titles


# ── FS-33 ───────────────────────────────────────────────────────────────────

def test_fs33_subsections_get_their_parent():
    """FS-33: cada subsección referencia el temp_id de su sección padre."""
    inputs = _apply([
        {"position": 1, "title": "A", "content": "a", "subsections": [{"position": 1, "title": "A.1", "content": "x"}]},
        {"position": 2, "title": "B", "content": "b", "subsections": [{"position": 1, "title": "B.1", "content": "y"}]},
    ])
    by_title = {i.title: i for i in inputs}
    assert by_title["A"].parent_temp_id is None
    assert by_title["A.1"].parent_temp_id == by_title["A"].temp_id
    assert by_title["B.1"].parent_temp_id == by_title["B"].temp_id


def test_fs33_extra_fields_to_snake_case():
    """FS-33: las etiquetas de campos extra pasan a snake_case en ``content_json``."""
    inputs = _apply([], {"local": "", "fecha": "", "equipment_type": "",
                         "extra_fields": [{"label": "Marca Equipo", "value": "Grundfos"},
                                          {"label": "Sin valor", "value": ""}]})
    ctx = json.loads(inputs[0].content_json)
    assert ctx == {"marca_equipo": "Grundfos"}
    assert (inputs[0].title, inputs[0].position) == ("Trabajo efectuado", 0)


def test_fs33_extra_field_named_fecha_does_not_overwrite_fixed_fecha():
    """FS-33: un campo extra llamado "Fecha" no pisa la fecha fija del trabajo
    (ninguno de los dos valores se pierde)."""
    inputs = _apply([], {"local": "Taller", "fecha": "2026-11-30", "equipment_type": "",
                         "extra_fields": [{"label": "Fecha", "value": "entrega 2026-12-15"}]})
    ctx = json.loads(inputs[0].content_json)
    assert ctx["fecha"] == "2026-11-30"
    assert "entrega 2026-12-15" in ctx.values()


def test_fs33_duplicate_positions_keep_hierarchy(session):
    """FS-33: dos secciones con la misma ``position`` no confunden los temp_id: cada
    subsección queda bajo su propio padre en la BD."""
    from docpro_backend.services import report_service
    from docpro_frontend.services.report_service import _apply_sections

    from tests.factories import make_report

    doc_id = make_report(session, with_trabajo=False).document_id
    _apply_sections(session, doc_id, [
        {"position": 1, "title": "A", "content": "", "subsections": [{"position": 1, "title": "A.1", "content": ""}]},
        {"position": 1, "title": "B", "content": "", "subsections": [{"position": 1, "title": "B.1", "content": ""}]},
    ], report_service.update_sections)
    session.flush()

    rows = session.execute(text("SELECT id, parent_id, title FROM report_sections WHERE document_id = :i"), {"i": doc_id}).all()
    title_of = {r[0]: r[2] for r in rows}
    parent = {r[2]: title_of.get(r[1]) for r in rows}
    assert parent == {"A": None, "A.1": "A", "B": None, "B.1": "B"}


def test_fs33_repeated_extra_labels_keep_all_values():
    """FS-33: dos campos extra con la misma etiqueta conservan ambos valores."""
    inputs = _apply([], {"local": "", "fecha": "", "equipment_type": "",
                         "extra_fields": [{"label": "Marca", "value": "Grundfos"},
                                          {"label": "Marca", "value": "WEG"}]})
    ctx = json.loads(inputs[0].content_json)
    assert ctx == {"marca": "Grundfos", "marca_2": "WEG"}
