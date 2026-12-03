"""Overlay de carga reutilizable: cubre un widget con un velo, un spinner y un
mensaje mientras corre una tarea en segundo plano.

- ``LoadingOverlay.for_widget(w)`` devuelve el overlay de ``w`` (lo crea la
  primera vez); ``start(msg)`` / ``stop()`` llevan un contador, así que dos
  tareas seguidas no lo cierran antes de tiempo.
- La entrada (clics, rueda, teclado y atajos) hacia ``w`` y sus descendientes se
  bloquea desde ``start()``; el velo se muestra recién tras ``delay_ms`` para que
  las tareas rápidas no parpadeen.
- Es un widget hijo (no una ventana): funciona dentro de la escena del
  ``ZoomableView``. Para cubrir toda la app, se usa sobre la ``QMainWindow``.

Lo normal es usarlo a través de ``services/busy.py`` (``run_busy`` /
``busy_overlay``), que garantizan el ``stop()``.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QVBoxLayout, QWidget

import docpro_frontend.theme as theme
from docpro_frontend.widgets.spinner import Spinner

SHOW_DELAY_MS = 300
DEFAULT_MESSAGE = "Cargando…"
VEIL_ALPHA = 170  # 0–255: cuánto tapa el velo el contenido de abajo

_BLOCKED_EVENTS = frozenset({
    QEvent.Type.MouseButtonPress,
    QEvent.Type.MouseButtonRelease,
    QEvent.Type.MouseButtonDblClick,
    QEvent.Type.Wheel,
    QEvent.Type.KeyPress,
    QEvent.Type.KeyRelease,
    QEvent.Type.Shortcut,
    QEvent.Type.ShortcutOverride,
    QEvent.Type.ContextMenu,
    QEvent.Type.TouchBegin,
})

_CARD_STYLE = """
QFrame#LoadingCard {
    background: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 12px;
}
QLabel#LoadingMessage {
    color: #374151;
    background: transparent;
    font-size: 16px;
}
"""


class LoadingOverlay(QWidget):
    def __init__(self, parent: QWidget, delay_ms: int = SHOW_DELAY_MS) -> None:
        super().__init__(parent)
        self.setObjectName("LoadingOverlay")
        self._count = 0
        self._messages: list[str] = []
        self._filtering = False
        self.hide()
        self.setCursor(Qt.CursorShape.BusyCursor)

        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.setInterval(max(0, delay_ms))
        self._delay.timeout.connect(self._reveal)

        self._card = QFrame(self)
        self._card.setObjectName("LoadingCard")
        self._card.setStyleSheet(_CARD_STYLE)
        lay = QVBoxLayout(self._card)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(14)
        self._spinner = Spinner(40, "blue", self._card)
        lay.addWidget(self._spinner, 0, Qt.AlignmentFlag.AlignHCenter)
        self._label = QLabel(DEFAULT_MESSAGE, self._card)
        self._label.setObjectName("LoadingMessage")
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setWordWrap(True)
        lay.addWidget(self._label)
        # El tamaño del padre se sigue desde el filtro de la app, instalado solo
        # mientras hay tareas (``_set_filtering``).

    # ── Fábrica ───────────────────────────────────────────────────────

    @classmethod
    def for_widget(cls, widget: QWidget) -> "LoadingOverlay":
        """El overlay de ``widget`` (uno por widget; se crea la primera vez)."""
        existing = widget.findChild(cls, "LoadingOverlay", Qt.FindChildOption.FindDirectChildrenOnly)
        return existing if existing is not None else cls(widget)

    # ── API ───────────────────────────────────────────────────────────

    def start(self, message: str = DEFAULT_MESSAGE, immediate: bool = False) -> None:
        """``immediate``: se muestra y se pinta ya, sin retardo. Para trabajo que
        ocupa el hilo de la interfaz (cambiar el tema, recargar pantallas), en el
        que el retardo nunca llegaría a dispararse."""
        self._messages.append(message or DEFAULT_MESSAGE)
        self._label.setText(self._messages[-1])
        self._count += 1
        if self._count == 1:
            self._set_filtering(True)
        if immediate:
            self._delay.stop()
            self._reveal()
            self._flush()
        elif self._count == 1:
            if self._delay.interval() == 0:
                self._reveal()
            else:
                self._delay.start()

    def stop(self) -> None:
        if self._count == 0:
            return
        self._count -= 1
        if self._messages:
            self._messages.pop()
        if self._count:
            self._label.setText(self._messages[-1])  # vuelve al mensaje de la tarea exterior
            return
        self._delay.stop()
        self._set_filtering(False)
        self.hide()

    def set_message(self, message: str) -> None:
        self._label.setText(message or DEFAULT_MESSAGE)

    def message(self) -> str:
        return self._label.text()

    def is_busy(self) -> bool:
        return self._count > 0

    def pending(self) -> int:
        """Tareas en curso (``start`` sin su ``stop``)."""
        return self._count

    def set_accent(self, color_key: str) -> None:
        """Color del spinner: clave de ``theme.current`` (``amber``, ``blue``…)."""
        self._spinner.set_color_key(color_key)

    # ── Interno ───────────────────────────────────────────────────────

    @property
    def _target(self) -> QWidget:
        # Sin referencia Python al padre: el ciclo padre↔overlay haría que el GC
        # destruyera la ventana en cualquier momento (p. ej. en medio de un
        # cambio de foco de Qt).
        return self.parentWidget()

    def _reveal(self) -> None:
        if not self._count:
            return
        self.setGeometry(self._target.rect())
        self._place_card()
        self.show()
        self.raise_()

    def _flush(self) -> None:
        """Pinta el overlay ahora (sin entrada del usuario: no hay reentradas por
        clics o teclas)."""
        app = QApplication.instance()
        if app is not None:
            app.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def _place_card(self) -> None:
        width = min(360, max(220, self.width() - 40))
        self._card.setFixedWidth(width)
        self._card.adjustSize()
        self._card.move((self.width() - self._card.width()) // 2,
                        (self.height() - self._card.height()) // 2)

    def _set_filtering(self, on: bool) -> None:
        app = QApplication.instance()
        if app is None or on == self._filtering:
            return
        if on:
            app.installEventFilter(self)
        else:
            app.removeEventFilter(self)
        self._filtering = on

    def _covers(self, obj: QObject) -> bool:
        """``obj`` (o, para atajos, el widget dueño) está bajo el widget cubierto.
        Otras ventanas (diálogos) no cuentan: ``isAncestorOf`` exige la misma."""
        widget = obj if isinstance(obj, QWidget) else obj.parent()
        if not isinstance(widget, QWidget):
            return False
        return widget is self._target or self._target.isAncestorOf(widget)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (API de Qt)
        try:
            if obj is self._target and event.type() == QEvent.Type.Resize and self.isVisible():
                self.setGeometry(self._target.rect())
                self._place_card()
                return False
            if self._count and event.type() in _BLOCKED_EVENTS and self._covers(obj):
                return True
        except RuntimeError:  # objeto C++ ya destruido
            return False
        return False

    def resizeEvent(self, event) -> None:  # noqa: N802 (API de Qt)
        super().resizeEvent(event)
        self._place_card()

    def paintEvent(self, _event) -> None:  # noqa: N802 (API de Qt)
        veil = QColor(theme.current.get("bg", "#F4F4F5"))
        veil.setAlpha(VEIL_ALPHA)
        painter = QPainter(self)
        painter.fillRect(self.rect(), veil)
        painter.end()
