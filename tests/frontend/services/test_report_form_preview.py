"""Vista previa del informe sin guardar: se genera desde el formulario aunque
falten el RUT, el nombre u otro dato obligatorio. IDs VP-01 a VP-05, catálogo en
``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import text

from tests.factories import make_report
from tests.frontend.conftest import type_name

DATA = Path(__file__).resolve().parents[2] / "data" / "report_import"
EXPECTED = json.loads((DATA / "ejemplo_esperado.json").read_text(encoding="utf-8"))


def _spy_preview(ed, monkeypatch) -> list[str]:
    loaded: list[str] = []
    monkeypatch.setattr(ed.widget.preview, "load_pdf", lambda path: loaded.append(Path(path).name))
    return loaded


def _documents(db_engine) -> int:
    with db_engine.connect() as con:
        return con.execute(text("SELECT COUNT(*) FROM documents")).scalar()


def test_vp01_form_preview_model_matches_saved_structure():
    """VP-01: el modelo armado desde el formulario sigue las reglas del guardado:
    «Trabajo efectuado» de contexto, subsecciones con su padre, observaciones
    aparte, títulos vacíos → «Sin título»; el PDF numera 1 / 1.1 / 2."""
    from docpro_backend.services.pdf_service import _build_sections_tree, _split_observations
    from docpro_frontend.services.report_service import _form_preview_model

    model = _form_preview_model(
        {"number": "IT-0007", "issue_date": "2026-12-03",
         "trabajo": {"local": "Bodega", "fecha": "2026-12-01", "equipment_type": "",
                     "extra_fields": [{"label": "Servicio", "value": "Revisión"}]},
         "sections": [
             {"position": 1, "title": "Equipo 1", "content": None, "subsections": [
                 {"position": 1, "title": "Inspección", "content": "Uno\nDos"}]},
             {"position": 2, "title": "", "content": "Suelto", "subsections": []},
         ],
         "observations": "Nota final"},
        {"rut": "", "name": "", "address": None, "email": None, "phone": None},
    )
    assert model.number == "IT-0007" and model.client_rut == "" and model.issue_date == "2026-12-03"
    observations, rest = _split_observations(model.sections)
    assert observations == "Nota final"
    tree = _build_sections_tree(rest)
    assert [n["section"].title for n in tree] == ["Trabajo efectuado", "Equipo 1", "Sin título"]
    assert tree[0]["is_context"] and tree[0]["content_json_parsed"] == {
        "local": "Bodega", "fecha": "2026-12-01", "servicio": "Revisión"}
    assert [tree[1]["number"], tree[1]["children"][0]["number"], tree[2]["number"]] == ["1", "1.1", "2"]


def test_vp02_ctrl_s_without_rut_renders_from_form(report_editor, db_engine, monkeypatch):
    """VP-02: informe nuevo sin RUT ni nombre → Ctrl+S genera la vista previa
    con lo escrito y no guarda nada."""
    ed = report_editor
    ed.svc.open_new()
    loaded = _spy_preview(ed, monkeypatch)
    ed.form._sections_list.set_data([{"title": "Diagnóstico", "content": "Compresor sin compresión"}])

    ed.svc._on_ctrl_s()

    assert loaded and loaded[-1].startswith("preview_form_")
    from docpro_backend.services import pdf_service
    assert "Compresor sin compresión" in pdf_service.HTML.last_html
    assert ed.svc._doc_id is None and _documents(db_engine) == 0
    assert not ed.svc._preview_locked


def test_vp03_editing_without_rut_refreshes_preview(report_editor, db_engine, monkeypatch):
    """VP-03: sin RUT, editar programa la vista previa desde el formulario (mismo
    retardo que el autosave); el autosave no corre."""
    ed = report_editor
    ed.svc.open_new()
    loaded = _spy_preview(ed, monkeypatch)
    type_name(None, ed.client, "Cliente sin RUT")

    assert ed.svc._form_preview_timer.isActive()
    assert not ed.svc._autosave_timer.isActive()
    ed.svc._form_preview_timer.timeout.emit()
    assert loaded[-1].startswith("preview_form_")
    from docpro_backend.services import pdf_service
    assert "Cliente sin RUT" in pdf_service.HTML.last_html
    assert _documents(db_engine) == 0


def test_vp04_import_without_rut_shows_preview(report_editor, db_engine, monkeypatch):
    """VP-04: importar sin RUT en un informe nuevo genera la vista previa con
    las secciones importadas aunque no se guarde."""
    from docpro_backend.services import pdf_service, report_import as ri

    ed = report_editor
    ed.svc.open_new()
    loaded = _spy_preview(ed, monkeypatch)
    ed.svc.apply_import(ri.to_form_payload(ri.normalize(EXPECTED)))

    assert loaded[-1].startswith("preview_form_")
    assert "Alcance del informe" in pdf_service.HTML.last_html
    assert _documents(db_engine) == 0


def test_vp05_saved_report_ctrl_s_renders_from_db(report_editor, session, monkeypatch):
    """VP-05: con el informe guardado y RUT/nombre completos, Ctrl+S sigue
    usando lo guardado; si se borra el nombre (ya no se puede guardar), usa el
    formulario."""
    report = make_report(session, commit=True)
    ed = report_editor
    ed.svc.open_existing(report.document_id)
    loaded = _spy_preview(ed, monkeypatch)

    ed.svc._on_ctrl_s()
    assert loaded[-1].startswith(f"preview_{report.document_id}_")

    type_name(None, ed.client, "")
    ed.svc._on_ctrl_s()
    assert loaded[-1].startswith("preview_form_")
