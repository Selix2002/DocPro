"""Panel 🕓: lista las versiones guardadas del documento y permite restaurar
una (solo en Borrador)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout,
)

from docpro_frontend.quote.styles import quote_styles as S

_ROLE_VERSION = Qt.ItemDataRole.UserRole


class VersionsPanel(QDialog):
    """Diálogo no modal. Emite ``restore_requested(version_num)``."""

    restore_requested = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Historial de versiones")
        self.setModal(False)
        self.setMinimumSize(420, 380)
        self.setStyleSheet(S.dialog_bg())
        self._can_restore = False

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(10)

        self._title = QLabel("Historial de versiones")
        self._title.setStyleSheet(S.dialog_title())
        root.addWidget(self._title)

        self._hint = QLabel()
        self._hint.setWordWrap(True)
        self._hint.setStyleSheet(S.dialog_subtitle())
        root.addWidget(self._hint)

        self._list = QListWidget()
        self._list.currentItemChanged.connect(lambda *_: self._update_buttons())
        self._list.itemDoubleClicked.connect(lambda _: self._on_restore())
        root.addWidget(self._list, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        close_btn = QPushButton("Cerrar")
        close_btn.setStyleSheet(S.btn_ghost())
        close_btn.clicked.connect(self.close)
        self._restore_btn = QPushButton("Restaurar versión")
        self._restore_btn.setStyleSheet(S.btn_primary())
        self._restore_btn.clicked.connect(self._on_restore)
        btns.addWidget(close_btn)
        btns.addWidget(self._restore_btn)
        root.addLayout(btns)

    # ── Public ────────────────────────────────────────────────────────────────

    def set_data(self, number: str, status: str, versions) -> None:
        """``versions``: filas con ``version_num``, ``created_at`` y ``status``,
        la más reciente primero."""
        self._can_restore = status == "Borrador"
        self._title.setText(f"Historial de versiones — {number}" if number else "Historial de versiones")
        if not versions:
            self._hint.setText("Este documento aún no tiene versiones guardadas.")
        elif self._can_restore:
            self._hint.setText("Al restaurar, el contenido actual se reemplaza por el de la versión elegida.")
        else:
            self._hint.setText(f"Solo se puede restaurar una versión en Borrador (estado actual: {status}).")
        self._list.clear()
        for v in versions:
            text = f"v{v.version_num}  ·  {v.created_at}"
            if v.status:
                text += f"  ·  {v.status}"
            item = QListWidgetItem(text)
            item.setData(_ROLE_VERSION, v.version_num)
            self._list.addItem(item)
        if self._list.count():
            self._list.setCurrentRow(0)
        self._update_buttons()

    def version_count(self) -> int:
        return self._list.count()

    def restore_enabled(self) -> bool:
        return self._restore_btn.isEnabled()

    # ── Internal ──────────────────────────────────────────────────────────────

    def _update_buttons(self) -> None:
        self._restore_btn.setEnabled(self._can_restore and self._list.currentItem() is not None)

    def _on_restore(self) -> None:
        item = self._list.currentItem()
        if item is None or not self._can_restore:
            return
        self.restore_requested.emit(int(item.data(_ROLE_VERSION)))
