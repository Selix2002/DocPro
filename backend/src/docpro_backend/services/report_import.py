"""Importar un informe técnico desde texto libre (diseño en
``docpro-diseno-importar-informe.md``).

Python puro, sin red ni Qt. La llamada a Groq vive en el frontend
(``groq_service.structure_report``); aquí están las piezas que la rodean:

1. ``build_messages`` / ``build_retry_messages``: prompt con el esquema y un
   ejemplo sintético.
2. ``process_response``: valida el JSON de la IA, lo normaliza (numeración,
   viñetas, fechas ISO, RUT canónico, vacíos) y chequea la fidelidad contra el
   texto original. Devuelve un ``ImportedReport``.
3. ``to_form_payload``: lo convierte al formato del formulario del editor.
4. ``merge_client`` / ``merge_trabajo``: un valor propuesto reemplaza al
   actual; un ``None`` nunca borra lo que ya está.

El importador no escribe en la base de datos: llena el formulario y deja que el
autosave guarde.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

from docpro_backend.services.rut import is_valid_rut, normalize_rut

MAX_INPUT_CHARS = 30_000
COVERAGE_THRESHOLD = 0.90
SERVICE_LABEL = "Servicio"


class ReportImportError(ValueError):
    """El texto o la respuesta de la IA no se pueden importar. El mensaje es
    apto para mostrar al usuario y para devolvérselo a la IA en el reintento."""


# ── Prompt ───────────────────────────────────────────────────────────────────

_SCHEMA = """{
  "cliente": {"rut": null, "nombre": null, "direccion": null, "email": null, "telefono": null},
  "fecha_emision": null,
  "servicio": {"descripcion": null, "ubicacion": null, "fecha": null, "equipos": null},
  "secciones": [
    {"titulo": "...", "items": ["..."], "subsecciones": [{"titulo": "...", "items": ["..."]}]}
  ],
  "observaciones": null,
  "advertencias": []
}"""

_EXAMPLE_INPUT = """Informe técnico – Cámara de frío
Cliente: Supermercado Los Andes Ltda., RUT 76.123.456-0
Dirección: Av. Costanera 1234, Puerto Montt
Contacto: compras@losandes.cl / +56 9 8765 4321
Fecha de emisión: 15/03/2026
Fecha de visita: 14/03/2026 – Bodega central

Alcance: Revisión de una cámara de frío por alarma de alta temperatura.

## Cámara N.º 2 — Frutas y verduras
1. Inspección técnica:
Se revisa la cámara a solicitud del cliente. Además, se mide una temperatura interior de 9 °C con consigna de 4 °C.
2. Recomendación de reparación:
Efectuar mantenimiento correctivo, considerando:
- Cambio del ventilador del evaporador (230 V).
- Ajuste del termostato.
Finalizados los trabajos, verificar la temperatura durante 24 horas.
Observaciones:
- La puerta no cierra herméticamente.

ANEXO FOTOGRÁFICO
Foto 1: vista general de la cámara.

Nota sobre el alcance: este informe corresponde a una inspección; los trabajos indicados son recomendaciones y no intervenciones realizadas.
Fin del informe"""

_EXAMPLE_OUTPUT = {
    "cliente": {
        "rut": "76.123.456-0", "nombre": "Supermercado Los Andes Ltda.",
        "direccion": "Av. Costanera 1234, Puerto Montt",
        "email": "compras@losandes.cl", "telefono": "+56 9 8765 4321",
    },
    "fecha_emision": "2026-03-15",
    "servicio": {
        "descripcion": "Revisión de una cámara de frío por alarma de alta temperatura.",
        "ubicacion": "Bodega central", "fecha": "2026-03-14", "equipos": "Cámara de frío",
    },
    "secciones": [
        {"titulo": "Cámara N.º 2 — Frutas y verduras", "items": [], "subsecciones": [
            {"titulo": "Inspección técnica", "items": [
                "Se revisa la cámara a solicitud del cliente.",
                "Se mide una temperatura interior de 9 °C con consigna de 4 °C.",
            ]},
            {"titulo": "Recomendación de reparación", "items": [
                "Efectuar mantenimiento correctivo, considerando: cambio del ventilador del evaporador (230 V).",
                "Ajuste del termostato.",
                "Finalizados los trabajos, verificar la temperatura durante 24 horas.",
            ]},
            {"titulo": "Observaciones", "items": ["La puerta no cierra herméticamente."]},
        ]},
        {"titulo": "Alcance del informe", "items": [
            "Este informe corresponde a una inspección; los trabajos indicados son "
            "recomendaciones y no intervenciones realizadas.",
        ], "subsecciones": []},
    ],
    "observaciones": None,
    "advertencias": [],
}

SYSTEM_PROMPT = f"""Eres un asistente que estructura informes técnicos escritos en español.
Recibes el texto libre de un informe y devuelves SOLO un objeto JSON con este esquema, sin texto adicional:

