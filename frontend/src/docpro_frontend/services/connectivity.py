"""Estado de conexión a internet compartido por la interfaz.

``network.is_online()`` bloquea hasta 2 s, así que la comprobación corre en un
worker y el resultado se publica con ``changed``. Los botones de IA lo usan para
deshabilitarse sin conexión antes de que el usuario haga clic.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, QThreadPool, QTimer, Signal

from docpro_frontend.services import network
from docpro_frontend.services.worker import Worker

GROQ_HOST = "api.groq.com"
INTERVAL_MS = 30_000


def checks_enabled() -> bool:
    """Los tests apagan las comprobaciones reales (``DOCPRO_CONNECTIVITY_CHECKS=0``)
    salvo cuando simulan la red con las fixtures ``online``/``offline``."""
    return os.environ.get("DOCPRO_CONNECTIVITY_CHECKS", "1") != "0"


class ConnectivityMonitor(QObject):
    changed = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self._online = True  # desconocido = se asume conectado
        self._checking = False
        self._timer = QTimer(self)
        self._timer.setInterval(INTERVAL_MS)
        self._timer.timeout.connect(self.refresh)

    def is_online(self) -> bool:
        return self._online

    def refresh(self) -> None:
        """Comprueba la conexión en segundo plano (una a la vez) y mantiene una
        comprobación periódica mientras la app esté abierta."""
        if not checks_enabled() or self._checking:
            return
        if not self._timer.isActive():
            self._timer.start()
        self._checking = True
        worker = Worker(lambda: network.is_online(GROQ_HOST))
        worker.signals.result.connect(self._on_result)
        worker.signals.error.connect(lambda _msg: self._on_result(False))
        QThreadPool.globalInstance().start(worker)

    def _on_result(self, online: bool) -> None:
        self._checking = False
        online = bool(online)
        if online != self._online:
            self._online = online
            self.changed.emit(online)


_monitor: ConnectivityMonitor | None = None


def monitor() -> ConnectivityMonitor:
    global _monitor
    if _monitor is None:
        _monitor = ConnectivityMonitor()
    return _monitor
