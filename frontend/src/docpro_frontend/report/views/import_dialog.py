"""Diálogo «Importar desde texto» del editor de informes (diseño en
``docpro-diseno-importar-informe.md``).

Paso 1: pegar el texto libre → Groq lo estructura en un worker.
Paso 2: revisar datos (Campo | Actual | Propuesto, editable), secciones y
advertencias → ``Aplicar``.

El diálogo no escribe nada: tras ``exec()`` aceptado, ``payload()`` entrega los
datos para ``ReportForm.apply_import``. En ``client``/``trabajo``/``issue_date``,
``None`` = no cambiar; ``sections`` ``None`` = no hay secciones nuevas (las
actuales se mantienen).
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit,
    QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

import docpro_frontend.theme as _th
from docpro_backend.services import report_import as ri
from docpro_frontend.quote.styles import quote_styles as QS
from docpro_frontend.report.styles import report_styles as RS
from docpro_frontend.services.worker import Worker

_COL_FIELD, _COL_CURRENT, _COL_PROPOSED = range(3)


@dataclass
class _Outcome:
    result: object = None          # StructureResult
    existing_client: dict | None = None
    error: object = None           # StructureError


def _interpret(text: str, retry: bool = False) -> _Outcome:
    """Worker: key y modelo del perfil → Groq → búsqueda del RUT propuesto. Si
    respondió un modelo de respaldo, queda como elegido (sin avisar). ``retry``
    («Reintentar») usa más temperatura para obtener otra lectura."""
    from docpro_frontend.services.encryption_service import EncryptionService
    from docpro_frontend.services.groq_service import (
        STRUCTURE_RETRY_TEMPERATURE, STRUCTURE_TEMPERATURE, StructureError, structure_report,
    )
    from docpro_frontend.services.groq_settings import load_model, remember_model_quietly

    api_key = EncryptionService().load_groq_key() or ""
    temperature = STRUCTURE_RETRY_TEMPERATURE if retry else STRUCTURE_TEMPERATURE
    try:
        result = structure_report(text, api_key, load_model(), temperature)
    except StructureError as exc:
        return _Outcome(error=exc)
    remember_model_quietly(result.model)
    rut = result.report.client.get("rut")
    return _Outcome(result=result, existing_client=_find_client(rut) if rut else None)


def _find_client(rut: str) -> dict | None:
    from sqlalchemy.exc import NoResultFound

    from docpro_backend.db.session import SessionLocal
    from docpro_backend.repositories.config.clients import ClientRepository

    session = SessionLocal()
    try:
        client = ClientRepository(session).get_by_rut(rut)
    except NoResultFound:
        return None
    finally:
        session.close()
    return {"rut": client.rut, "name": client.name, "address": client.address,
            "email": client.email, "phone": client.phone}


def _show_date(value: str | None) -> str:
    """ISO → dd/mm/aaaa para mostrar; otro texto, tal cual."""
    iso = ri.parse_date(value) if value else None
    if not iso:
        return value or ""
    y, m, d = iso.split("-")
    return f"{d}/{m}/{y}"


def _display(key: str, value: str | None) -> str:
    return _show_date(value) if key in ri.DATE_FIELDS else (value or "")


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


class ImportReportDialog(QDialog):
    """``current``: valores actuales (``report_import.current_fields``);
    ``section_count``: secciones que tiene hoy el informe."""

    def __init__(self, current: dict[str, str], section_count: int, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Importar informe desde texto")
        self.setModal(True)
        self.setMinimumSize(820, 680)
        self.resize(920, 840)
        self.setStyleSheet(QS.dialog_bg())

        self._current = current
        self._section_count = section_count
        self._busy = False
        self._closed = False
        self._payload: dict | None = None      # propuesta de la IA (normalizada)
        self._final: dict | None = None        # tras «Aplicar», con las ediciones

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        self._pages = QStackedWidget()
        self._pages.addWidget(self._build_paste_page())
        self._pages.addWidget(self._build_review_page())
        root.addWidget(self._pages)
        self._update_busy_state()

    # ── Public ────────────────────────────────────────────────────────────────

    def payload(self) -> dict | None:
        """Datos a aplicar (después de ``Aplicar``); ``None`` si se canceló."""
        return self._final

    def done(self, result: int) -> None:  # noqa: D401 (API de Qt)
        self._closed = True
        super().done(result)

    def set_text(self, text: str) -> None:
        self._text.setPlainText(text)

    def interpret(self) -> None:
        """Lanza la interpretación del texto pegado (botón «Interpretar»)."""
        self._start(retry=False)

    def retry(self) -> None:
        """«Reintentar» en la revisión: vuelve a interpretar el mismo texto. Si
        falla, se conserva la interpretación que se estaba revisando."""
        self._start(retry=True)

    def _start(self, retry: bool) -> None:
        text = self._text.toPlainText()
        if self._busy or not text.strip() or len(text.strip()) > ri.MAX_INPUT_CHARS:
            return
        self._busy = True
        self._error.hide()
        self._review_error.hide()
        self._update_busy_state()
        worker = Worker(lambda: _interpret(text, retry))
        worker.signals.result.connect(self._on_outcome)
        worker.signals.error.connect(self._on_crash)
        QThreadPool.globalInstance().start(worker)

    # ── Paso 1: pegar ─────────────────────────────────────────────────────────

    def _build_paste_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        title = QLabel("Importar informe desde texto")
        title.setStyleSheet(QS.dialog_title())
        hint = QLabel(
            "Pega el texto del informe, por ejemplo el que redactaste con una IA. "
            "DocPro lo ordena en secciones y te muestra el resultado antes de aplicarlo."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(QS.dialog_subtitle())

        self._text = QPlainTextEdit()
        self._text.setPlaceholderText("Pega aquí el texto del informe…")
        self._text.setStyleSheet(_text_qss())
        self._text.textChanged.connect(self._update_busy_state)

        self._counter = QLabel()
        self._error = QLabel()
        self._error.setWordWrap(True)
        self._error.setStyleSheet(_error_qss())
        self._error.hide()

        btns = QHBoxLayout()
        btns.addWidget(self._counter)
        btns.addStretch()
        cancel = QPushButton("Cancelar")
        cancel.setStyleSheet(QS.btn_ghost())
        cancel.clicked.connect(self.reject)
        self._interpret_btn = QPushButton("✦  Interpretar")
        self._interpret_btn.setStyleSheet(RS.btn_header_primary())
        self._interpret_btn.clicked.connect(self.interpret)
        btns.addWidget(cancel)
        btns.addWidget(self._interpret_btn)

        lay.addWidget(title)
        lay.addWidget(hint)
        lay.addWidget(self._text, 1)
        lay.addWidget(self._error)
        lay.addLayout(btns)
        return page

    def _update_busy_state(self) -> None:
        """Botones de ambos pasos según el texto y si hay una interpretación en curso."""
        n = len(self._text.toPlainText().strip())
        over = n > ri.MAX_INPUT_CHARS
        t = _th.current
        self._counter.setText(f"{n:,} / {ri.MAX_INPUT_CHARS:,} caracteres".replace(",", "."))
        self._counter.setStyleSheet(
            f"font-size: 12px; background: transparent; "
            f"color: {t['red'] if over else t['muted']};")
        self._interpret_btn.setEnabled(not self._busy and n > 0 and not over)
        self._interpret_btn.setText("Interpretando…" if self._busy else "✦  Interpretar")
        self._text.setReadOnly(self._busy)
        self._retry_btn.setEnabled(not self._busy)
        self._retry_btn.setText("Reintentando…" if self._busy else "↻  Reintentar")
        self._back_btn.setEnabled(not self._busy)
        self._apply_btn.setEnabled(not self._busy)
        self._table.setEnabled(not self._busy)

    def _on_outcome(self, outcome: _Outcome) -> None:
        self._busy = False
        self._update_busy_state()
        if self._closed:
            return  # se cerró mientras esperaba
        if outcome.error is not None:
            self._show_error(outcome.error.message)
            return
        self._show_review(outcome)

    def _on_crash(self, msg: str) -> None:
        if self._closed:
            return
        self._busy = False
        self._update_busy_state()
        self._show_error(f"Error inesperado: {msg}")

    def _show_error(self, message: str) -> None:
        """En el paso 1 bajo el texto; en la revisión (falló «Reintentar»), ahí
        mismo y sin perder lo que se estaba revisando."""
        label = self._review_error if self._pages.currentIndex() == 1 else self._error
        label.setText(message)
        label.show()

    # ── Paso 2: revisar ───────────────────────────────────────────────────────

    def _build_review_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        title = QLabel("Revisar importación")
        title.setStyleSheet(QS.dialog_title())

        self._warnings = QLabel()
        self._warnings.setWordWrap(True)
        self._warnings.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._warnings.setStyleSheet(_warnings_qss())

        data_label = QLabel("DATOS  ·  edita la columna Propuesto si hace falta; "
                            "un campo vacío mantiene el valor actual")
        data_label.setStyleSheet(RS.field_label())
        self._table = QTableWidget(len(ri.REVIEW_FIELDS), 3)
        self._table.setHorizontalHeaderLabels(["Campo", "Actual", "Propuesto"])
        self._table.verticalHeader().hide()
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(_COL_FIELD, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(_COL_CURRENT, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(_COL_PROPOSED, QHeaderView.ResizeMode.Stretch)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._table.setStyleSheet(_table_qss())
        self._table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for row in range(len(ri.REVIEW_FIELDS)):
            self._table.setRowHeight(row, 28)
        self._table.setFixedHeight(
            header.sizeHint().height() + 28 * len(ri.REVIEW_FIELDS) + 2 * self._table.frameWidth() + 2)

        sections_label = QLabel("SECCIONES  ·  haz clic en una sección para ver su texto; "
                                "las correcciones se hacen después en el editor")
        sections_label.setStyleSheet(RS.field_label())
        self._tree = QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.setWordWrap(True)
        self._tree.setUniformRowHeights(False)
        self._tree.setTextElideMode(Qt.TextElideMode.ElideNone)
        self._tree.setStyleSheet(_tree_qss())
        self._tree.itemClicked.connect(lambda item, _col: item.setExpanded(not item.isExpanded()))

        self._replace_note = QLabel()
        self._replace_note.setWordWrap(True)
        self._replace_note.setStyleSheet(QS.dialog_subtitle())
        self._review_error = QLabel()
        self._review_error.setWordWrap(True)
        self._review_error.setStyleSheet(_error_qss())
        self._review_error.hide()

        btns = QHBoxLayout()
        self._back_btn = back = QPushButton("← Editar texto")
        back.setStyleSheet(QS.btn_ghost())
        back.clicked.connect(lambda: self._pages.setCurrentIndex(0))
        self._retry_btn = QPushButton("↻  Reintentar")
        self._retry_btn.setStyleSheet(QS.btn_ghost())
        self._retry_btn.setToolTip("Vuelve a interpretar el mismo texto. "
                                   "Se descartan los cambios hechos en esta revisión.")
        self._retry_btn.clicked.connect(self.retry)
        cancel = QPushButton("Cancelar")
        cancel.setStyleSheet(QS.btn_ghost())
        cancel.clicked.connect(self.reject)
        self._apply_btn = QPushButton("Aplicar")
        self._apply_btn.setStyleSheet(RS.btn_header_primary())
        self._apply_btn.clicked.connect(self._on_apply)
        btns.addWidget(back)
        btns.addWidget(self._retry_btn)
        btns.addStretch()
        btns.addWidget(cancel)
        btns.addWidget(self._apply_btn)

        lay.addWidget(title)
        lay.addWidget(self._warnings)
        lay.addWidget(data_label)
        lay.addWidget(self._table)
        lay.addWidget(sections_label)
        lay.addWidget(self._tree, 1)
        lay.addWidget(self._replace_note)
        lay.addWidget(self._review_error)
        lay.addLayout(btns)
        return page

    def _show_review(self, outcome: _Outcome) -> None:
        result = outcome.result
        report = result.report
        payload = ri.to_form_payload(report)
        warnings = ri.review_warnings(report, self._current.get("client.rut"))
        if outcome.existing_client:
            warnings.insert(0, ri.existing_client_note(payload["client"], outcome.existing_client))
            payload = ri.use_existing_client(payload, outcome.existing_client)
        if not payload["sections"]:
            payload["sections"] = None
        self._payload = payload

        self._warnings.setText("\n".join(f"⚠  {w}" for w in warnings))
        self._warnings.setVisible(bool(warnings))
        self._fill_table(ri.flatten_payload(payload))
        self._fill_tree(payload)
        self._replace_note.setText(self._replace_text(payload))
        self._review_error.hide()
        self._pages.setCurrentIndex(1)

    def _fill_table(self, proposed: dict[str, str | None]) -> None:
        t = _th.current
        for row, (key, label) in enumerate(ri.REVIEW_FIELDS):
            current = _display(key, self._current.get(key, ""))
            value = proposed.get(key)
            shown_value = _display(key, value)

            field = QTableWidgetItem(label)
            field.setFlags(Qt.ItemFlag.ItemIsEnabled)
            cur = QTableWidgetItem(current)
            cur.setFlags(Qt.ItemFlag.ItemIsEnabled)
            cur.setForeground(QColor(t["muted"]))
            prop = QTableWidgetItem(shown_value)
            prop.setData(Qt.ItemDataRole.UserRole, key)
            if value is None:
                prop.setToolTip("Sin propuesta: se mantiene el valor actual")
            else:
                prop.setToolTip(shown_value)
                if shown_value != current:
                    font = QFont(prop.font())
                    font.setBold(True)
                    prop.setFont(font)
            self._table.setItem(row, _COL_FIELD, field)
            self._table.setItem(row, _COL_CURRENT, cur)
            self._table.setItem(row, _COL_PROPOSED, prop)
        self._table.setCurrentCell(-1, -1)

    def _fill_tree(self, payload: dict) -> None:
        self._tree.clear()
        bold = QFont(self._tree.font())
        bold.setBold(True)

        def add_items(parent: QTreeWidgetItem, content: str) -> None:
            for n, line in enumerate((l for l in content.split("\n") if l.strip()), 1):
                child = QTreeWidgetItem(parent, [f"{n}.  {line}"])
                child.setToolTip(0, line)

        for i, sec in enumerate(payload["sections"] or [], 1):
            subs = sec["subsections"]
            node = QTreeWidgetItem(self._tree, [f"{i}.  {sec['title'] or '(sin título)'}"])
            node.setFont(0, bold)
            add_items(node, sec["content"])
            for j, sub in enumerate(subs, 1):
                lines = len([l for l in sub["content"].split("\n") if l.strip()])
                sub_node = QTreeWidgetItem(
                    node, [f"{i}.{j}.  {sub['title'] or '(sin título)'}   ({lines})"])
                add_items(sub_node, sub["content"])
            node.setExpanded(True)
        if payload["observations"]:
            obs = QTreeWidgetItem(self._tree, ["Observaciones"])
            obs.setFont(0, bold)
            add_items(obs, payload["observations"])

    def _replace_text(self, payload: dict) -> str:
        new = len(payload["sections"] or [])
        if not new:
            return "No se encontraron secciones en el texto: las actuales se mantienen."
        if not self._section_count:
            return f"Se agregarán {_plural(new, 'sección', 'secciones')}."
        return (f"Se reemplazarán {_plural(self._section_count, 'sección actual', 'secciones actuales')} "
                f"por {_plural(new, 'sección', 'secciones')}. Antes se guarda una versión del informe.")

    def _on_apply(self) -> None:
        values: dict[str, str | None] = {}
        for row in range(self._table.rowCount()):
            item = self._table.item(row, _COL_PROPOSED)
            key = item.data(Qt.ItemDataRole.UserRole)
            text = item.text().strip()
            if key in ri.DATE_FIELDS and text:
                iso = ri.parse_date(text)
                if iso is None:
                    label = dict(ri.REVIEW_FIELDS)[key]
                    self._review_error.setText(
                        f"«{text}» no es una fecha válida en {label} (usa dd/mm/aaaa).")
                    self._review_error.show()
                    return
                text = iso
            values[key] = text
        self._final = ri.with_fields(self._payload, values)
        self.accept()

    # ── Accesos para tests ────────────────────────────────────────────────────

    def current_page(self) -> int:
        return self._pages.currentIndex()

    def proposed_cell(self, key: str) -> QTableWidgetItem:
        row = [k for k, _ in ri.REVIEW_FIELDS].index(key)
        return self._table.item(row, _COL_PROPOSED)


# ── Estilos ──────────────────────────────────────────────────────────────────

def _text_qss() -> str:
    t = _th.current
    return f"""