{_SCHEMA}

Reglas:
1. null significa que el dato no está en el texto. Nunca inventes un valor.
2. Fidelidad: no inventes, no resumas, no omitas. Copia textuales los números, unidades, marcas y modelos.
3. Cada equipo o tema principal es una sección. "Inspección técnica", "Problema encontrado", "Recomendación de reparación" y similares son subsecciones de su equipo. Un bloque "Observaciones" sin número va como subsección del equipo al que pertenece.
4. Un ítem por idea. Quita conectores al inicio ("Además,", "Adicionalmente,", "Asimismo,").
5. La frase que introduce una lista ("Efectuar mantenimiento general, considerando:") se une al primer ítem de la lista; el párrafo que cierra la lista pasa a ser el último ítem.
6. No numeres títulos ni ítems y no agregues viñetas. Mantén las mayúsculas y minúsculas del original.
7. Fechas en formato AAAA-MM-DD (el texto suele traerlas como dd/mm/aaaa). El RUT tal como aparece.
8. "fecha_emision" es la fecha del informe; "servicio.fecha" es la fecha de la visita o del trabajo. "servicio.ubicacion" es el lugar donde se hizo el servicio, no la dirección del cliente. "servicio.descripcion" es el alcance u objetivo del servicio; "servicio.equipos" el tipo de equipos.
9. Ignora el anexo fotográfico (fotos, tablas de fotos) y líneas como "Fin del informe".
10. La nota final sobre el alcance del informe (que lo descrito son recomendaciones y no intervenciones realizadas) va como ÚLTIMA sección, aunque en el texto aparezca en otra posición. Si no existe, no la agregues.
11. "observaciones" es solo para observaciones generales del informe que no pertenecen a un equipo; si no hay, null.
12. "advertencias": lista de dudas o datos ambiguos que el usuario debería revisar (puede ir vacía).

Ejemplo de entrada:
<<<
{_EXAMPLE_INPUT}
>>>

