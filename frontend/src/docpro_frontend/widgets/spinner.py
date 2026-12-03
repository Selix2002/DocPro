"""Indicador de carga giratorio (arco animado) pintado con ``QPainter``.

Toma los colores de ``theme.current`` en cada repintado, así que sigue al modo
claro/oscuro sin hojas de estilo. El timer solo corre mientras el widget está
visible: un spinner oculto no consume CPU.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

import docpro_frontend.theme as theme

FRAME_MS = 30        # ~33 cuadros por segundo
STEP_DEG = 12        # grados que avanza el arco en cada cuadro
ARC_SPAN_DEG = 100   # largo del arco que gira


class Spinner(QWidget):
    """Arco que gira sobre un anillo tenue. ``color_key`` es una clave de
    ``theme.current`` (``"blue"`` para informes, ``"amber"`` para cotizaciones)."""

    def __init__(self, size: int = 36, color_key: str = "blue", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._size = size
        self._color_key = color_key
        self._angle = 0
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._advance)

    # ── API ───────────────────────────────────────────────────────────

    def angle(self) -> int:
        return self._angle

    def is_spinning(self) -> bool:
        return self._timer.isActive()

    def set_color_key(self, key: str) -> None:
        self._color_key = key
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 (API de Qt)
        return QSize(self._size, self._size)

    # ── Animación ─────────────────────────────────────────────────────

    def showEvent(self, event) -> None:  # noqa: N802 (API de Qt)
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802 (API de Qt)
        self._timer.stop()
        super().hideEvent(event)

    def _advance(self) -> None:
        self._angle = (self._angle + STEP_DEG) % 360
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 (API de Qt)
        t = theme.current
        width = max(3.0, self._size / 9)
        margin = width / 2 + 1
        rect = QRectF(margin, margin, self._size - 2 * margin, self._size - 2 * margin)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        track = QPen(QColor(t.get("border", "#E5E7EB")), width)
        painter.setPen(track)
        painter.drawEllipse(rect)

        arc = QPen(QColor(t.get(self._color_key, t.get("blue", "#1D4ED8"))), width)
        arc.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(arc)
        # drawArc usa 1/16 de grado; ángulo positivo = antihorario, por eso el signo.
        painter.drawArc(rect, -self._angle * 16, ARC_SPAN_DEG * 16)
        painter.end()
