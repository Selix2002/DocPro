from PySide6.QtWidgets import QPushButton, QTextEdit, QMessageBox
from PySide6.QtCore import QThreadPool

import docpro_frontend.theme as _th
from docpro_frontend.services import connectivity
from docpro_frontend.services.worker import Worker

_OFFLINE_TIP = "Sin conexión a internet"


class AiImproveButton(QPushButton):
    """'✦ Mejorar redacción' button wired to a QTextEdit.

    Reads the Groq API key (EncryptionService) and selected model (settings DB)
    inside a background worker and calls GroqService.improve_text(). If the
    selected model fails, another one answers silently and becomes the selected
    model (``groq_settings.remember_model``).
    """

    def __init__(self, text_field: QTextEdit, parent=None):
        super().__init__("✦  Mejorar redacción", parent)
        self._field = text_field
        # Habilitado = lo permite el formulario (no solo lectura), no está
        # trabajando y hay conexión.
        self._allowed = True
        self._busy = False
        mon = connectivity.monitor()
        self._offline = not mon.is_online()
        mon.changed.connect(self._on_connectivity)
        self.setStyleSheet(self._qss())
        self.clicked.connect(self._on_click)
        self._apply_enabled()

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802 (API de Qt)
        self._allowed = bool(enabled)
        self._apply_enabled()

    def showEvent(self, event) -> None:  # noqa: N802 (API de Qt)
        super().showEvent(event)
        connectivity.monitor().refresh()

    def _on_connectivity(self, online: bool) -> None:
        self._offline = not online
        self._apply_enabled()

    def _apply_enabled(self) -> None:
        super().setEnabled(self._allowed and not self._busy and not self._offline)
        self.setToolTip(_OFFLINE_TIP if self._offline else "")

    # ── Internal ──────────────────────────────────────────────────────

    def _qss(self) -> str:
        t = _th.current
        return f"""
QPushButton {{
    background: {t['purple_light']};
    border: 1px solid #E9D5FF;
    border-radius: 7px;
    padding: 5px 10px;
    font-size: 12px; font-weight: 500;
    color: {t['purple']};
}}
QPushButton:hover {{ background: #EDE9FE; }}
QPushButton:disabled {{
    color: {t['placeholder']};
    border-color: {t['border_soft']};
    background: {t['border_soft']};
}}
"""

    def _on_click(self) -> None:
        text = self._field.toPlainText().strip()
        if not text:
            return
        self._busy = True
        self._apply_enabled()
        self.setText("Mejorando…")

        def run():
            from docpro_frontend.services.encryption_service import EncryptionService
            from docpro_frontend.services.groq_service import GroqService
            from docpro_frontend.services.groq_settings import load_model, remember_model_quietly

            api_key = EncryptionService().load_groq_key()
            if not api_key:
                return None, "no_key"

            improved, actual = GroqService().improve_text(text, api_key, load_model())
            if improved is not None:
                remember_model_quietly(actual)
            return improved, None

        worker = Worker(run)
        worker.signals.result.connect(self._on_result)
        worker.signals.error.connect(self._on_error)
        QThreadPool.globalInstance().start(worker)

    def _on_result(self, result: tuple) -> None:
        improved, reason = result
        self._reset()
        if improved is None:
            if reason == "no_key":
                QMessageBox.warning(
                    self,
                    "API key no configurada",
                    "No hay una API key de Groq guardada.\n\n"
                    "Ve a Configuración → IA · Groq para añadirla.",
                )
            else:
                QMessageBox.warning(
                    self,
                    "No se pudo mejorar el texto",
                    "Verifica tu API key de Groq y tu conexión a internet.",
                )
            return
        self._show_suggestion_bubble(improved)

    def _on_error(self, msg: str) -> None:
        self._reset()
        QMessageBox.critical(self, "Error inesperado", msg)

    def _reset(self) -> None:
        self._busy = False
        self._apply_enabled()
        self.setText("✦  Mejorar redacción")

    def _show_suggestion_bubble(self, suggestion: str) -> None:
        from docpro_frontend.widgets.suggestion_bubble import SuggestionBubble

        win = self.window()
        if not hasattr(win, "_groq_suggestion_bubble"):
            win._groq_suggestion_bubble = SuggestionBubble(win)
        win._groq_suggestion_bubble.show_suggestion(self._field, suggestion)