Salida esperada:
{json.dumps(_EXAMPLE_OUTPUT, ensure_ascii=False)}"""


def validate_input(text: str) -> str:
    """Devuelve el texto sin espacios de borde o lanza ``ReportImportError``."""
    text = (text or "").strip()
    if not text:
        raise ReportImportError("Pega el texto del informe.")
    if len(text) > MAX_INPUT_CHARS:
        raise ReportImportError(
            f"El texto es demasiado largo ({len(text):,} caracteres; máximo "
            f"{MAX_INPUT_CHARS:,}).".replace(",", ".")
        )
    return text


def build_messages(text: str) -> list[dict]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": text},
    ]


def build_retry_messages(text: str, bad_output: str, error: str) -> list[dict]:
    """Mensajes del único reintento: se le devuelve a la IA su respuesta y el error."""
    return build_messages(text) + [
        {"role": "assistant", "content": bad_output},
        {"role": "user", "content": (
            f"La respuesta anterior no es válida: {error} "
            "Devuelve solo el objeto JSON corregido, con el esquema indicado."
        )},
    ]


# ── Resultado ────────────────────────────────────────────────────────────────

@dataclass
class Fidelity:
    """Chequeo de fidelidad del resultado contra el texto original."""

    missing_numbers: list[str] = field(default_factory=list)
    coverage: float = 1.0
    missing_words: list[str] = field(default_factory=list)

    @property
    def low_coverage(self) -> bool:
        return self.coverage < COVERAGE_THRESHOLD

    def warnings(self) -> list[str]:
        out = []
        if self.missing_numbers:
            out.append("Datos del texto que no aparecen en el resultado: "
                       + ", ".join(self.missing_numbers))
        if self.low_coverage:
            out.append(f"El resultado solo conserva el {self.coverage:.0%} de las palabras "
                       "del texto; revisa que no falte contenido")
        return out


@dataclass
class ImportedReport:
    """Informe interpretado y normalizado. Los valores ``None`` no están en el texto."""

    client: dict[str, str | None]       # rut, name, address, email, phone
    issue_date: str | None
    service: dict[str, str | None]      # description, location, date, equipment
    sections: list[dict]                # [{"title", "items", "subsections": [{"title", "items"}]}]
    observations: str | None
    ai_warnings: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)   # normalización (fechas, RUT)
    fidelity: Fidelity = field(default_factory=Fidelity)

    @property
    def rut_valid(self) -> bool | None:
        rut = self.client.get("rut")
        return None if rut is None else is_valid_rut(rut)

    def all_warnings(self) -> list[str]:
        return [*self.ai_warnings, *self.warnings, *self.fidelity.warnings()]


# ── Parseo y validación ──────────────────────────────────────────────────────

_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)


def parse_json(raw: str) -> dict:
    """Texto de la IA → dict. Tolera un bloque ```json; lanza ``ReportImportError``."""
    text = (raw or "").strip()
    m = _FENCE.match(text)
    if m:
        text = m.group(1)
    if not text:
        raise ReportImportError("La respuesta está vacía.")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ReportImportError(f"No es JSON válido ({exc.msg}, línea {exc.lineno}).") from None
    if not isinstance(data, dict):
        raise ReportImportError("La raíz debe ser un objeto JSON.")
    return data


def _obj(data: dict, key: str) -> dict:
    value = data.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ReportImportError(f'"{key}" debe ser un objeto.')
    return value


def _list(value, where: str) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ReportImportError(f'"{where}" debe ser una lista.')
    return value


def _scalar(value, where: str) -> str | None:
    """Texto o número → str sin bordes; vacío → None."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ReportImportError(f'"{where}" debe ser texto o null.')
    text = str(value).strip()
    return text or None


def _items(value, where: str) -> list[str]:
    """Lista de ítems; un texto suelto cuenta como un ítem."""
    if isinstance(value, str):
        value = [value]
    out = []
    for i, item in enumerate(_list(value, where)):
        text = _scalar(item, f"{where}[{i}]")
        if text is not None:
            out.append(text)
    return out


# ── Normalización ────────────────────────────────────────────────────────────

# La numeración «1.2 Título» sin punto final no se quita: se confunde con datos
# («2.5 HP», «18.000 BTU/h»).
_PREFIX = re.compile(
    r"^\s*(?:"
    r"#+"                                           # encabezado markdown
    r"|[-•*·▪●◦‣–—>]+"                              # viñetas
    r"|\(?\d{1,3}(?:\.\d{1,3})*\\?[.)]"             # 1.  1)  1.2.  1\.
    r"|[a-zA-Z]\)"                                  # a)
    r")\s+"
)
_WS = re.compile(r"\s+")


def strip_marker(text: str) -> str:
    """Quita numeración, viñetas y negritas markdown residuales; une líneas."""
    text = _WS.sub(" ", (text or "").replace("**", "")).strip()
    for _ in range(3):
        new = _PREFIX.sub("", text, count=1).strip()
        if new == text:
            break
        text = new
    return text


def _title(text: str | None) -> str:
    return strip_marker(text or "").rstrip(":").strip()


_MONTHS = {m: i for i, m in enumerate(
    ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
     "septiembre", "octubre", "noviembre", "diciembre"), start=1)}
_MONTHS["setiembre"] = 9
_DMY = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})")
_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_LONG = re.compile(r"(\d{1,2})\s+de\s+([a-záéíóú]+)\s*(?:de|del|,)?\s*(\d{4})", re.I)


def parse_date(value: str | None) -> str | None:
    """``AAAA-MM-DD``, ``dd/mm/aaaa`` o ``20 de octubre de 2026`` → ISO; si no, None."""
    if not value:
        return None
    text = value.strip()
    parts = None
    if m := _ISO.fullmatch(text):
        parts = int(m[1]), int(m[2]), int(m[3])
    elif m := _DMY.fullmatch(text):
        parts = int(m[3]), int(m[2]), int(m[1])
    elif (m := _LONG.fullmatch(text)) and m[2].lower() in _MONTHS:
        parts = int(m[3]), _MONTHS[m[2].lower()], int(m[1])
    if parts is None:
        return None
    try:
        return date(*parts).isoformat()
    except ValueError:
        return None


def _normalize_sections(raw: list) -> list[dict]:
    out = []
    for i, sec in enumerate(raw):
        if not isinstance(sec, dict):
            raise ReportImportError(f'"secciones[{i}]" debe ser un objeto.')
        subs = []
        for j, sub in enumerate(_list(sec.get("subsecciones"), f"secciones[{i}].subsecciones")):
            if not isinstance(sub, dict):
                raise ReportImportError(f'"secciones[{i}].subsecciones[{j}]" debe ser un objeto.')
            title = _title(_scalar(sub.get("titulo"), f"secciones[{i}].subsecciones[{j}].titulo"))
            items = _clean_items(_items(sub.get("items"), f"secciones[{i}].subsecciones[{j}].items"))
            if title or items:
                subs.append({"title": title, "items": items})
        title = _title(_scalar(sec.get("titulo"), f"secciones[{i}].titulo"))
        items = _clean_items(_items(sec.get("items"), f"secciones[{i}].items"))
        if title or items or subs:
            out.append({"title": title, "items": items, "subsections": subs})
    return out


def _clean_items(items: list[str]) -> list[str]:
    return [t for t in (strip_marker(i) for i in items) if t]


def _observations(value) -> str | None:
    """``observaciones``: texto (una línea por ítem) o lista de ítems → texto o None."""
    if value is None:
        return None
    if isinstance(value, list):
        lines = _clean_items(_items(value, "observaciones"))
    else:
        text = _scalar(value, "observaciones") or ""
        lines = [t for t in (strip_marker(line) for line in text.splitlines()) if t]
    return "\n".join(lines) or None


def normalize(data: dict) -> ImportedReport:
    """Dict de la IA → ``ImportedReport``. Lanza ``ReportImportError`` si la
    estructura no respeta el esquema (eso dispara el reintento)."""
    cliente = _obj(data, "cliente")
    servicio = _obj(data, "servicio")
    warnings: list[str] = []

    rut = _scalar(cliente.get("rut"), "cliente.rut")
    if rut is not None:
        rut = normalize_rut(rut)
        if not is_valid_rut(rut):
            warnings.append(f"El RUT {rut} no es válido (dígito verificador o formato); "
                            "un cliente nuevo con ese RUT no se guardará hasta corregirlo")

    def _date(value, where: str, label: str) -> str | None:
        raw = _scalar(value, where)
        iso = parse_date(raw)
        if raw is not None and iso is None:
            warnings.append(f"{label} no reconocida: «{raw}»")
        return iso

    client = {
        "rut": rut,
        "name": _scalar(cliente.get("nombre"), "cliente.nombre"),
        "address": _scalar(cliente.get("direccion"), "cliente.direccion"),
        "email": _scalar(cliente.get("email"), "cliente.email"),
        "phone": _scalar(cliente.get("telefono"), "cliente.telefono"),
    }
    issue_date = _date(data.get("fecha_emision"), "fecha_emision", "Fecha de emisión")
    service = {
        "description": _scalar(servicio.get("descripcion"), "servicio.descripcion"),
        "location": _scalar(servicio.get("ubicacion"), "servicio.ubicacion"),
        "date": _date(servicio.get("fecha"), "servicio.fecha", "Fecha del servicio"),
        "equipment": _scalar(servicio.get("equipos"), "servicio.equipos"),
    }
    return ImportedReport(
        client=client,
        issue_date=issue_date,
        service=service,
        sections=_normalize_sections(_list(data.get("secciones"), "secciones")),
        observations=_observations(data.get("observaciones")),
        ai_warnings=_items(data.get("advertencias"), "advertencias"),
        warnings=warnings,
    )


# ── Fidelidad ────────────────────────────────────────────────────────────────

# Líneas del original que el importador ignora a propósito (anexo fotográfico).
_SKIP_LINE = re.compile(r"^\s*\||\bfoto|fotogr|\banexo\b|fin del informe", re.I)
_TOKEN = re.compile(r"\S+")
_WORD = re.compile(r"[^\W\d_]{4,}")
_STOPWORDS = frozenset("""
    para como este esta esto estos estas esos esas desde sobre entre cada pero sino
    también tambien donde cual cuales cuando todo toda todos todas otro otra otros
    otras menos según segun hacia hasta tras mediante dicho dicha mismo misma sido
    siendo está están estan haber debe deberá cuyo cuya aquí allí además ademas
    adicionalmente asimismo nota final
    fecha cliente dirección direccion teléfono telefono correo email contacto
    señor señores ubicación ubicacion emisión emision visita
""".split())


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _compact(token: str) -> str:
    return "".join(ch for ch in _fold(token) if ch.isalnum())


def _source_lines(text: str) -> list[str]:
    return [strip_marker(line) for line in text.splitlines()
            if line.strip() and not _SKIP_LINE.search(line)]


def _result_text(rep: ImportedReport) -> str:
    parts = [*rep.client.values(), *rep.service.values(), rep.issue_date, rep.observations]
    for iso in (rep.issue_date, rep.service.get("date")):
        if iso:
            y, m, d = iso.split("-")
            parts.append(f"{d}/{m}/{y}")
    for sec in rep.sections:
        parts += [sec["title"], *sec["items"]]
        for sub in sec["subsections"]:
            parts += [sub["title"], *sub["items"]]
    return "\n".join(p for p in parts if p)


def check_fidelity(source: str, rep: ImportedReport) -> Fidelity:
    """Todo token con dígitos del original debe aparecer en el resultado; además
    se mide qué parte de las palabras con contenido del original se conserva."""
    lines = _source_lines(source)
    result = _result_text(rep)

    result_tokens = {_compact(t) for t in _TOKEN.findall(result)} - {""}
    missing_numbers: list[str] = []
    seen: set[str] = set()
    for line in lines:
        for tok in _TOKEN.findall(line):
            key = _compact(tok)
            if not any(ch.isdigit() for ch in key) or key in seen:
                continue
            seen.add(key)
            found = key in result_tokens or (
                len(key) >= 3 and any(key in r for r in result_tokens))
            if not found:
                missing_numbers.append(tok.strip(".,;:()[]¿?¡!\"'«»"))

    source_words = {_fold(w) for line in lines for w in _WORD.findall(line)} - _STOPWORDS
    result_words = {_fold(w) for w in _WORD.findall(result)}
    missing_words = sorted(source_words - result_words)
    coverage = 1.0 if not source_words else 1 - len(missing_words) / len(source_words)
    return Fidelity(missing_numbers=missing_numbers, coverage=coverage,
                    missing_words=missing_words)


def process_response(raw: str, source: str) -> ImportedReport:
    """Respuesta de la IA + texto original → ``ImportedReport`` con su chequeo
    de fidelidad. Lanza ``ReportImportError`` si el JSON no sirve."""
    rep = normalize(parse_json(raw))
    rep.fidelity = check_fidelity(source, rep)
    return rep


# ── Formulario ───────────────────────────────────────────────────────────────

def to_form_payload(rep: ImportedReport) -> dict:
    """``ImportedReport`` → datos para ``ReportForm.apply_import``.

    ``sections`` usa el formato de ``SectionsList.set_data`` (un ítem por línea
    de ``content``). En ``client`` y ``trabajo``, ``None`` = sin propuesta.
    """
    return {
        "client": dict(rep.client),
        "issue_date": rep.issue_date,
        "trabajo": {
            "local": rep.service["location"],
            "fecha": rep.service["date"],
            "equipment_type": rep.service["equipment"],
            "service": rep.service["description"],
        },
        "sections": [
            {
                "title": sec["title"],
                "content": "\n".join(sec["items"]),
                "subsections": [
                    {"title": sub["title"], "content": "\n".join(sub["items"])}
                    for sub in sec["subsections"]
                ],
            }
            for sec in rep.sections
        ],
        "observations": rep.observations,
    }


def merge_client(current: dict, proposed: dict) -> dict:
    """Datos del cliente: lo propuesto reemplaza; ``None`` no borra."""
    return {**current, **{k: v for k, v in proposed.items() if v is not None}}


def merge_trabajo(current: dict, proposed: dict) -> dict:
    """Trabajo efectuado en el formato de ``TrabajoSection.get_data``: local,
    fecha y tipo de equipo propuestos reemplazan a los actuales; la descripción
    del servicio va al campo extra «Servicio» (se reutiliza si ya existe).
    ``None`` nunca borra."""
    merged = {
        "local": current.get("local", ""),
        "fecha": current.get("fecha", ""),
        "equipment_type": current.get("equipment_type", ""),
        "extra_fields": [dict(e) for e in current.get("extra_fields", [])],
    }
    for key in ("local", "fecha", "equipment_type"):
        if proposed.get(key) is not None:
            merged[key] = proposed[key]
    service = proposed.get("service")
    if service is not None:
        for extra in merged["extra_fields"]:
            if extra.get("label", "").strip().casefold() == SERVICE_LABEL.casefold():
                extra["value"] = service
                break
        else:
            merged["extra_fields"].append({"label": SERVICE_LABEL, "value": service})
    return merged


def review_warnings(rep: ImportedReport, current_rut: str | None) -> list[str]:
    """Advertencias para la revisión, incluida la falta de RUT cuando tampoco
    hay uno en el formulario (sin RUT el informe no se guarda)."""
    out = rep.all_warnings()
    if rep.client.get("rut") is None and not (current_rut or "").strip():
        out.insert(0, "Sin RUT el informe no se guardará")
    return out


# ── Revisión (tabla Campo | Actual | Propuesto) ──────────────────────────────

REVIEW_FIELDS: tuple[tuple[str, str], ...] = (
    ("client.rut", "RUT"),
    ("client.name", "Cliente"),
    ("client.address", "Dirección"),
    ("client.email", "Correo"),
    ("client.phone", "Teléfono"),
    ("issue_date", "Fecha de emisión"),
    ("trabajo.local", "Local"),
    ("trabajo.fecha", "Fecha del servicio"),
    ("trabajo.equipment_type", "Tipo de equipo"),
    ("trabajo.service", SERVICE_LABEL),
)
DATE_FIELDS = frozenset({"issue_date", "trabajo.fecha"})


def flatten_payload(payload: dict) -> dict[str, str | None]:
    """Valores propuestos por campo de ``REVIEW_FIELDS`` (``None`` = sin propuesta)."""
    out = {}
    for key, _label in REVIEW_FIELDS:
        group, _, name = key.partition(".")
        out[key] = payload[group].get(name) if name else payload.get(group)
    return out


def current_fields(client: dict, issue_date: str | None, trabajo: dict) -> dict[str, str]:
    """Valores actuales del formulario con las mismas claves (``""`` = vacío).
    ``client`` como ``ClientSection.get_client_data``; ``trabajo`` como
    ``TrabajoSection.get_data``."""
    service = next((e.get("value", "") for e in trabajo.get("extra_fields", [])
                    if e.get("label", "").strip().casefold() == SERVICE_LABEL.casefold()), "")
    return {
        "client.rut": client.get("rut") or "",
        "client.name": client.get("name") or "",
        "client.address": client.get("address") or "",
        "client.email": client.get("email") or "",
        "client.phone": client.get("phone") or "",
        "issue_date": issue_date or "",
        "trabajo.local": trabajo.get("local") or "",
        "trabajo.fecha": trabajo.get("fecha") or "",
        "trabajo.equipment_type": trabajo.get("equipment_type") or "",
        "trabajo.service": service or "",
    }


def with_fields(payload: dict, values: dict[str, str | None]) -> dict:
    """Copia de ``payload`` con los valores revisados por el usuario. Un valor
    vacío queda en ``None`` (no cambia el dato actual). El RUT se normaliza y
    las fechas deben venir en ISO o ``None``."""
    out = {**payload, "client": dict(payload["client"]), "trabajo": dict(payload["trabajo"])}
    for key, value in values.items():
        value = (value or "").strip() or None
        if key == "client.rut" and value:
            value = normalize_rut(value)
        group, _, name = key.partition(".")
        if name:
            out[group][name] = value
        else:
            out[group] = value
    return out


def existing_client_note(proposed: dict, existing: dict) -> str:
    """Nota cuando el RUT propuesto es de un cliente ya guardado: mandan los
    datos de la base; si la IA leyó otro nombre, se avisa."""
    name = (proposed.get("name") or "").strip()
    saved = (existing.get("name") or "").strip()
    note = f"El RUT corresponde a «{saved}», un cliente ya guardado: se usarán sus datos."
    if name and name.casefold() != saved.casefold():
        note += f" En el texto figura como «{name}»."
    return note


def use_existing_client(payload: dict, existing: dict) -> dict:
    """``payload`` con los datos del cliente guardado en lugar de los de la IA
    (los vacíos de la base no borran lo propuesto)."""
    client = dict(payload["client"])
    for key in ("name", "address", "email", "phone"):
        if existing.get(key):
            client[key] = existing[key]
    return {**payload, "client": client}
