"""Observaciones anidadas de la cotización (v1.0.5), backend: persistencia y
render en el PDF (OB-05). IDs nuevos; catálogo en ``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

import re


from tests.factories import make_client

TREE = [
    {"title": "Plazos", "content": "Entrega en 10 días\n\nPago a 30 días", "children": [
        {"title": "Despacho", "content": "", "children": [
            {"title": "", "content": "Retiro en bodega", "children": []},
        ]},
    ]},
    {"title": "", "content": "", "children": []},
    {"title": "Garantía", "content": "6 meses", "children": []},
]


def _create(session, obs_json):
    from docpro_backend.dtos.quotes import QuoteInput, QuoteItemInput
    from docpro_backend.services.quote_service import create_quote

    client = make_client(session)
    return create_quote(session, QuoteInput(
        client_id=client.id, number="", issue_date="2026-12-01", observations_json=obs_json,
        items=[QuoteItemInput(quantity=1, description="Ítem", unit_price=1000, position=1)],
    ))


def test_ob05_observations_json_roundtrip_and_update(session):
    """OB-05: el árbol se guarda como JSON (con ñ y tildes sin escapar) y vuelve
    idéntico; ``update_quote`` lo reemplaza; ``[]``/``None`` se guarda como NULL."""
    from sqlalchemy import text

    from docpro_backend.dtos.quotes import QuoteInput
    from docpro_backend.services.quote_service import get_quote, update_quote

    quote = _create(session, TREE)
    assert get_quote(session, quote.document_id).observations_json == TREE
    raw = session.execute(text("SELECT observations_json FROM quotes WHERE document_id = :d"),
                          {"d": quote.document_id}).scalar()
    assert "Garantía" in raw and "días" in raw

    new = [{"title": "Único", "content": "texto", "children": []}]
    update_quote(session, quote.document_id, QuoteInput(client_id=quote.client_id, number=quote.number,
                                                         issue_date="2026-12-01", observations_json=new))
    assert get_quote(session, quote.document_id).observations_json == new
    for empty in ([], None):
        update_quote(session, quote.document_id, QuoteInput(client_id=quote.client_id, number=quote.number,
                                                             issue_date="2026-12-01", observations_json=empty))
        assert get_quote(session, quote.document_id).observations_json is None


def test_ob05_pdf_renders_numbered_tree(session, fake_weasyprint, tmp_path):
    """OB-05: el PDF numera 1., 1.1., 1.1.1. con sangría por nivel, una viñeta por
    línea no vacía, y omite las subsecciones vacías."""
    from docpro_backend.services.pdf_service import render_quote_pdf

    quote = _create(session, TREE)
    render_quote_pdf(quote, None, tmp_path / "q.pdf")
    html = fake_weasyprint.last_html
    nums = re.findall(r'<span class="obs-num">([\d.]+)</span>\s*([^<]*?)\s*</p>', html)
    # El número de "Garantía" (hoy "3.") lo fija test_ob05_pdf_numbering_skips_empty.
    assert nums[:3] == [("1.", "Plazos"), ("1.1.", "Despacho"), ("1.1.1.", "")]
    assert len(nums) == 4 and nums[3][1] == "Garantía"
    assert re.findall(r"margin-left: (\d+)px", html)[:3] == ["0", "18", "36"]
    assert "<li><span>Entrega en 10 días</span></li>" in html and "<li><span>Pago a 30 días</span></li>" in html
    assert html.count("<li><span>") == 4


def test_ob05_pdf_numbering_skips_empty(session, fake_weasyprint, tmp_path):
    """OB-05: una subsección vacía no consume número, en la raíz ni anidada
    (el editor guarda hijos vacíos, así que el PDF no debe mostrar "1.2." sin "1.1.")."""
    from docpro_backend.services.pdf_service import render_quote_pdf

    tree = [
        {"title": "Plazos", "content": "", "children": [
            {"title": "", "content": "", "children": []},
            {"title": "Despacho", "content": "", "children": []},
        ]},
        {"title": "", "content": "", "children": []},
        {"title": "Garantía", "content": "6 meses", "children": []},
    ]
    quote = _create(session, tree)
    render_quote_pdf(quote, None, tmp_path / "q.pdf")
    nums = re.findall(r'<span class="obs-num">([\d.]+)</span>\s*([^<]*?)\s*</p>', fake_weasyprint.last_html)
    assert nums == [("1.", "Plazos"), ("1.1.", "Despacho"), ("2.", "Garantía")]


def test_ob05_pdf_without_observations_has_no_section(session, fake_weasyprint, tmp_path):
    """OB-05: sin observaciones no aparece el bloque "Observaciones"."""
    from docpro_backend.services.pdf_service import render_quote_pdf

    quote = _create(session, None)
    render_quote_pdf(quote, None, tmp_path / "q.pdf")
    assert 'class="obs-title"' not in fake_weasyprint.last_html
