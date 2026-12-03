"""BP-09: PDFs reales con WeasyPrint (sin ``fake_weasyprint``). Se saltan con
motivo si WeasyPrint no puede cargar Pango (ver ``pytest_collection_modifyitems``)."""
from __future__ import annotations

import re

import pytest

from tests.factories import make_quote, make_report
from tests.support import expected_totals

pytestmark = [pytest.mark.weasyprint, pytest.mark.slow]


def _pdf_text(path) -> tuple[int, str]:
    import pymupdf

    assert path.read_bytes()[:5] == b"%PDF-"
    doc = pymupdf.open(path)
    try:
        return doc.page_count, "\n".join(page.get_text() for page in doc)
    finally:
        doc.close()


def _clp(value: int) -> str:
    return f"{value:,}".replace(",", ".")


@pytest.mark.parametrize("show_iva", [True, False], ids=["con-iva", "sin-iva"])
def test_bp09_real_quote_pdf_has_number_and_total(session, tmp_path, show_iva):
    """BP-09: ``render_quote_pdf`` con WeasyPrint real → PDF válido cuyo texto
    (extraído con PyMuPDF) contiene el número y el total."""
    from docpro_backend.services.pdf_service import quote_pdf_filename, render_quote_pdf
    from docpro_backend.services.quote_service import get_company

    pairs = [(2, 15000), (1, 8990)]
    quote = make_quote(session, items=[(q, "Bomba centrífuga", p) for q, p in pairs], show_iva=show_iva)
    out = tmp_path / quote_pdf_filename(quote)
    render_quote_pdf(quote, get_company(session), out)

    pages, text = _pdf_text(out)
    assert pages >= 1
    # La plantilla quita el prefijo COT- porque ya escribe "COTIZACIÓN N°".
    assert re.search(r"COTIZACIÓN N°:\s*" + re.escape(quote.number.removeprefix("COT-")), text)
    assert quote.client_name.split()[0] in text
    total = expected_totals(pairs, show_iva=show_iva)["total"]
    assert _clp(total) in text
    assert re.search(r"I\.V\.A\s*\((19|0)%\)", text)


def test_bp09_real_report_pdf_has_number_and_sections(session, tmp_path):
    """BP-09: ``render_report_pdf`` con WeasyPrint real → PDF válido con número,
    cliente y la numeración jerárquica de secciones (1 / 1.1 / 2)."""
    from docpro_backend.services.pdf_service import render_report_pdf, report_pdf_filename
    from docpro_backend.services.report_service import get_company

    report = make_report(session, sections=[
        {"title": "Diagnóstico inicial", "content": "Vibración elevada en el rodamiento.",
         "subsections": [{"title": "Mediciones", "content": "7,1 mm/s RMS"}]},
        {"title": "Trabajos realizados", "content": "Cambio de rodamiento y alineación."},
    ])
    out = tmp_path / report_pdf_filename(report)
    render_report_pdf(report, get_company(session), "María Pérez", "Jefa de Mantención", None, out)

    pages, text = _pdf_text(out)
    assert pages >= 1
    assert re.search(r"N°\s*" + re.escape(report.number.removeprefix("IT-")), text)
    assert "Diagnóstico inicial" in text and "Mediciones" in text and "Trabajos realizados" in text
    assert re.search(r"\b1\.1\b", text)
    assert "María Pérez" in text


def test_report_pdf_uppercases_values_but_not_titles_or_email(session, tmp_path):
    """Las mayúsculas del informe se aplican al renderizar: ítems, observaciones,
    valores del cliente y del recuadro de contexto. Títulos y correo quedan como
    se escribieron, y la BD conserva el texto original."""
    from docpro_backend.services.pdf_service import render_report_pdf, report_pdf_filename
    from docpro_backend.services.report_service import get_company
    from tests.factories import make_client

    client = make_client(session, name="Panadería Ñandú", address="Av. Bulnes 01855",
                         email="Contacto@Ejemplo.cl")
    report = make_report(
        session, client=client,
        trabajo={"local": "Sala de máquinas", "tipo_equipo": "Unidad split"},
        sections=[
            {"title": "Diagnóstico inicial", "content": "Presión de succión de 4 psi con R134a.",
             "subsections": [{"title": "Mediciones", "content": "Vibración en el rodamiento"}]},
            {"title": "Trabajos realizados", "content": "Limpieza del condensador."},
        ],
    )
    out = tmp_path / report_pdf_filename(report)
    render_report_pdf(report, get_company(session), None, None, None, out)

    _, text = _pdf_text(out)
    for upper in ("PRESIÓN DE SUCCIÓN DE 4 PSI CON R134A.", "VIBRACIÓN EN EL RODAMIENTO",
                  "PANADERÍA ÑANDÚ", "AV. BULNES 01855", "SALA DE MÁQUINAS", "UNIDAD SPLIT",
                  "LIMPIEZA DEL CONDENSADOR."):
        assert upper in text, upper
    assert "Diagnóstico inicial" in text and "Mediciones" in text
    assert "Trabajos realizados" in text
    assert "Contacto@Ejemplo.cl" in text
    assert "Presión de succión" not in text
    assert any("Presión de succión" in (s.content or "") for s in report.sections)
