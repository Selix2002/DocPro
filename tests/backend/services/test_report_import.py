"""Importar informe desde texto libre — parte pura (``report_import``): parseo,
normalización, fidelidad y conversión al formulario. IDs IM-*, catálogo en
``tests/IDS_NUEVOS.md``. La llamada a Groq y el diálogo se prueban aparte."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from docpro_backend.services import report_import as ri
from docpro_backend.services.report_import import ReportImportError

DATA = Path(__file__).resolve().parents[2] / "data" / "report_import"
SOURCE = (DATA / "ejemplo.md").read_text(encoding="utf-8")
EXPECTED = (DATA / "ejemplo_esperado.json").read_text(encoding="utf-8")


def _resp(**over) -> str:
    base = {"cliente": {}, "servicio": {}, "secciones": [], "observaciones": None,
            "advertencias": []}
    base.update(over)
    return json.dumps(base, ensure_ascii=False)


# ── IM-01: fixture completo ──────────────────────────────────────────────────

def test_im01_example_fixture_imports_without_warnings():
    """IM-01: la respuesta ideal para ``ejemplo.md`` pasa sin advertencias; la
    nota de cierre queda última; el anexo fotográfico no exige sus números."""
    rep = ri.process_response(EXPECTED, SOURCE)

    assert rep.all_warnings() == []
    assert rep.fidelity.coverage == pytest.approx(1.0)
    assert [s["title"] for s in rep.sections] == [
        "Equipo N.º 1 — Mesón refrigerador N.º 7",
        "Equipo N.º 2 — Mesón refrigerador N.º 10",
        "Equipo N.º 3 — Vitrina refrigerada vertical N.º 14 (congelador)",
        "Alcance del informe",
    ]
    assert [s["title"] for s in rep.sections[2]["subsections"]] == [
        "Inspección técnica", "Problema encontrado", "Recomendación de reparación",
        "Observaciones técnicas",
    ]

    payload = ri.to_form_payload(rep)
    first = payload["sections"][0]
    assert first["content"] == ""
    rec = first["subsections"][2]["content"].split("\n")
    assert rec[0] == "Efectuar mantenimiento general del equipo, considerando: limpieza y soplado del condensador."
    assert len(rec) == 6
    assert payload["trabajo"] == {
        "local": None, "fecha": None,
        "equipment_type": "Equipos de refrigeración comercial",
        "service": rep.service["description"],
    }
    assert payload["client"] == dict.fromkeys(("rut", "name", "address", "email", "phone"))
    assert payload["issue_date"] is None and payload["observations"] is None


def test_im01b_prompt_example_obeys_its_own_rules():
    """IM-01: el ejemplo sintético del prompt pasa el proceso completo sin
    advertencias (si el ejemplo se desalinea de las reglas, la IA aprende mal)."""
    rep = ri.process_response(json.dumps(ri._EXAMPLE_OUTPUT), ri._EXAMPLE_INPUT)
    assert rep.all_warnings() == []
    assert rep.sections[-1]["title"] == "Alcance del informe"
    assert ri._EXAMPLE_INPUT in ri.SYSTEM_PROMPT


# ── IM-02: numeración y viñetas ──────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("1. Inspección técnica", "Inspección técnica"),
    ("1\\. Inspección técnica", "Inspección técnica"),
    ("2) Problema", "Problema"),
    ("(3) Problema", "Problema"),
    ("1.2. Mediciones", "Mediciones"),
    ("a) Limpieza", "Limpieza"),
    ("* Limpieza del condensador.", "Limpieza del condensador."),
    ("- Limpieza", "Limpieza"),
    ("• Limpieza", "Limpieza"),
    ("### Equipo N.º 1", "Equipo N.º 1"),
    ("**Equipo** con falta de mantenimiento", "Equipo con falta de mantenimiento"),
    ("1. - Limpieza", "Limpieza"),
    ("Texto en\n dos líneas", "Texto en dos líneas"),
    # Contenido que empieza con números: no es numeración.
    ("24 horas fuera de servicio", "24 horas fuera de servicio"),
    ("1,4 kg de R410A", "1,4 kg de R410A"),
    ("18.000 BTU/h", "18.000 BTU/h"),
    ("2.5 m de cañería", "2.5 m de cañería"),
    ("2.5 HP compresor", "2.5 HP compresor"),
    ("1.2 Mediciones", "1.2 Mediciones"),   # ambiguo con datos: se deja
    ("-20 °C en la cámara", "-20 °C en la cámara"),
    ("N.º 14 vitrina", "N.º 14 vitrina"),
])
def test_im02_strip_marker(raw, expected):
    """IM-02: se quita numeración y viñetas residuales, nunca un dato."""
    assert ri.strip_marker(raw) == expected


# ── IM-03: normalización ─────────────────────────────────────────────────────

def test_im03_normalize_cleans_structure():
    """IM-03: títulos sin numeración ni «:»; ítems vacíos, subsecciones y
    secciones vacías descartadas; ítem suelto como texto; números a texto;
    observaciones en lista → una línea por ítem."""
    rep = ri.normalize(json.loads(_resp(
        cliente={"rut": None, "nombre": "  Panadería Sur  ", "telefono": 966140966, "email": ""},
        secciones=[
            {"titulo": "1. Equipo A:", "items": ["1. Uno", "", "  ", "• Dos"],
             "subsecciones": [{"titulo": "", "items": []}, {"titulo": "Problema:", "items": "Solo uno"}]},
            {"titulo": "", "items": [], "subsecciones": []},
            {"titulo": None, "items": ["Sin título"]},
        ],
        observaciones=["- Primera", "", "Segunda"],
        advertencias=["Fecha ambigua"],
    )))
    assert rep.client["name"] == "Panadería Sur"
    assert rep.client["phone"] == "966140966"
    assert rep.client["email"] is None
    assert rep.sections == [
        {"title": "Equipo A", "items": ["Uno", "Dos"],
         "subsections": [{"title": "Problema", "items": ["Solo uno"]}]},
        {"title": "", "items": ["Sin título"], "subsections": []},
    ]
    assert rep.observations == "Primera\nSegunda"
    assert rep.ai_warnings == ["Fecha ambigua"]


def test_im03b_observations_as_text_and_missing_keys():
    """IM-03: observaciones como texto con viñetas; claves ausentes = null."""
    rep = ri.normalize({"observaciones": "1. Una\n\n2. Otra"})
    assert rep.observations == "Una\nOtra"
    assert rep.sections == [] and rep.issue_date is None
    assert set(rep.client.values()) == {None} and set(rep.service.values()) == {None}
    assert ri.normalize({"observaciones": "  "}).observations is None


# ── IM-04: fechas ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, iso", [
    ("2026-10-21", "2026-10-21"),
    ("21/10/2026", "2026-10-21"),
    ("1/3/2026", "2026-03-01"),
    ("21-10-2026", "2026-10-21"),
    ("21.10.2026", "2026-10-21"),
    ("20 de octubre de 2026", "2026-10-20"),
    ("20 de Octubre, 2026", "2026-10-20"),
    ("5 de setiembre 2026", "2026-09-05"),
    ("31/02/2026", None),
    ("2026-13-01", None),
    ("octubre 2026", None),
    ("", None),
    (None, None),
])
def test_im04_parse_date(raw, iso):
    """IM-04: fechas a ISO; inválidas o ambiguas → None."""
    assert ri.parse_date(raw) == iso


def test_im04b_unrecognized_date_is_null_with_warning():
    """IM-04: una fecha que no se entiende queda en null y se avisa."""
    rep = ri.normalize({"fecha_emision": "mañana", "servicio": {"fecha": "14/03/2026"}})
    assert rep.issue_date is None
    assert rep.service["date"] == "2026-03-14"
    assert any("mañana" in w for w in rep.warnings)


# ── IM-05: RUT ───────────────────────────────────────────────────────────────

def test_im05_rut_normalized_and_validated():
    """IM-05: el RUT queda canónico; DV inválido → aviso; sin RUT → None."""
    ok = ri.normalize({"cliente": {"rut": "76123456-0"}})
    assert ok.client["rut"] == "76.123.456-0"
    assert ok.rut_valid is True and ok.warnings == []

    bad = ri.normalize({"cliente": {"rut": "76.123.456-1"}})
    assert bad.client["rut"] == "76.123.456-1"
    assert bad.rut_valid is False
    assert any("no es válido" in w for w in bad.warnings)

    k = ri.normalize({"cliente": {"rut": "7.654.321k"}})
    assert k.client["rut"] == "7.654.321-K"

    assert ri.normalize({}).rut_valid is None


# ── IM-06: JSON malformado ───────────────────────────────────────────────────

@pytest.mark.parametrize("raw, fragment", [
    ("", "vacía"),
    ("no es json", "No es JSON"),
    ('{"secciones": [', "No es JSON"),
    ("[]", "objeto"),
    ('{"cliente": "Juan"}', '"cliente"'),
    ('{"secciones": {}}', '"secciones"'),
    ('{"secciones": ["texto"]}', '"secciones[0]"'),
    ('{"secciones": [{"subsecciones": [1]}]}', "subsecciones[0]"),
    ('{"secciones": [{"titulo": {"a": 1}}]}', "titulo"),
    ('{"cliente": {"rut": true}}', "cliente.rut"),
])
def test_im06_invalid_response_raises(raw, fragment):
    """IM-06: respuesta inválida o fuera del esquema → ``ReportImportError``
    con un mensaje que nombra el problema (se le devuelve a la IA al reintentar)."""
    with pytest.raises(ReportImportError) as exc:
        ri.process_response(raw, "texto")
    assert fragment in str(exc.value)


def test_im06b_fenced_json_is_accepted():
    """IM-06: un bloque ```json … ``` se acepta."""
    rep = ri.process_response("```json\n" + _resp(fecha_emision="2026-01-02") + "\n```", "2026")
    assert rep.issue_date == "2026-01-02"


# ── IM-07: fidelidad ─────────────────────────────────────────────────────────

def test_im07_missing_numbers_are_listed():
    """IM-07: un ítem omitido con datos numéricos aparece en la revisión."""
    data = json.loads(EXPECTED)
    data["secciones"][0]["subsecciones"][1]["items"].pop()   # el de 4 psi / R134a
    rep = ri.process_response(json.dumps(data), SOURCE)
    assert rep.fidelity.missing_numbers == ["4", "R134a"]
    assert any("R134a" in w for w in rep.all_warnings())


def test_im07b_low_coverage_warns():
    """IM-07: omitir subsecciones completas baja la cobertura del umbral."""
    data = json.loads(EXPECTED)
    del data["secciones"][2]["subsecciones"][2:]
    rep = ri.process_response(json.dumps(data), SOURCE)
    assert rep.fidelity.low_coverage
    assert "24" in rep.fidelity.missing_numbers
    assert "manómetros" in rep.fidelity.missing_words
    assert any("palabras" in w for w in rep.all_warnings())


def test_im07c_format_changes_are_not_flagged():
    """IM-07: fecha dd/mm → ISO, RUT sin puntos → canónico y miles con punto no
    cuentan como datos perdidos; las líneas del anexo y la numeración tampoco."""
    source = (
        "RUT: 76123456-0\nFecha: 21/10/2026\n1. Trabajos:\n"
        "Carga de 1,4 kg en equipo de 18.000 BTU/h.\n"
        "| Foto 9 | Vista |\nFoto 12: placa\nANEXO B\n"
    )
    raw = _resp(
        cliente={"rut": "76.123.456-0"}, fecha_emision="2026-10-21",
        secciones=[{"titulo": "Trabajos", "items": ["Carga de 1,4 kg en equipo de 18.000 BTU/h."]}],
    )
    rep = ri.process_response(raw, source)
    assert rep.fidelity.missing_numbers == []
    assert rep.fidelity.coverage == pytest.approx(1.0)


def test_im07d_connectors_do_not_lower_coverage():
    """IM-07: quitar «Además,» o «Asimismo,» (lo que pide el prompt) no baja la cobertura."""
    source = "Además, se revisa el equipo. Asimismo, se limpia el filtro."
    raw = _resp(secciones=[{"titulo": "Trabajo", "items": ["Se revisa el equipo.", "Se limpia el filtro."]}])
    assert ri.process_response(raw, source).fidelity.missing_words == []


# ── IM-08: null no borra ─────────────────────────────────────────────────────

def test_im08_merge_client_null_keeps_current():
    """IM-08: un valor propuesto reemplaza; ``None`` no borra."""
    current = {"rut": "11.111.111-1", "name": "Actual", "address": "Calle 1", "email": "a@b.cl", "phone": ""}
    proposed = {"rut": None, "name": "Nuevo", "address": None, "email": None, "phone": "123"}
    assert ri.merge_client(current, proposed) == {
        "rut": "11.111.111-1", "name": "Nuevo", "address": "Calle 1", "email": "a@b.cl", "phone": "123",
    }


def test_im08b_merge_trabajo_service_field():
    """IM-08: local/fecha/equipo propuestos reemplazan; ``None`` no borra; la
    descripción reutiliza el campo extra «Servicio» o se agrega al final."""
    current = {"local": "Bodega", "fecha": "2026-01-01", "equipment_type": "",
               "extra_fields": [{"label": "Marca", "value": "Kendal"},
                                {"label": "servicio", "value": "viejo"}]}
    proposed = {"local": None, "fecha": "2026-03-14", "equipment_type": "Split", "service": "Mantención"}
    merged = ri.merge_trabajo(current, proposed)
    assert merged == {"local": "Bodega", "fecha": "2026-03-14", "equipment_type": "Split",
                      "extra_fields": [{"label": "Marca", "value": "Kendal"},
                                       {"label": "servicio", "value": "Mantención"}]}
    assert current["extra_fields"][1]["value"] == "viejo"   # no muta el original

    appended = ri.merge_trabajo({"extra_fields": []}, {"service": "Revisión"})
    assert appended["extra_fields"] == [{"label": "Servicio", "value": "Revisión"}]
    untouched = ri.merge_trabajo(current, dict.fromkeys(("local", "fecha", "equipment_type", "service")))
    assert untouched == current


# ── IM-09: advertencias de revisión ──────────────────────────────────────────

def test_im09_review_warnings_missing_rut():
    """IM-09: sin RUT propuesto ni en el formulario → primer aviso; con RUT
    actual no se avisa."""
    rep = ri.process_response(_resp(advertencias=["Revisar fecha"]), "")
    assert ri.review_warnings(rep, "") == ["Sin RUT el informe no se guardará", "Revisar fecha"]
    assert ri.review_warnings(rep, "76.123.456-0") == ["Revisar fecha"]
    with_rut = ri.process_response(_resp(cliente={"rut": "76.123.456-0"}), "76.123.456-0")
    assert ri.review_warnings(with_rut, None) == []


# ── IM-10: entrada y mensajes ────────────────────────────────────────────────

def test_im10_validate_input_and_messages():
    """IM-10: texto vacío o sobre el límite → error; mensajes del reintento."""
    with pytest.raises(ReportImportError, match="Pega"):
        ri.validate_input("   ")
    with pytest.raises(ReportImportError, match="demasiado largo"):
        ri.validate_input("x" * (ri.MAX_INPUT_CHARS + 1))
    assert ri.validate_input("  hola \n") == "hola"

    msgs = ri.build_retry_messages("texto", "{malo", "No es JSON válido.")
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
    assert msgs[1]["content"] == "texto" and msgs[2]["content"] == "{malo"
    assert "No es JSON válido." in msgs[3]["content"]


# ── IM-17: campos de la revisión ─────────────────────────────────────────────

def test_im17_review_fields_roundtrip():
    """IM-17: el payload se aplana en los 10 campos de la revisión; los valores
    editados vuelven al payload (vacío → None, RUT canónico) sin mutar el original."""
    payload = ri.to_form_payload(ri.normalize({
        "cliente": {"rut": "76123456-0", "nombre": "Sur"}, "fecha_emision": "2026-03-15",
        "servicio": {"ubicacion": "Bodega", "descripcion": "Revisión"},
    }))
    flat = ri.flatten_payload(payload)
    assert list(flat) == [k for k, _ in ri.REVIEW_FIELDS]
    assert flat["client.rut"] == "76.123.456-0" and flat["trabajo.service"] == "Revisión"
    assert flat["client.email"] is None and flat["trabajo.fecha"] is None

    edited = ri.with_fields(payload, {"client.name": " Sur SpA ", "trabajo.local": "",
                                      "client.rut": "77654321-7", "issue_date": "2026-03-16"})
    assert edited["client"]["name"] == "Sur SpA"
    assert edited["client"]["rut"] == "77.654.321-7"
    assert edited["trabajo"]["local"] is None and edited["issue_date"] == "2026-03-16"
    assert payload["client"]["name"] == "Sur" and payload["trabajo"]["local"] == "Bodega"


def test_im17b_current_fields_reads_form_shapes():
    """IM-17: valores actuales desde ``get_client_data``/``TrabajoSection.get_data``;
    «Servicio» sale del campo extra (sin importar mayúsculas)."""
    cur = ri.current_fields(
        {"rut": "76.123.456-0", "name": "Sur", "address": None, "email": None, "phone": None},
        "2026-01-02",
        {"local": "Bodega", "fecha": "2026-01-01", "equipment_type": "",
         "extra_fields": [{"label": "Marca", "value": "X"}, {"label": "SERVICIO", "value": "Mant."}]},
    )
    assert cur["client.address"] == "" and cur["trabajo.service"] == "Mant."
    assert cur["issue_date"] == "2026-01-02" and cur["trabajo.equipment_type"] == ""


def test_im17c_existing_client_wins():
    """IM-17: con un cliente guardado mandan sus datos; los vacíos de la base no
    borran lo propuesto; la nota avisa si la IA leyó otro nombre."""
    payload = {"client": {"rut": "76.123.456-0", "name": "Super Andes", "address": "Calle 1",
                          "email": None, "phone": "123"}, "trabajo": {}}
    existing = {"name": "Supermercado Los Andes Ltda.", "address": None, "email": "a@b.cl", "phone": "999"}
    merged = ri.use_existing_client(payload, existing)
    assert merged["client"] == {"rut": "76.123.456-0", "name": "Supermercado Los Andes Ltda.",
                                "address": "Calle 1", "email": "a@b.cl", "phone": "999"}
    assert "Super Andes" in ri.existing_client_note(payload["client"], existing)
    same = ri.existing_client_note({"name": "supermercado los andes ltda."}, existing)
    assert "figura como" not in same and "Supermercado Los Andes Ltda." in same
