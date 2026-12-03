"""Factories de datos de prueba: make_client / make_quote / make_report.

Usan los repositorios y servicios del backend sobre la ``Session`` recibida.
Solo hacen ``flush``; pasa ``commit=True`` cuando el código bajo prueba abre sus
propias sesiones (servicios del frontend, workers).

Los estados se alcanzan recorriendo el camino válido de la sección 2 del plan
(Borrador → Finalizado → Enviado → Aprobado | Rechazado), de modo que las
factories siguen funcionando cuando el backend valide las transiciones.
"""
from __future__ import annotations

import itertools
import json
from collections.abc import Iterable, Sequence

from sqlalchemy.orm import Session

# ── RUT ─────────────────────────────────────────────────────────────────────

def rut_dv(body: int) -> str:
    """Dígito verificador módulo 11 ('0'..'9' o 'K')."""
    total, factor = 0, 2
    for digit in reversed(str(body)):
        total += int(digit) * factor
        factor = 2 if factor == 7 else factor + 1
    dv = 11 - total % 11
    return {11: "0", 10: "K"}.get(dv, str(dv))


def format_rut(body: int, dv: str | None = None) -> str:
    """Formato canónico supuesto en el plan (sección 10.5): ``12.345.678-5``."""
    dv = rut_dv(body) if dv is None else dv
    return f"{body:,}".replace(",", ".") + f"-{dv.upper()}"


_rut_bodies = itertools.count(76_100_001)


def make_rut(body: int | None = None) -> str:
    """RUT válido en formato canónico; secuencial si no se da ``body``."""
    return format_rut(next(_rut_bodies) if body is None else body)


# ── Clientes ────────────────────────────────────────────────────────────────

_client_seq = itertools.count(1)


def make_client(
    session: Session,
    *,
    rut: str | None = None,
    name: str | None = None,
    address: str | None = "Av. Bulnes 01855, Punta Arenas",
    email: str | None = "contacto@ejemplo.cl",
    phone: str | None = "+56 61 222 3344",
    commit: bool = False,
):
    """Crea un cliente (ORM ``Client``). Nombre por defecto con ñ y tildes."""
    from docpro_backend.repositories import ClientRepository

    n = next(_client_seq)
    client = ClientRepository(session).create(
        rut=rut or make_rut(),
        name=name or f"Comercial Ñandú Patagónica {n} SpA",
        address=address,
        email=email,
        phone=phone,
    )
    if commit:
        session.commit()
    return client


# ── Cotizaciones ────────────────────────────────────────────────────────────

DEFAULT_ITEMS = (
    (2, "Mantención bomba centrífuga", 15000),
    (1, 'Válvula de bola 1"', 8990),
)

_QUOTE_PATHS = {
    "Borrador": (),
    "Finalizado": ("Finalizado",),
    "Enviado": ("Finalizado", "Enviado"),
    "Aprobado": ("Finalizado", "Enviado", "Aprobado"),
    "Rechazado": ("Finalizado", "Enviado", "Rechazado"),
}


def _quote_items(items: Iterable) -> list:
    from docpro_backend.dtos import QuoteItemInput

    result = []
    for idx, it in enumerate(items, start=1):
        if isinstance(it, QuoteItemInput):
            result.append(it)
        elif isinstance(it, dict):
            result.append(QuoteItemInput(position=it.get("position", idx), **{
                k: v for k, v in it.items() if k != "position"
            }))
        else:
            qty, desc, price = it
            result.append(QuoteItemInput(quantity=qty, description=desc, unit_price=price, position=idx))
    return result


def make_quote(
    session: Session,
    *,
    client=None,
    items: Sequence | None = None,
    show_iva: bool = True,
    observations: str | None = "Incluye traslado a faena.",
    number: str = "",
    issue_date: str = "2026-12-01",
    status: str = "Borrador",
    commit: bool = False,
):
    """Crea una cotización con ``create_quote`` y la lleva a ``status``.

    ``items``: tuplas ``(cantidad, descripción, precio)``, dicts o ``QuoteItemInput``.
    ``number=""`` usa la numeración automática. Devuelve ``QuoteReadModel``.
    """
    from docpro_backend.dtos import QuoteInput
    from docpro_backend.repositories import DocumentRepository
    from docpro_backend.services import quote_service

    if status not in _QUOTE_PATHS:
        raise ValueError(f"Estado de cotización desconocido: {status!r}")
    client = client or make_client(session)
    quote = quote_service.create_quote(
        session,
        QuoteInput(
            client_id=client.id,
            number=number,
            issue_date=issue_date,
            observations=observations,
            show_iva=show_iva,
            items=_quote_items(DEFAULT_ITEMS if items is None else items),
        ),
    )
    doc_id = quote.document_id
    for step in _QUOTE_PATHS[status]:
        if step == "Finalizado":
            quote_service.finalize_quote(session, doc_id)
        elif step == "Aprobado":
            quote_service.approve_quote(session, doc_id)
        elif step == "Rechazado":
            quote_service.reject_quote(session, doc_id)
        else:
            DocumentRepository(session).update_status(doc_id, step)
    if commit:
        session.commit()
    return quote_service.get_quote(session, doc_id)


