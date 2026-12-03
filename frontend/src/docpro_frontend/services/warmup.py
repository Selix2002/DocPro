"""Precarga en segundo plano de módulos lentos de importar.

WeasyPrint (Pango, fuentes) tarda en importarse; sin precarga la primera vista
previa o el primer PDF esperan ese tiempo extra. Se importa en un ``Worker``
justo después de mostrar la ventana. Si falla, solo se registra: el import real
se reintenta (y muestra su error) cuando se genere un PDF.
"""
from __future__ import annotations

import importlib
import logging

from PySide6.QtCore import QThreadPool

from docpro_frontend.services.worker import Worker

log = logging.getLogger(__name__)

PDF_ENGINE_MODULE = "docpro_backend.services.pdf_service"


def _import_pdf_engine() -> str:
    importlib.import_module(PDF_ENGINE_MODULE)
    return PDF_ENGINE_MODULE


def warm_up_pdf_engine() -> Worker:
    worker = Worker(_import_pdf_engine)
    worker.signals.result.connect(lambda name: log.debug("Precargado: %s", name))
    worker.signals.error.connect(lambda msg: log.warning("No se pudo precargar el motor PDF: %s", msg))
    QThreadPool.globalInstance().start(worker)
    return worker
