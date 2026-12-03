"""Importar informe: integración con el editor (botón, ``ReportService.apply_import``,
``ReportForm.apply_import``). BD temporal, pool síncrono y Groq simulado.
IDs IM-24 a IM-30, catálogo en ``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import text

from tests.factories import make_client, make_report, make_rut
from tests.frontend.conftest import flush_autosave, type_name, type_rut

DATA = Path(__file__).resolve().parents[2] / "data" / "report_import"
SOURCE = (DATA / "ejemplo.md").read_text(encoding="utf-8")
EXPECTED = json.loads((DATA / "ejemplo_esperado.json").read_text(encoding="utf-8"))


def _payload(**over) -> dict:
    """Payload como lo entrega ``ImportReportDialog.payload`` (sin ediciones)."""
    from docpro_backend.services import report_import as ri

    data = json.loads(json.dumps(EXPECTED))
    data.update(over)
    payload = ri.to_form_payload(ri.normalize(data))
    if not payload["sections"]:
        payload["sections"] = None
    return payload


def _root_titles(db_engine, doc_id) -> list[str]:
    with db_engine.connect() as con:
        return list(con.execute(text(
            "SELECT title FROM report_sections WHERE document_id = :d AND parent_id IS NULL "
            "ORDER BY position"), {"d": doc_id}).scalars())


def _versions(db_engine, doc_id) -> list[dict]:
    with db_engine.connect() as con:
        rows = con.execute(text(
            "SELECT snapshot_json FROM document_versions WHERE document_id = :d ORDER BY version_num"),
            {"d": doc_id}).scalars()
        return [json.loads(r) for r in rows]


@pytest.fixture
def connectivity_state():
    from docpro_frontend.services import connectivity

    mon = connectivity.monitor()
    yield mon
    mon._on_result(True)


# ── IM-24: botón ─────────────────────────────────────────────────────────────

def test_im24_button_only_in_draft_online_with_key(report_editor, enc_dir, session,
                                                   connectivity_state):
    """IM-24: «Importar desde texto» solo en Borrador; desactivado sin API key
    (se revisa al abrir) o sin conexión."""
    ed = report_editor
    ed.svc.open_new()
    assert not ed.header.import_enabled()
    assert "API key" in ed.header._import_btn.toolTip()

    enc_dir.save_groq_key("gsk_x")
    ed.svc.open_new()
    assert ed.header.import_enabled()

    connectivity_state._on_result(False)
    assert not ed.header.import_enabled()
    assert ed.header._import_btn.toolTip() == "Sin conexión a internet"
    connectivity_state._on_result(True)
    assert ed.header.import_enabled()

    report = make_report(session, status="Finalizado", commit=True)
    ed.svc.open_existing(report.document_id)
    assert not ed.header._import_btn.isVisibleTo(ed.header)


# ── IM-25: informe nuevo ─────────────────────────────────────────────────────

def test_im25_new_report_created_from_import(report_editor, db_engine):
    """IM-25: en un informe nuevo, importar con un RUT nuevo válido crea cliente
    e informe con las secciones importadas (sin las 4 por defecto), Trabajo con
    «Servicio», observaciones y fecha de emisión."""
    ed = report_editor
    ed.svc.open_new()
    rut = make_rut()
    payload = _payload(
        cliente={"rut": rut, "nombre": "Panadería Austral SpA", "direccion": "Av. España 959"},
        fecha_emision="2026-11-28",
        servicio={**EXPECTED["servicio"], "ubicacion": "Sector panadería", "fecha": "2026-11-27"},
        observaciones="Visita coordinada con el encargado.",
    )
    ed.svc.apply_import(payload)

    doc_id = ed.svc._doc_id
    assert doc_id is not None
    assert ed.client._rut_badge.text().endswith("Nuevo")
    assert _root_titles(db_engine, doc_id) == [
        "Trabajo efectuado",
        "Equipo N.º 1 — Mesón refrigerador N.º 7",
        "Equipo N.º 2 — Mesón refrigerador N.º 10",
        "Equipo N.º 3 — Vitrina refrigerada vertical N.º 14 (congelador)",
        "Alcance del informe",
        "Observaciones",
    ]
    with db_engine.connect() as con:
        client = con.execute(text("SELECT name, address FROM clients WHERE rut = :r"), {"r": rut}).one()
        ctx = con.execute(text(
            "SELECT content_json FROM report_sections WHERE document_id = :d AND title = 'Trabajo efectuado'"),
            {"d": doc_id}).scalar()
        issue = con.execute(text("SELECT issue_date FROM reports WHERE document_id = :d"), {"d": doc_id}).scalar()
    assert tuple(client) == ("Panadería Austral SpA", "Av. España 959")
    assert json.loads(ctx) == {
        "local": "Sector panadería", "fecha": "2026-11-27",
        "tipo_equipo": "Equipos de refrigeración comercial",
        "servicio": EXPECTED["servicio"]["descripcion"],
    }
    assert issue == "2026-11-28"
    assert len(_versions(db_engine, doc_id)) == 1   # solo la v1 de creación


# ── IM-26: informe existente ─────────────────────────────────────────────────

def test_im26_existing_report_saves_version_before_replacing(report_editor, session, db_engine):
    """IM-26: en un informe existente se guarda una versión con el contenido
    anterior antes de reemplazar las secciones; el cliente no cambia (mismo
    RUT, sin búsqueda) y al salir se versiona lo importado."""
    report = make_report(session, sections=[
        {"title": "Antecedentes", "content": "Contenido anterior."},
        {"title": "Trabajos", "content": "Limpieza."},
    ], commit=True)
    doc_id = report.document_id
    ed = report_editor
    ed.svc.open_existing(doc_id)
    before = len(_versions(db_engine, doc_id))

    ed.svc.apply_import(_payload())

    versions = _versions(db_engine, doc_id)
    assert len(versions) == before + 1
    assert "Antecedentes" in json.dumps(versions[-1], ensure_ascii=False)
    assert _root_titles(db_engine, doc_id)[1:] == [s["titulo"] for s in EXPECTED["secciones"]]
    with db_engine.connect() as con:
        client_id = con.execute(text("SELECT client_id FROM documents WHERE id = :d"), {"d": doc_id}).scalar()
        n_clients = con.execute(text("SELECT COUNT(*) FROM clients")).scalar()
    assert client_id == report.client_id and n_clients == 1
    assert ed.svc._session_dirty

    ed.svc.end_session()
    assert len(_versions(db_engine, doc_id)) == before + 2
    assert "Alcance del informe" in json.dumps(_versions(db_engine, doc_id)[-1], ensure_ascii=False)


def test_im27_rut_lookup_finishes_before_autosave(report_editor, session, db_engine):
    """IM-27: importar en un informe existente el RUT de otro cliente guardado
    lo reasigna a ese cliente (no crea uno nuevo): la búsqueda termina antes
    del autosave."""
    report = make_report(session, commit=True)
    other = make_client(session, name="Supermercado Los Andes Ltda.", commit=True)
    ed = report_editor
    ed.svc.open_existing(report.document_id)

    ed.svc.apply_import(_payload(cliente={"rut": other.rut, "nombre": "Supermercado Los Andes Ltda."}))

    assert ed.svc._current_client_id == other.id
    assert ed.client._rut_badge.text().endswith("Encontrado")
    with db_engine.connect() as con:
        client_id = con.execute(text("SELECT client_id FROM documents WHERE id = :d"),
                                {"d": report.document_id}).scalar()
        n_clients = con.execute(text("SELECT COUNT(*) FROM clients")).scalar()
        original = con.execute(text("SELECT rut, name FROM clients WHERE id = :i"),
                               {"i": report.client_id}).one()
    assert client_id == other.id and n_clients == 2
    # Con el id viejo, un autosave previo a la búsqueda habría pisado al cliente original.
    assert tuple(original) == (report.client_rut, report.client_name)


# ── IM-28: sin RUT ───────────────────────────────────────────────────────────

def test_im28_new_report_without_rut_is_not_saved(report_editor, db_engine):
    """IM-28: informe nuevo sin RUT ni en el texto ni en el formulario → se llena
    el formulario pero no se guarda nada (el diálogo ya lo avisó)."""
    ed = report_editor
    ed.svc.open_new()
    ed.svc.apply_import(_payload())

    assert ed.svc._doc_id is None
    assert [s["title"] for s in ed.form._sections_list.get_data()] == [
        s["titulo"] for s in EXPECTED["secciones"]]
    with db_engine.connect() as con:
        assert con.execute(text("SELECT COUNT(*) FROM documents")).scalar() == 0

    # Al completar el RUT y el nombre, el autosave normal crea el informe.
    type_rut(None, ed.client, make_rut())
    type_name(None, ed.client, "Cliente después")
    flush_autosave(ed)
    assert ed.svc._doc_id is not None
    assert "Alcance del informe" in _root_titles(db_engine, ed.svc._doc_id)


# ── IM-29: null no borra ─────────────────────────────────────────────────────

def test_im29_form_null_keeps_values_and_no_duplicate_extras(report_editor):
    """IM-29: ``ReportForm.apply_import``: ``None`` no borra (cliente, Trabajo,
    fecha); los campos extra no se duplican al importar dos veces; ``sections``
    ``None`` mantiene las actuales."""
    ed = report_editor
    ed.svc.open_new()
    form = ed.form
    form._client.set_rut("76.123.456-0")
    form._client.set_client_fields("Actual SpA", "Calle 1", None, None)
    form._trabajo.set_data({"local": "Bodega", "fecha": "2026-01-05", "equipment_type": "",
                            "extra_fields": [{"label": "Marca", "value": "Kendal"}]})
    form._meta_row.set_issue_date("2026-01-06")

    ed.svc._loading = True
    form.apply_import(_payload())
    form.apply_import(_payload())
    ed.svc._loading = False

    assert form.get_client_data()["rut"] == "76.123.456-0"
    assert form.get_client_data()["name"] == "Actual SpA"
    data = form.get_data()
    assert data["issue_date"] == "2026-01-06"
    assert data["trabajo"]["local"] == "Bodega" and data["trabajo"]["fecha"] == "2026-01-05"
    assert data["trabajo"]["equipment_type"] == "Equipos de refrigeración comercial"
    assert data["trabajo"]["extra_fields"] == [
        {"label": "Marca", "value": "Kendal"},
        {"label": "Servicio", "value": EXPECTED["servicio"]["descripcion"]},
    ]
    n = len(data["sections"])
    form.apply_import(_payload(secciones=[]))
    assert len(form.get_data()["sections"]) == n

    current, filled = form.import_current()
    assert current["client.name"] == "Actual SpA" and current["trabajo.service"]
    assert filled == n


# ── IM-30: flujo completo desde el botón ─────────────────────────────────────

def test_im30_button_dialog_apply_end_to_end(report_editor, fake_groq, online, enc_dir,
                                             db_engine, monkeypatch):
    """IM-30: botón → diálogo (Groq simulado) → «Aplicar» → informe guardado.
    Cancelar el diálogo no cambia nada."""
    from docpro_frontend.report.views.import_dialog import ImportReportDialog

    enc_dir.save_groq_key("gsk_x")
    rut = make_rut()
    reply = json.loads(json.dumps(EXPECTED))
    reply["cliente"] = {"rut": rut, "nombre": "Panadería Austral SpA"}
    fake_groq.default_reply = json.dumps(reply, ensure_ascii=False)
    seen = {}

    def fake_exec(dlg, apply=True):
        seen["current"], seen["count"] = dict(dlg._current), dlg._section_count
        dlg.set_text(SOURCE)
        dlg.interpret()
        if apply:
            dlg._apply_btn.click()
        else:
            dlg.reject()
        return dlg.result()

    ed = report_editor
    ed.svc.open_new()
    monkeypatch.setattr(ImportReportDialog, "exec", lambda dlg: fake_exec(dlg, apply=False))
    ed.header._import_btn.click()
    assert ed.svc._doc_id is None
    assert [s["title"] for s in ed.form._sections_list.get_data()][0] == "Antecedentes"
    assert seen["count"] == 0 and seen["current"]["client.phone"] == ""

    monkeypatch.setattr(ImportReportDialog, "exec", fake_exec)
    ed.header._import_btn.click()
    assert ed.svc._doc_id is not None
    assert ed.client.get_client_data()["name"] == "Panadería Austral SpA"
    assert _root_titles(db_engine, ed.svc._doc_id)[-1] == "Alcance del informe"
