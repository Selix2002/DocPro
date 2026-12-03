"""PDF: formato CLP half-up, IVA en la plantilla de cotización y fecha de emisión
del informe. Usa ``fake_weasyprint`` e inspecciona el HTML renderizado."""
from __future__ import annotations

import dataclasses
import re
from types import SimpleNamespace

import pytest

from tests.factories import make_quote, make_report
from tests.support import expected_totals, parse_clp


# ── BP-01 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(0, "$ 0", id="cero"),
        pytest.param(1234567, "$ 1.234.567", id="miles"),
        pytest.param(999.4, "$ 999", id="redondea-abajo"),
        pytest.param(12345.5, "$ 12.346", id="12345.5"),
        pytest.param(2.5, "$ 3", id="2.5-half-up"),
        pytest.param(0.5, "$ 1", id="0.5-half-up"),
        pytest.param(158.5, "$ 159", id="158.5-half-up"),
    ],
)
def test_bp01_fmt_clp(value, expected):
    """BP-01: _fmt_clp: 0; 1234567 → $ 1.234.567; half-up: 2,5 → $ 3, 12345,5 → $ 12.346."""
    from docpro_backend.services.pdf_service import _fmt_clp

    assert _fmt_clp(value) == expected


def test_bp01_fmt_clp_negative_keeps_sign_and_grouping():
    """BP-01 (negativos): conserva el signo y la agrupación de miles.
    El sentido del half-up para negativos no está definido en la sección 2."""
    from docpro_backend.services.pdf_service import _fmt_clp

    out = _fmt_clp(-1234567)
    assert "-" in out and "1.234.567" in out


# ── Totales renderizados en quote.html.j2 ───────────────────────────────────

_ROW = re.compile(
    r'<span class="total-label">(?P<label>.*?)</span>\s*<span class="total-amount">(?P<amount>.*?)</span>',
    re.S,
)


def _render_totals(quote, fake) -> dict[str, str]:
    from docpro_backend.services.pdf_service import render_quote_pdf

    render_quote_pdf(quote, None, _tmp_pdf())
    rows = [(m["label"].strip(), m["amount"].strip()) for m in _ROW.finditer(fake.last_html)]
    assert len(rows) == 3, rows
    return {"neto": rows[0], "iva": rows[1], "total": rows[2]}


def _tmp_pdf():
    import tempfile
    from pathlib import Path

    return Path(tempfile.gettempdir()) / "cotización.pdf"


def test_bp04_iva_off_shows_zero_and_total_equals_neto(session, fake_weasyprint):
    """BP-04: show_iva=False → "I.V.A (0%)", $ 0 y TOTAL = Neto."""
    quote = make_quote(session, items=[(2, "Bomba", 15000), (1, "Válvula", 8990)], show_iva=False)
    t = _render_totals(quote, fake_weasyprint)
    assert t["iva"] == ("I.V.A (0%)", "$ 0")
    assert t["total"][1] == t["neto"][1] == "$ 38.990"


@pytest.mark.parametrize(
    "pairs",
    [
        pytest.param([(2, 15000), (1, 8990)], id="iva-7408.1"),
        pytest.param([(1, 150)], id="iva-28.5"),
    ],
)
def test_bp04_iva_on_shows_19_percent_in_whole_pesos(session, fake_weasyprint, pairs):
    """BP-04: show_iva=True → "I.V.A (19%)" e IVA en pesos enteros half-up."""
    quote = make_quote(session, items=[(q, "Ítem", p) for q, p in pairs], show_iva=True)
    t = _render_totals(quote, fake_weasyprint)
    exp = expected_totals(pairs)
    assert t["iva"][0] == "I.V.A (19%)"
    assert parse_clp(t["iva"][1]) == exp["iva"]


@pytest.mark.parametrize(
    "pairs",
    [
        pytest.param([(2, 15000), (1, 8990)], id="enteros"),
        pytest.param([(1, 150)], id="iva-x.5"),
        pytest.param([(2.5, 333)], id="subtotal-832.5"),
        pytest.param([(1.5, 1001), (2.5, 1)], id="dos-subtotales-x.5"),
    ],
)
def test_bp05_displayed_neto_plus_iva_equals_total(session, fake_weasyprint, pairs):
    """BP-05: Neto + IVA mostrados == Total mostrado (sin diferencia de $1)."""
    quote = make_quote(session, items=[(q, "Ítem", p) for q, p in pairs], show_iva=True)
    t = _render_totals(quote, fake_weasyprint)
    assert parse_clp(t["neto"][1]) + parse_clp(t["iva"][1]) == parse_clp(t["total"][1])


# ── BP-06 ───────────────────────────────────────────────────────────────────

def test_bp06_report_pdf_shows_saved_issue_date(session, fake_weasyprint):
    """BP-06: report.html.j2 muestra la fecha de emisión guardada, no created_at.

    Interfaz mínima supuesta: el read model del informe expone ``issue_date``."""
    from docpro_backend.services.pdf_service import render_report_pdf

    report = make_report(session)
    fields = {f.name: getattr(report, f.name) for f in dataclasses.fields(report)}
    model = SimpleNamespace(**{**fields, "issue_date": "2025-06-15"})
    render_report_pdf(model, None, None, None, None, _tmp_pdf())
    assert "15/06/2025" in fake_weasyprint.last_html
