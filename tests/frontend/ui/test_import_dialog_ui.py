"""Importar informe: diálogo de dos pasos (``ImportReportDialog``) con Groq
simulado, BD temporal y pool síncrono. IDs IM-18 a IM-23, catálogo en
``tests/IDS_NUEVOS.md``. La integración con el editor se prueba aparte."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.ui

DATA = Path(__file__).resolve().parents[2] / "data" / "report_import"
SOURCE = (DATA / "ejemplo.md").read_text(encoding="utf-8")
EXPECTED = json.loads((DATA / "ejemplo_esperado.json").read_text(encoding="utf-8"))

EMPTY_CURRENT = {
    "client.rut": "", "client.name": "", "client.address": "", "client.email": "",
    "client.phone": "", "issue_date": "2026-12-03", "trabajo.local": "",
    "trabajo.fecha": "2026-12-03", "trabajo.equipment_type": "", "trabajo.service": "",
}


def _reply(**over) -> str:
    data = json.loads(json.dumps(EXPECTED))
    for key, value in over.items():
        data[key] = value
    return json.dumps(data, ensure_ascii=False)


@pytest.fixture
def env(fake_groq, online, sync_pool, db_engine, enc_dir):
    enc_dir.save_groq_key("gsk_x")
    return fake_groq


@pytest.fixture
def make_dialog(qtbot):
    def make(current=None, section_count=0):
        from docpro_frontend.report.views.import_dialog import ImportReportDialog

        dlg = ImportReportDialog(current or dict(EMPTY_CURRENT), section_count)
        qtbot.addWidget(dlg)
        return dlg
    return make


def _tree_texts(dlg) -> list[str]:
    tree = dlg._tree
    return [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]


def test_im18_paste_page_counter_and_button(make_dialog):
    """IM-18: «Interpretar» se activa con texto y se desactiva sobre el límite
    (el contador lo muestra)."""
    from docpro_backend.services.report_import import MAX_INPUT_CHARS

    dlg = make_dialog()
    assert dlg.current_page() == 0
    assert not dlg._interpret_btn.isEnabled()
    dlg.set_text("Informe breve")
    assert dlg._interpret_btn.isEnabled()
    assert dlg._counter.text() == "13 / 30.000 caracteres"
    dlg.set_text("x" * (MAX_INPUT_CHARS + 1))
    assert not dlg._interpret_btn.isEnabled()
    assert "30.001" in dlg._counter.text()


def test_im19_interpret_shows_review(env, make_dialog):
    """IM-19: interpretar → paso 2 con la tabla (actual vs propuesto, fechas
    dd/mm/aaaa, cambios en negrita), el árbol numerado como el PDF y el aviso
    de reemplazo. Con el fixture solo falta el RUT."""
    env.default_reply = _reply(fecha_emision="2026-03-15")
    dlg = make_dialog(section_count=2)
    dlg.set_text(SOURCE)
    dlg.interpret()

    assert dlg.current_page() == 1
    assert dlg.proposed_cell("issue_date").text() == "15/03/2026"
    assert dlg.proposed_cell("issue_date").font().bold()
    assert dlg.proposed_cell("trabajo.equipment_type").text() == "Equipos de refrigeración comercial"
    assert dlg.proposed_cell("trabajo.local").text() == ""
    assert "se mantiene" in dlg.proposed_cell("trabajo.local").toolTip()

    assert _tree_texts(dlg) == [
        "1.  Equipo N.º 1 — Mesón refrigerador N.º 7",
        "2.  Equipo N.º 2 — Mesón refrigerador N.º 10",
        "3.  Equipo N.º 3 — Vitrina refrigerada vertical N.º 14 (congelador)",
        "4.  Alcance del informe",
    ]
    first = dlg._tree.topLevelItem(0)
    assert first.isExpanded()
    sub = first.child(0)
    assert sub.text(0) == "1.1.  Inspección técnica   (2)"
    assert not sub.isExpanded()
    assert sub.child(0).text(0).startswith("1.  Se inspecciona el equipo")

    assert dlg._warnings.text() == "⚠  Sin RUT el informe no se guardará"
    assert dlg._replace_note.text() == (
        "Se reemplazarán 2 secciones actuales por 4 secciones. Antes se guarda una versión del informe.")


@pytest.mark.parametrize("setup, fragment", [
    ("no_key", "No hay una API key de Groq"),
    ("rate_limit", "Inténtalo de nuevo en 42 s"),
    ("invalid", "no devolvió un resultado válido"),
])
def test_im20_errors_stay_on_paste_page(fake_groq, online, sync_pool, db_engine, enc_dir,
                                        make_dialog, setup, fragment):
    """IM-20: sin key, 429 o JSON inválido → mensaje en el paso 1, el texto se
    conserva y se puede volver a intentar."""
    if setup != "no_key":
        enc_dir.save_groq_key("gsk_x")
    if setup == "rate_limit":
        fake_groq.default_reply = fake_groq.rate_limit_error("42")
    elif setup == "invalid":
        fake_groq.default_reply = "no es json"
    dlg = make_dialog()
    dlg.set_text("Texto del informe")
    dlg.interpret()

    assert dlg.current_page() == 0
    assert not dlg._error.isHidden() and fragment in dlg._error.text()
    assert dlg._text.toPlainText() == "Texto del informe"
    assert dlg._interpret_btn.isEnabled() and not dlg._text.isReadOnly()


def test_im21_apply_returns_payload_with_edits(env, make_dialog):
    """IM-21: «Aplicar» entrega el payload con lo editado: fecha dd/mm → ISO,
    vacío → None (no cambia), RUT canónico. Una fecha inválida bloquea."""
    env.default_reply = _reply(servicio={"ubicacion": "Panadería", "descripcion": "Inspección"})
    dlg = make_dialog()
    dlg.set_text(SOURCE)
    dlg.interpret()

    dlg.proposed_cell("trabajo.fecha").setText("31/02/2026")
    dlg._apply_btn.click()
    assert dlg.result() == 0 and dlg.payload() is None
    assert "no es una fecha válida en Fecha del servicio" in dlg._review_error.text()

    dlg.proposed_cell("trabajo.fecha").setText("14/03/2026")
    dlg.proposed_cell("trabajo.local").setText("")
    dlg.proposed_cell("client.rut").setText("76123456-0")
    dlg._apply_btn.click()

    payload = dlg.payload()
    assert dlg.result() == 1
    assert payload["trabajo"] == {"local": None, "fecha": "2026-03-14", "equipment_type": None,
                                  "service": "Inspección"}
    assert payload["client"]["rut"] == "76.123.456-0"
    assert len(payload["sections"]) == 4
    assert payload["sections"][3]["title"] == "Alcance del informe"


def test_im22_existing_client_data_wins(env, make_dialog, session):
    """IM-22: el RUT propuesto es de un cliente guardado → se proponen sus
    datos y una nota avisa que la IA leyó otro nombre; sin aviso de RUT."""
    from tests.factories import make_client

    make_client(session, rut="76.123.456-0", name="Supermercado Los Andes Ltda.",
                email="compras@losandes.cl", commit=True)
    env.default_reply = _reply(cliente={"rut": "76123456-0", "nombre": "Super Andes",
                                        "email": None, "telefono": None, "direccion": None})
    dlg = make_dialog()
    dlg.set_text(SOURCE)
    dlg.interpret()

    assert dlg.proposed_cell("client.rut").text() == "76.123.456-0"
    assert dlg.proposed_cell("client.name").text() == "Supermercado Los Andes Ltda."
    assert dlg.proposed_cell("client.email").text() == "compras@losandes.cl"
    assert "«Supermercado Los Andes Ltda.», un cliente ya guardado" in dlg._warnings.text()
    assert "figura como «Super Andes»" in dlg._warnings.text()
    assert "Sin RUT" not in dlg._warnings.text()


def test_im23_no_sections_keeps_current_and_back_button(env, make_dialog):
    """IM-23: sin secciones en la respuesta → ``sections`` None y aviso de que
    se mantienen (la fidelidad avisa lo omitido); con RUT en el formulario no hay
    aviso de RUT; «← Editar
    texto» vuelve al paso 1 con el texto; un resultado tardío tras cerrar se ignora."""
    env.default_reply = _reply(secciones=[], observaciones="Equipo sin placa.")
    dlg = make_dialog(current={**EMPTY_CURRENT, "client.rut": "76.123.456-0"}, section_count=3)
    dlg.set_text(SOURCE)
    dlg.interpret()

    assert dlg._replace_note.text().startswith("No se encontraron secciones")
    assert _tree_texts(dlg) == ["Observaciones"]
    assert "Sin RUT" not in dlg._warnings.text()
    assert "palabras del texto" in dlg._warnings.text()   # la fidelidad avisa lo omitido

    back = next(b for b in dlg.findChildren(type(dlg._apply_btn)) if b.text() == "← Editar texto")
    back.click()
    assert dlg.current_page() == 0 and dlg._text.toPlainText() == SOURCE

    dlg.interpret()
    dlg._apply_btn.click()
    assert dlg.payload()["sections"] is None
    assert dlg.payload()["observations"] == "Equipo sin placa."

    late = make_dialog()
    late.reject()
    late.set_text(SOURCE)
    late._busy = False
    late.interpret()
    assert late.current_page() == 0


def test_im31_retry_reinterprets_same_text(env, make_dialog):
    """IM-31: «Reintentar» en la revisión vuelve a interpretar el mismo texto
    con más temperatura (otra lectura) y reemplaza la revisión; descarta lo
    editado en la tabla."""
    env.replies["llama-3.3-70b-versatile"] = [
        _reply(fecha_emision="2026-03-15"),
        _reply(fecha_emision="2026-03-16", secciones=EXPECTED["secciones"][:2]),
    ]
    dlg = make_dialog()
    dlg.set_text(SOURCE)
    dlg.interpret()
    dlg.proposed_cell("client.name").setText("Editado a mano")
    assert dlg._retry_btn.isVisibleTo(dlg) and dlg._retry_btn.text() == "↻  Reintentar"

    dlg._retry_btn.click()

    assert dlg.current_page() == 1
    assert [c["kwargs"]["temperature"] for c in env.calls] == [0.1, 0.5]
    assert [c["messages"][1]["content"] for c in env.calls] == [SOURCE.strip()] * 2
    assert dlg.proposed_cell("issue_date").text() == "16/03/2026"
    assert dlg.proposed_cell("client.name").text() == ""
    assert len(_tree_texts(dlg)) == 2
    assert dlg._retry_btn.isEnabled() and dlg._apply_btn.isEnabled() and dlg._table.isEnabled()


def test_im31b_failed_retry_keeps_previous_review(env, make_dialog):
    """IM-31: si «Reintentar» falla (todos los modelos), el error se muestra en
    la revisión y se conserva la interpretación anterior, que se puede aplicar."""
    dlg = make_dialog()
    dlg.set_text(SOURCE)
    env.default_reply = _reply(fecha_emision="2026-03-15")
    dlg.interpret()

    env.default_reply = env.rate_limit_error("30")
    dlg.retry()

    assert dlg.current_page() == 1
    assert not dlg._review_error.isHidden() and "30 s" in dlg._review_error.text()
    assert dlg._error.isHidden()
    assert dlg.proposed_cell("issue_date").text() == "15/03/2026"
    assert len(_tree_texts(dlg)) == 4

    dlg._apply_btn.click()
    assert dlg.payload()["issue_date"] == "2026-03-15"
