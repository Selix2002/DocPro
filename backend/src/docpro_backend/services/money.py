"""Reglas de dinero y cantidades (CLP), compartidas por el backend, el PDF y la UI.

- Subtotales, neto, IVA y total se guardan en pesos enteros, redondeados half-up
  (2,5 → 3), no con el redondeo bancario de ``round()``.
- IVA desactivado: ``iva = 0`` y ``total = neto``.
- Entrada numérica: la coma es siempre decimal; el punto es separador de miles
  solo si va seguido de grupos exactos de 3 dígitos ("1.234" → 1234); en otro
  caso es decimal ("2.5" → 2,5).
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

IVA_RATE = Decimal("0.19")

# Parte entera con puntos de miles: el primer grupo no empieza en 0 ("0.500" es decimal).
_THOUSANDS = r"[1-9]\d{0,2}(?:\.\d{3})+"
_RE_THOUSANDS = re.compile(rf"{_THOUSANDS}")
_RE_DOT_DECIMAL = re.compile(r"\d+(?:\.\d+)?")
_RE_COMMA_DECIMAL = re.compile(rf"(?P<int>{_THOUSANDS}|\d+),(?P<dec>\d+)")


def _dec(value) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def half_up(value) -> int:
    """Redondeo CLP a pesos enteros, half-up (2,5 → 3; -2,5 → -3)."""
    return int(_dec(value).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def line_subtotal(quantity, unit_price) -> int:
    """Subtotal de una línea en pesos enteros (cantidad × precio, half-up)."""
    return half_up(_dec(quantity) * _dec(unit_price))


def calc_totals(
    lines: Iterable[tuple[float, float]], show_iva: bool = True
) -> tuple[list[int], int, int, int]:
    """``(subtotales, neto, iva, total)`` para pares ``(cantidad, precio)``."""
    subtotals = [line_subtotal(q, p) for q, p in lines]
    neto = sum(subtotals)
    iva = half_up(Decimal(neto) * IVA_RATE) if show_iva else 0
    return subtotals, neto, iva, neto + iva


def fmt_clp(value) -> str:
    """12345.5 → ``'$ 12.346'`` (half-up, punto como separador de miles)."""
    return f"$ {half_up(value):,}".replace(",", ".")


def fmt_qty(value) -> str:
    """3.0 → ``'3'``; 2.5 → ``'2,5'`` (coma decimal, sin separador de miles)."""
    text = format(_dec(value).normalize(), "f")
    return text.replace(".", ",")


def parse_number(text: str) -> float | None:
    """Interpreta un número escrito por el usuario según la regla de la sección 2.

    Vacío → 0.0. Ignora ``$`` y espacios. Devuelve ``None`` si el texto no es un
    número no negativo válido ("abc", "-5", "1.23.4")."""
    clean = re.sub(r"[\s$ ]", "", text or "")
    if not clean:
        return 0.0
    if m := _RE_COMMA_DECIMAL.fullmatch(clean):
        return float(f"{m['int'].replace('.', '')}.{m['dec']}")
    if _RE_THOUSANDS.fullmatch(clean):
        return float(clean.replace(".", ""))
    if _RE_DOT_DECIMAL.fullmatch(clean):
        return float(clean)
    return None