# ── Informes ────────────────────────────────────────────────────────────────

DEFAULT_TRABAJO = {
    "local": "Planta Río Seco",
    "fecha": "2026-11-28",
    "tipo_equipo": "Bomba centrífuga",
}

DEFAULT_SECTIONS = (
    {
        "title": "Diagnóstico",
        "content": "Se detectó desgaste en el sello mecánico.",
        "subsections": [
            {"title": "Mediciones", "content": "Vibración 4,2 mm/s en el rodamiento."},
            {"title": "Inspección visual", "content": "Fuga leve en la carcasa."},
        ],
    },
    {
        "title": "Recomendaciones",
        "content": "Reemplazar sello y alinear el acoplamiento.",
        "subsections": [],
    },
)

_REPORT_PATHS = {
    "Borrador": (),
    "Finalizado": ("Finalizado",),
    "Enviado": ("Finalizado", "Enviado"),
}


def report_section_inputs(
    sections: Sequence[dict], trabajo: dict | None = None
) -> list:
    """Convierte la estructura del formulario (como ``_apply_sections`` del
    frontend) en ``SectionInput``: "Trabajo efectuado" en position 0 con
    ``content_json``; secciones y subsecciones enlazadas por ``temp_id``."""
    from docpro_backend.dtos.reports import SectionInput

    inputs = []
    if trabajo:
        inputs.append(SectionInput(
            temp_id="s_trabajo",
            parent_temp_id=None,
            title="Trabajo efectuado",
            content=None,
            content_json=json.dumps(trabajo, ensure_ascii=False),
            position=0,
        ))
    for pos, sec in enumerate(sections, start=1):
        temp_id = f"s{pos}"
        inputs.append(SectionInput(
            temp_id=temp_id,
            parent_temp_id=None,
            title=sec.get("title") or "Sin título",
            content=sec.get("content"),
            position=pos,
        ))
        for sub_pos, sub in enumerate(sec.get("subsections", []), start=1):
            inputs.append(SectionInput(
                temp_id=f"{temp_id}_sub{sub_pos}",
                parent_temp_id=temp_id,
                title=sub.get("title") or "Sin título",
                content=sub.get("content"),
                position=sub_pos,
            ))
    return inputs


def make_report(
    session: Session,
    *,
    client=None,
    sections: Sequence[dict] | None = None,
    trabajo: dict | None = None,
    with_trabajo: bool = True,
    status: str = "Borrador",
    commit: bool = False,
):
    """Crea un informe con ``create_report`` + ``update_sections`` y lo lleva a
    ``status`` (Borrador, Finalizado o Enviado). Devuelve ``ReportReadModel``.

    ``sections``: ``[{"title", "content", "subsections": [{"title", "content"}]}]``.
    """
    from docpro_backend.dtos.reports import ReportInput
    from docpro_backend.repositories import DocumentRepository
    from docpro_backend.services import report_service

    if status not in _REPORT_PATHS:
        raise ValueError(f"Estado de informe no soportado: {status!r}")
    client = client or make_client(session)
    report = report_service.create_report(session, ReportInput(client_id=client.id, number=""))
    doc_id = report.document_id
    inputs = report_section_inputs(
        DEFAULT_SECTIONS if sections is None else sections,
        (trabajo or DEFAULT_TRABAJO) if with_trabajo else None,
    )
    if inputs:
        report_service.update_sections(session, doc_id, inputs)
    for step in _REPORT_PATHS[status]:
        if step == "Finalizado":
            report_service.finalize_report(session, doc_id)
        else:
            DocumentRepository(session).update_status(doc_id, step)
    if commit:
        session.commit()
    return report_service.get_report(session, doc_id)
