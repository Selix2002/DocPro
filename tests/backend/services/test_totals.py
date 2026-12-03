"""IVA y redondeo (sección 2 + supuesto 10.2 confirmado): subtotales, neto, IVA y
total en pesos enteros half-up; IVA desactivado → iva = 0 y total = neto."""
from __future__ import annotations

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from tests.factories import make_client
from tests.support import expected_totals, is_whole


def _items(pairs):
    return [
        {"quantity": q, "description": f"Ítem {i}", "unit_price": p, "position": i}
        for i, (q, p) in enumerate(pairs, start=1)
    ]


# ── BR-13 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "pairs",
    [
        pytest.param([], id="vacio"),
        pytest.param([(2, 50)], id="neto100-iva-exacto"),
        pytest.param([(2, 15000), (1, 8990)], id="iva-con-decimales"),
        pytest.param([(1, 150)], id="iva-28.5-half-up-29"),
        pytest.param([(2.5, 333)], id="subtotal-832.5"),
        pytest.param([(1.5, 3), (0.5, 3)], id="dos-subtotales-x.5"),
    ],
)
def test_br13_calc_totals_whole_pesos_half_up(pairs):
    """BR-13: _calc_totals: vacío → 0/0/0; subtotales, neto e IVA en pesos enteros
    half-up; total = neto + iva."""
    from docpro_backend.repositories.quotes.quotes import _calc_totals

    exp = expected_totals(pairs)
    neto, iva, total, items = _calc_totals(1, _items(pairs))

    assert [qi.subtotal for qi in items] == exp["subtotals"]
    assert (neto, iva, total) == (exp["neto"], exp["iva"], exp["total"])
    assert all(is_whole(v) for v in (neto, iva, total, *[qi.subtotal for qi in items]))


# ── BR-14 ───────────────────────────────────────────────────────────────────

def test_br14_iva_off_saves_zero_and_reactivating_recalculates(session):
    """BR-14: con show_iva=False se guarda iva = 0 y total = neto; al reactivarlo,
    el IVA 19 % se recalcula (half-up)."""
    from docpro_backend.repositories import QuoteRepository

    client = make_client(session)
    repo = QuoteRepository(session)
    pairs = [(2, 15000), (1, 8990)]
    doc, quote = repo.create(client.id, "COT-0001", "2026-12-01", show_iva=False, items=_items(pairs))
    assert (quote.iva, quote.total) == (0, quote.neto)

    _, quote = repo.update(doc.id, "2026-12-01", show_iva=True, items=_items(pairs))
    exp = expected_totals(pairs, show_iva=True)
    assert (quote.neto, quote.iva, quote.total) == (exp["neto"], exp["iva"], exp["total"])

    _, quote = repo.update(doc.id, "2026-12-01", show_iva=False, items=_items(pairs))
    assert (quote.iva, quote.total) == (0, quote.neto)


# ── BR-15 ───────────────────────────────────────────────────────────────────

_qty = st.decimals(min_value="0", max_value="1000", places=3, allow_nan=False, allow_infinity=False)
_price = st.decimals(min_value="0", max_value="5000000", places=2, allow_nan=False, allow_infinity=False)


@given(pairs=st.lists(st.tuples(_qty, _price), max_size=8))
# Casos límite donde el bancario ≠ half-up: neto × 0,19 termina en ,5 con parte entera par.
@example(pairs=[(1, 150)])   # 28,5 → 29 (bancario: 28)
@example(pairs=[(1, 350)])   # 66,5 → 67 (bancario: 66)
@example(pairs=[(1, 550)])   # 104,5 → 105 (bancario: 104)
@example(pairs=[(2.5, 333)])  # subtotal 832,5 → 833
def test_br15_totals_invariants_property(pairs):
    """BR-15 (hypothesis): para cualquier conjunto de ítems, neto + iva == total,
    todo en pesos enteros, e iva == half_up(neto × 0,19)."""
    from docpro_backend.repositories.quotes.quotes import _calc_totals

    pairs = [(float(q), float(p)) for q, p in pairs]
    neto, iva, total, items = _calc_totals(1, _items(pairs))
    exp = expected_totals(pairs)

    assert all(is_whole(v) for v in (neto, iva, total))
    assert neto + iva == total
    assert (neto, iva, total) == (exp["neto"], exp["iva"], exp["total"])


# ── BS-12 ───────────────────────────────────────────────────────────────────

def test_bs12_services_respect_show_iva(session):
    """BS-12: create_quote y update_quote con show_iva=False guardan iva=0 y
    total=neto; alternar True ↔ False recalcula."""
    from docpro_backend.dtos import QuoteInput, QuoteItemInput
    from docpro_backend.services import quote_service

    client = make_client(session)
    pairs = [(3, 12990), (1, 4500)]
    items = [QuoteItemInput(quantity=q, description="x", unit_price=p) for q, p in pairs]

    def inp(show_iva):
        return QuoteInput(client_id=client.id, number="", issue_date="2026-12-01",
                          show_iva=show_iva, items=items)

    q = quote_service.create_quote(session, inp(False))
    assert (q.show_iva, q.iva, q.total) == (False, 0, q.neto)

    q = quote_service.update_quote(session, q.document_id, inp(True))
    exp = expected_totals(pairs, show_iva=True)
    assert (q.show_iva, q.neto, q.iva, q.total) == (True, exp["neto"], exp["iva"], exp["total"])

    q = quote_service.update_quote(session, q.document_id, inp(False))
    assert (q.show_iva, q.iva, q.total) == (False, 0, q.neto)
