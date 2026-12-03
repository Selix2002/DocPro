"""Helpers compartidos por los tests: reglas de negocio de referencia (sección 2
del plan) y utilidades para inspeccionar widgets.

Las funciones de referencia (``half_up``, ``expected_totals``) codifican la regla
confirmada, NO la implementación actual: son el oráculo de los tests.
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

# ── Motivos de xfail ────────────────────────────────────────────────────────
# Los bugs de la sección 8 del plan (y los nuevos que encontraron los tests)
# se corrigieron el 3 dic 2026: ya no queda ningún test marcado como xfail.
# Un bug nuevo conocido se documenta aquí como constante y se usa en
# ``@pytest.mark.xfail(strict=True, reason=...)`` hasta corregirlo.


# ── Reglas de referencia ────────────────────────────────────────────────────

IVA_RATE = Decimal("0.19")


def half_up(value) -> int:
    """Redondeo CLP confirmado: half-up a pesos enteros (2,5 → 3)."""
    return int(Decimal(str(value)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def expected_totals(items, show_iva: bool = True) -> dict:
    """Totales esperados según la sección 2 y el supuesto 10.2 (confirmado):
    subtotales, neto, IVA y total en pesos enteros half-up; IVA off → iva 0."""
    subtotals = [half_up(Decimal(str(q)) * Decimal(str(p))) for q, p in items]
    neto = sum(subtotals)
    iva = half_up(Decimal(neto) * IVA_RATE) if show_iva else 0
    return {"subtotals": subtotals, "neto": neto, "iva": iva, "total": neto + iva}


def is_whole(value) -> bool:
    return float(value).is_integer()


def parse_clp(text: str) -> int:
    """'$ 1.234.567' → 1234567 (formato de visualización CLP)."""
    digits = re.sub(r"[^\d-]", "", text)
    return int(digits) if digits not in ("", "-") else 0


# ── RUT ─────────────────────────────────────────────────────────────────────

def rut_util():
    """``docpro_backend.services.rut`` (``normalize_rut``, ``is_valid_rut``)."""
    from docpro_backend.services import rut

    return rut


# ── Widgets ─────────────────────────────────────────────────────────────────

def visible_texts(widget, pattern: str) -> list[str]:
    """Textos de los QLabel visibles (relativo a ``widget``) que casan con ``pattern``."""
    from PySide6.QtWidgets import QLabel

    rx = re.compile(pattern, re.IGNORECASE)
    return [
        lbl.text()
        for lbl in widget.findChildren(QLabel)
        if lbl.isVisibleTo(widget) and rx.search(lbl.text() or "")
    ]


def label_texts(widget, pattern: str) -> list[str]:
    """Como ``visible_texts`` pero sin exigir visibilidad."""
    from PySide6.QtWidgets import QLabel

    rx = re.compile(pattern, re.IGNORECASE)
    return [lbl.text() for lbl in widget.findChildren(QLabel) if rx.search(lbl.text() or "")]


def type_text(widget, text: str) -> None:
    """Teclea ``text`` en ``widget`` como un usuario (emite ``textEdited``).

    ``QTest.keyClicks`` aborta el proceso con caracteres no ASCII (ñ, tildes:
    ASSERT en qasciikey.cpp), así que se envían ``QKeyEvent`` con el texto."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication

    for ch in text:
        key = ord(ch.upper()) if ch.isascii() and ch.isalnum() else Qt.Key.Key_unknown
        for etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(widget, QKeyEvent(etype, key, Qt.KeyboardModifier.NoModifier, ch))
