"""Ayudantes de pdf_service: filtros de formato (BP-02), nombres de archivo
(BP-03), autoescape (BP-07), numeración de secciones (BP-08) y XMP (BP-10)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tests.factories import make_quote, make_report


# ── BP-02: filtros ──────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("value", "expected"),
    [("2026-05-17", "17/05/2026"), ("2026-05-17T10:00:00Z", "17/05/2026"),
     ("2026-05-17 23:59:59", "17/05/2026"), ("no-es-fecha", "no-es-fecha"), ("", ""), (None, None)],
)
def test_bp02_fmt_date(value, expected):
    """BP-02: ``_fmt_date`` acepta fecha o datetime ISO; las entradas inválidas se
    devuelven tal cual (sin excepción)."""
    from docpro_backend.services.pdf_service import _fmt_date

    assert _fmt_date(value) == expected


@pytest.mark.parametrize(("value", "expected"), [(3.0, "3"), (1, "1"), (0.0, "0"), (120.0, "120")])
def test_bp02_fmt_qty_integers(value, expected):
    """BP-02: ``_fmt_qty`` muestra las cantidades enteras sin decimales."""
    from docpro_backend.services.pdf_service import _fmt_qty

    assert _fmt_qty(value) == expected


@pytest.mark.parametrize(("value", "expected"), [(2.5, "2,5"), (0.75, "0,75")])
def test_bp02_fmt_qty_uses_decimal_comma(value, expected):
    """BP-02: ``_fmt_qty(2.5)`` → ``2,5`` (coma decimal)."""
    from docpro_backend.services.pdf_service import _fmt_qty

    assert _fmt_qty(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("tipo_equipo", "Tipo Equipo"), ("local", "Local"), ("numero__serie", "Numero Serie"),
     ("ya Formateado", "Ya Formateado"), ("", "")],
)
def test_bp02_fmt_key(value, expected):
    """BP-02: ``_fmt_key`` convierte claves snake_case en títulos."""
    from docpro_backend.services.pdf_service import _fmt_key

    assert _fmt_key(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("uno\ndos", ["uno", "dos"]), ("uno\n\n   \ndos\n", ["uno", "dos"]), ("", []), ("  ", [])],
)
def test_bp02_content_lines(value, expected):
    """BP-02: ``_content_lines`` separa por salto de línea y descarta las líneas vacías."""
    from docpro_backend.services.pdf_service import _content_lines

    assert _content_lines(value) == expected


# ── BP-03: nombres de archivo ───────────────────────────────────────────────

@pytest.mark.parametrize("kind", ["quote", "report"])
@pytest.mark.parametrize(
    ("number", "client", "expected"),
    [
        ("COT-0023", "Empresa Patagonia SpA", "COT-0023_Empresa_Patagonia_SpA.pdf"),
        ("IT-0041", "Industrias/Del\\Sur: *Ltda*", "IT-0041_IndustriasDelSur_Ltda.pdf"),
        ("COT-0001", "Compañía Eléctrica Ñuble", "COT-0001_Compañía_Eléctrica_Ñuble.pdf"),
    ],
    ids=["espacios", "caracteres-prohibidos", "eñe-y-tildes"],
)
def test_bp03_pdf_filename(kind, number, client, expected):
    """BP-03: ``<número>_<cliente>.pdf``; espacios → ``_``; elimina ``/ \\ : *``;
    conserva ñ y tildes."""
    from docpro_backend.services.pdf_service import quote_pdf_filename, report_pdf_filename

    fn = quote_pdf_filename if kind == "quote" else report_pdf_filename
    assert fn(SimpleNamespace(number=number, client_name=client)) == expected


# ── BP-07: autoescape ───────────────────────────────────────────────────────

_XSS = '<script>alert("x")</script>'


def test_bp07_quote_description_is_escaped(session, fake_weasyprint, tmp_path):
    """BP-07: una descripción de ítem con ``<script>`` se escapa en el HTML."""
    from docpro_backend.services.pdf_service import render_quote_pdf

    quote = make_quote(session, items=[(1, _XSS, 100)])
    render_quote_pdf(quote, None, tmp_path / "q.pdf")
    html = fake_weasyprint.last_html
    assert "<script>alert" not in html
    assert "&lt;script&gt;alert(" in html


def test_bp07_report_texts_are_escaped(session, fake_weasyprint, tmp_path):
    """BP-07: títulos y contenido de secciones del informe con ``<script>`` se escapan."""
    from docpro_backend.services.pdf_service import render_report_pdf

    report = make_report(session, sections=[{"title": _XSS, "content": _XSS, "subsections": []}])
    render_report_pdf(report, None, None, None, None, tmp_path / "r.pdf")
    html = fake_weasyprint.last_html
    assert "<script>alert" not in html
    assert html.count("&lt;script&gt;alert(") >= 2


# ── BP-08: árbol de secciones ───────────────────────────────────────────────

def _sec(id, title, parent=None, pos=1, content="texto", content_json=None):
    from docpro_backend.dtos.reports import ReportSectionReadModel

    return ReportSectionReadModel(id=id, parent_id=parent, title=title, content=content,
                                  content_json=content_json, position=pos)


def test_bp08_sections_tree_numbering_and_context():
    """BP-08: numeración 1, 1.1, 1.2, 2; las secciones de contexto (``content_json``
    sin ``content``) no llevan número ni consumen uno."""
    from docpro_backend.services.pdf_service import _build_sections_tree

    ctx = json.dumps({"local": "Sala de bombas"})
    tree = _build_sections_tree([
        _sec(1, "Trabajo efectuado", pos=0, content=None, content_json=ctx),
        _sec(2, "Diagnóstico", pos=1),
        _sec(3, "Recomendaciones", pos=2),
        _sec(4, "Mediciones", parent=2, pos=1),
        _sec(5, "Datos de placa", parent=2, pos=2, content=None, content_json=ctx),
        _sec(6, "Inspección", parent=2, pos=3),
    ])
    flat = [(n["section"].title, n["number"], n["is_context"]) for n in tree]
    assert flat == [("Trabajo efectuado", "", True), ("Diagnóstico", "1", False), ("Recomendaciones", "2", False)]
    children = [(c["section"].title, c["number"]) for c in tree[1]["children"]]
    assert children == [("Mediciones", "1.1"), ("Datos de placa", ""), ("Inspección", "1.2")]
    assert tree[0]["content_json_parsed"] == {"local": "Sala de bombas"}


# ── BP-10: XMP ──────────────────────────────────────────────────────────────

@pytest.mark.weasyprint
def test_bp10_xmp_metadata_roundtrip(session, tmp_path):
    """BP-10: el PDF de una cotización lleva sus datos como JSON en metadatos XMP
    recuperables (interfaz mínima supuesta: algún JSON con el número del documento
    dentro del XMP del PDF)."""
    import fitz

    from docpro_backend.services.pdf_service import render_quote_pdf

    quote = make_quote(session)
    out = render_quote_pdf(quote, None, tmp_path / "q.pdf")
    with fitz.open(out) as pdf:
        xmp = pdf.get_xml_metadata() or ""
    assert quote.number in xmp and "{" in xmp


def test_bp10_xmp_skips_non_document_models(tmp_path, caplog):
    """BP-10: con datos de ejemplo (vista previa del tema en Ajustes, que no es un
    dataclass) no se escriben metadatos ni se registra un error."""
    import logging

    from docpro_backend.services.pdf_service import _embed_xmp

    pdf = tmp_path / "preview.pdf"
    pdf.write_bytes(b"%PDF-1.4 sin tocar")
    with caplog.at_level(logging.ERROR):
        _embed_xmp(pdf, "quote", SimpleNamespace(number="COT-0001"))
    assert pdf.read_bytes() == b"%PDF-1.4 sin tocar"
    assert not caplog.records


@pytest.mark.parametrize(("value", "expected"), [(1234.5, "1234,5"), (0.001, "0,001"), (2.50, "2,5")])
def test_bp02_fmt_qty_decimal_edge_cases(value, expected):
    """BP-02 (bordes): sin separador de miles ni ceros sobrantes."""
    from docpro_backend.services.pdf_service import _fmt_qty

    assert _fmt_qty(value) == expected
