"""Tareas en segundo plano con indicador de carga.

- ``run_busy(target, fn, on_result, on_error, message)``: corre ``fn`` en un
  ``Worker`` y muestra el overlay de carga sobre ``target`` hasta que termina
  (asíncrono: devuelve en el acto).
- ``wait(fn)``: corre ``fn`` en otro hilo y espera su resultado sin congelar la
  ventana (la UI se sigue pintando). Devuelve el resultado o relanza la excepción.
  Para código que debe seguir siendo secuencial (cambiar de perfil, restaurar
  un backup, validar la API key).
- ``busy_overlay(target, message)``: context manager que muestra el overlay
  sobre ``target`` mientras dura el bloque; se combina con ``wait``.

``fn`` no debe tocar widgets: corre fuera del hilo de la interfaz.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, Qt, QThread, QThreadPool, Signal
from PySide6.QtWidgets import QWidget

from docpro_frontend.services.worker import Worker
from docpro_frontend.widgets.loading_overlay import DEFAULT_MESSAGE, LoadingOverlay

log = logging.getLogger(__name__)


def _overlay(target: QWidget | None) -> LoadingOverlay | None:
    if target is None:
        return None
    try:
        return LoadingOverlay.for_widget(target)
    except RuntimeError:  # widget ya destruido
        return None


def _stop(overlay: LoadingOverlay | None) -> None:
    if overlay is None:
        return
    try:
        overlay.stop()
    except RuntimeError:  # la ventana se cerró antes de que terminara la tarea
        pass


def run_busy(
    target: QWidget | None,
    fn: Callable[[], Any],
    on_result: Callable[[Any], None] | None = None,
    on_error: Callable[[str], None] | None = None,
    message: str = DEFAULT_MESSAGE,
) -> Worker:
    """Corre ``fn`` en el pool con el overlay de ``target`` visible. El overlay se
    cierra antes de llamar a ``on_result``/``on_error`` (que pueden abrir diálogos)."""
    overlay = _overlay(target)
    if overlay is not None:
        overlay.start(message)

    def _done(value) -> None:
        _stop(overlay)
        if on_result is not None:
            on_result(value)

    def _failed(msg: str) -> None:
        _stop(overlay)
        if on_error is not None:
            on_error(msg)
        else:
            log.warning("Tarea en segundo plano falló: %s", msg)

    worker = Worker(fn)
    worker.signals.result.connect(_done)
    worker.signals.error.connect(_failed)
    QThreadPool.globalInstance().start(worker)
    return worker


class _Relay(QObject):
    done = Signal()


def wait(fn: Callable[[], Any]) -> Any:
    """Corre ``fn`` en un hilo aparte con un event loop local en el hilo de la UI
    (se siguen procesando pintado y timers). Sin ``QApplication``, o llamado fuera
    del hilo de la UI, corre ``fn`` directamente."""
    app = QCoreApplication.instance()
    if app is None or QThread.currentThread() is not app.thread():
        return fn()

    box: dict[str, Any] = {}
    relay = _Relay()
    loop = QEventLoop()
    relay.done.connect(loop.quit, Qt.ConnectionType.QueuedConnection)

    def _target() -> None:
        try:
            box["result"] = fn()
        except BaseException as exc:  # se relanza en el hilo de la UI
            box["error"] = exc
        finally:
            relay.done.emit()

    thread = threading.Thread(target=_target, name="docpro-wait", daemon=True)
    thread.start()
    if thread.is_alive():
        loop.exec()
    thread.join()
    if "error" in box:
        raise box["error"]
    return box.get("result")


@contextmanager
def busy_overlay(
    target: QWidget | None, message: str = DEFAULT_MESSAGE, immediate: bool = False,
) -> Iterator[LoadingOverlay | None]:
    """Overlay de carga sobre ``target`` durante el bloque (``None`` → sin overlay).
    ``immediate`` lo muestra y pinta ya: para bloques que ocupan el hilo de la
    interfaz (ver ``LoadingOverlay.start``)."""
    overlay = _overlay(target)
    if overlay is not None:
        overlay.start(message, immediate=immediate)
    try:
        yield overlay
    finally:
        _stop(overlay)
