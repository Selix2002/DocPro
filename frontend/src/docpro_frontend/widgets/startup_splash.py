"""Pantalla de carga al iniciar DocPro.

Ventana sin bordes, centrada, con el nombre de la app, un spinner y el paso en
curso ("Cargando perfil…", "Actualizando la base de datos…"). ``main.py`` la
muestra antes de los imports pesados y la cierra con ``finish(window)`` cuando
la ventana principal ya está visible.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QVBoxLayout, QWidget

from docpro_frontend.widgets.spinner import Spinner

WIDTH, HEIGHT = 440, 270

_STYLE = """
QFrame#SplashCard {
    background: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 14px;
}
QLabel#SplashTitle    { color: #111827; font-size: 30px; font-weight: 700; background: transparent; }
QLabel#SplashSubtitle { color: #6B7280; font-size: 15px; background: transparent; }
QLabel#SplashMessage  { color: #374151; font-size: 15px; background: transparent; }
"""


class StartupSplash(QWidget):
    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("StartupSplash")
        self.setWindowTitle("DocPro")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(WIDTH, HEIGHT)
        self.setStyleSheet(_STYLE)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame(self)
        card.setObjectName("SplashCard")
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(32, 30, 32, 26)
        lay.setSpacing(8)
        title = QLabel("DocPro")
        title.setObjectName("SplashTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle = QLabel("Cotizaciones e informes técnicos")
        subtitle.setObjectName("SplashSubtitle")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spinner = Spinner(44, "amber")
        self._message = QLabel("Iniciando…")
        self._message.setObjectName("SplashMessage")
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)

        lay.addWidget(title)
        lay.addWidget(subtitle)
        lay.addStretch()
        lay.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(6)
        lay.addWidget(self._message)

    def message(self) -> str:
        return self._message.text()

    def set_message(self, text: str) -> None:
        """Cambia el paso mostrado y lo pinta ya (el paso siguiente puede ocupar
        el hilo de la interfaz unos instantes)."""
        self._message.setText(text)
        QApplication.processEvents()

    def show_centered(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.center().x() - WIDTH // 2, area.center().y() - HEIGHT // 2)
        self.show()
        self.raise_()
        QApplication.processEvents()

    def finish(self, window: QWidget | None = None) -> None:
        """Cierra el splash (después de mostrar ``window``) y lo libera."""
        if window is not None:
            window.raise_()
            window.activateWindow()
        self.close()
        self.deleteLater()
