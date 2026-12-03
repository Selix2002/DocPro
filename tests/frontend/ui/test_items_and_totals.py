"""Parseo numérico de la tabla de ítems (sección 2) y barra de totales.

Regla: la coma es siempre decimal; el punto es separador de miles solo si va
seguido de grupos exactos de 3 dígitos; en otro caso es decimal.
"""
from __future__ import annotations

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tests.support import expected_totals, parse_clp

pytestmark = pytest.mark.ui


def _invalid(text: str) -> bool:
    """"Inválido": ``_parse_float`` lanza ``ValueError`` o devuelve ``None``."""
    from docpro_frontend.quote.views.items_table import _parse_float

    try:
        return _parse_float(text) is None
    except ValueError:
        return True


# ── UI-11 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("2.5", 2.5, id="2.5"),
        pytest.param("10.00", 10.0, id="10.00"),
        pytest.param("1.2345", 1.2345, id="1.2345"),
        pytest.param("1.234", 1234.0, id="1.234"),
        pytest.param("1.234.567", 1234567.0, id="1.234.567"),
        pytest.param("1,5", 1.5, id="1,5"),
        pytest.param("1.234,56", 1234.56, id="1.234,56"),
        pytest.param("$ 10.000", 10000.0, id="$ 10.000"),
    ],
)
def test_ui11_parse_matrix_valid(text, expected):
    """UI-11: matriz de la regla de parseo (casos válidos)."""
    from docpro_frontend.quote.views.items_table import _parse_float

    assert _parse_float(text) == pytest.approx(expected)


@pytest.mark.parametrize("text", ["1.23.4", "abc", "-5"])
def test_ui11_parse_matrix_invalid(text):
    """UI-11: agrupación incoherente, no numérico o negativo → inválido."""
    assert _invalid(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [("", 0.0), ("   ", 0.0), ("0.500", 0.5), ("1234.5", 1234.5), ("12.345,6", 12345.6), ("1.000.000", 1e6)],
)
def test_ui11_parse_edge_cases(text, expected):
    """UI-11 (bordes): vacío → 0; un grupo que empieza en 0 no es de miles."""
    from docpro_frontend.quote.views.items_table import _parse_float

    assert _parse_float(text) == pytest.approx(expected)


@pytest.mark.parametrize("text", ["1,2,3", "1.234,", ",5", "1..5", "1.2345,6"])
def test_ui11_parse_more_invalid(text):
    """UI-11 (bordes): comas repetidas, partes vacías o miles mal agrupados → inválido."""
    assert _invalid(text)


def test_ui11_invalid_cell_is_marked_and_counts_as_zero(qtbot):
    """UI-11: una celda inválida se marca (propiedad ``invalid`` y tooltip), cuenta
    como 0 en el subtotal y se desmarca al corregirla."""
    from docpro_frontend.quote.views.items_table import ItemsTable, _COL_QTY

    table = ItemsTable()
    qtbot.addWidget(table)
    table.set_data([{"position": 1, "quantity": 2, "description": "Ítem", "unit_price": 1000}])
    qty_w = table._table.cellWidget(0, _COL_QTY)

    qty_w.setText("1.23.4")
    assert qty_w.property("invalid") is True and qty_w.toolTip()
    assert table.get_data()[0]["quantity"] == 0.0
    assert table._totals._last[0] == 0

    qty_w.setText("2,5")
    assert qty_w.property("invalid") is False and not qty_w.toolTip()
    assert table._totals._last[0] == 2_500


# ── UI-12 ───────────────────────────────────────────────────────────────────

def _roundtrip(qty: float, price: float):
    from docpro_frontend.quote.views.items_table import ItemsTable, _COL_QTY

    table = ItemsTable()
    try:
        table.set_data([{"position": 1, "quantity": qty, "description": "Ítem ñ", "unit_price": price}])
        shown = table._table.cellWidget(0, _COL_QTY).text()
        return table.get_data()[0], shown
    finally:
        table.deleteLater()


def test_ui12_decimal_quantity_roundtrip_with_comma(qapp):
    """UI-12: set_data(2.5) se muestra como "2,5" y get_data() devuelve 2.5."""
    row, shown = _roundtrip(2.5, 1000)
    assert shown == "2,5"
    assert row["quantity"] == 2.5


_qty = st.decimals(min_value="0.001", max_value="99999", places=3).map(float)
_price = st.integers(min_value=0, max_value=50_000_000).map(float)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=60)
@given(qty=_qty, price=_price)
def test_ui12_roundtrip_property(qapp, qty, price):
    """UI-12 (hypothesis): set_data(x) → get_data() == x."""
    row, _ = _roundtrip(qty, price)
    assert row["quantity"] == pytest.approx(qty)
    assert row["unit_price"] == pytest.approx(price)


# ── UI-14 ───────────────────────────────────────────────────────────────────

def _totals_texts(table) -> dict[str, tuple[str, str]]:
    bar = table._totals
    return {
        name: (row["label"].text(), row["value"].text())
        for name, row in (("neto", bar._neto_row), ("iva", bar._iva_row), ("total", bar._total_row))
    }


def _table_with(qtbot, pairs):
    from docpro_frontend.quote.views.items_table import ItemsTable

    table = ItemsTable()
    qtbot.addWidget(table)
    table.set_data([
        {"position": i, "quantity": q, "description": "Ítem", "unit_price": p}
        for i, (q, p) in enumerate(pairs, start=1)
    ])
    return table


def test_ui14_iva_toggle_labels_and_values(qtbot):
    """UI-14: IVA off → "IVA (0%)", $ 0 y Total = Neto; on → restaura el 19 %."""
    table = _table_with(qtbot, [(2, 15000), (1, 8990)])
    exp = expected_totals([(2, 15000), (1, 8990)])

    table.set_show_iva(False)
    t = _totals_texts(table)
    assert t["iva"] == ("IVA (0%)", "$ 0")
    assert t["total"][1] == t["neto"][1] == "$ 38.990"

    table.set_show_iva(True)
    t = _totals_texts(table)
    assert t["iva"][0] == "IVA (19%)"
    assert parse_clp(t["iva"][1]) == exp["iva"]
    assert parse_clp(t["total"][1]) == exp["total"]


@pytest.mark.parametrize(
    "pairs",
    [
        pytest.param([(2, 15000), (1, 8990)], id="enteros"),
        pytest.param([(1, 150)], id="iva-28.5"),
        pytest.param([(2.5, 333)], id="subtotal-832.5"),
    ],
)
def test_ui14_displayed_totals_are_consistent(qtbot, pairs):
    """UI-14: Neto + IVA mostrados == Total mostrado, con los valores half-up esperados."""
    table = _table_with(qtbot, pairs)
    t = _totals_texts(table)
    exp = expected_totals(pairs)
    shown = {k: parse_clp(v[1]) for k, v in t.items()}
    assert shown["neto"] + shown["iva"] == shown["total"]
    assert shown == {"neto": exp["neto"], "iva": exp["iva"], "total": exp["total"]}