QPlainTextEdit {{
    border: 1px solid {t['border']}; border-radius: 9px; padding: 10px 12px;
    font-size: 13px; color: {t['text']}; background: {t['surface']};
}}
QPlainTextEdit:focus {{ border-color: {t['blue']}; }}
"""


def _error_qss() -> str:
    t = _th.current
    return (f"font-size: 13px; color: {t['red_text']}; background: {t['red_light']}; "
            f"border-radius: 7px; padding: 8px 10px;")


def _warnings_qss() -> str:
    t = _th.current
    return (f"font-size: 13px; color: {t['text']}; background: {t['amber_light']}; "
            f"border: 1px solid {t['amber_ring']}; border-radius: 7px; padding: 8px 10px;")


def _table_qss() -> str:
    t = _th.current
    return f"""
QTableWidget {{
    border: 1px solid {t['border']}; border-radius: 9px; font-size: 13px;
    color: {t['text']}; background: {t['surface']}; gridline-color: {t['border_soft']};
}}
QHeaderView::section {{
    background: {t['surface_alt']}; color: {t['muted']}; border: none;
    border-bottom: 1px solid {t['border']}; padding: 5px 8px; font-size: 12px; font-weight: 600;
}}
QTableWidget::item {{ padding: 0 8px; }}
"""


def _tree_qss() -> str:
    t = _th.current
    return f"""
QTreeWidget {{
    border: 1px solid {t['border']}; border-radius: 9px; font-size: 13px;
    color: {t['text']}; background: {t['surface']}; padding: 4px;
}}
QTreeWidget::item {{ padding: 3px 2px; }}
"""
