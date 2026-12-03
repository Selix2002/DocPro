"""Punto de entrada de DocPro.

Solo importa lo mínimo (Qt y el splash) para mostrar la pantalla de carga cuanto
antes; perfiles, migraciones y la ventana principal se cargan con el splash
visible (``launch``)."""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QApplication, QMessageBox

from docpro_frontend.widgets.startup_splash import StartupSplash

if TYPE_CHECKING:
    from docpro_frontend.app_window import AppWindow

_GLOBAL_STYLE = """
* {
    font-family: 'Segoe UI', 'SF Pro Display', 'Helvetica Neue', Arial, sans-serif;
    font-size: 20px;
    color: #111827;
}
QMainWindow {
    background: #FAFAFA;
}
QScrollArea {
    background: transparent;
    border: none;
}
QScrollBar:vertical {
    background: #F3F4F6;
    width: 9px;
    border-radius: 5px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #D1D5DB;
    border-radius: 5px;
    min-height: 30px;
}
QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical { height: 0; border: none; }
QScrollBar::add-page:vertical,
QScrollBar::sub-page:vertical { background: none; }
"""


def _is_debug_mode() -> bool:
    if "--debug" in sys.argv:
        return True
    if getattr(sys, "frozen", False):
        return Path(sys.executable).stem.lower().endswith("-debug")
    return False


def _setup_logging() -> None:
    log_dir = Path(os.environ.get("APPDATA", Path.home())) / "DocPro"
    log_dir.mkdir(parents=True, exist_ok=True)

    debug = _is_debug_mode()
    level = logging.DEBUG if debug else logging.WARNING
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"

    handlers: list[logging.Handler] = [
        logging.FileHandler(log_dir / "docpro.log", encoding="utf-8"),
    ]
    if debug:
        handlers.append(logging.StreamHandler(sys.stdout))

    logging.basicConfig(level=level, format=fmt, handlers=handlers)
    if debug:
        logging.getLogger(__name__).info("Debug mode activo — logs visibles en consola")


def _bootstrap_profiles() -> None:
    from docpro_frontend.services.profile_bootstrap import bootstrap_profiles

    bootstrap_profiles()


def _run_migrations() -> None:
    """Apply pending Alembic migrations at startup — safe to call on every launch."""
    from docpro_frontend.services.profile_bootstrap import run_migrations

    try:
        run_migrations()
    except Exception:
        logging.getLogger(__name__).exception("Alembic migration failed")
        raise


def _build_window() -> AppWindow:
    from docpro_frontend.app_window import build_window

    return build_window()


def _start(splash: StartupSplash) -> AppWindow:
    """Perfiles y migraciones en otro hilo (el splash sigue animado); la ventana
    se arma en el hilo de la interfaz, como exige Qt."""
    from docpro_frontend.services.busy import wait

    splash.set_message("Cargando perfil…")
    wait(_bootstrap_profiles)
    splash.set_message("Actualizando la base de datos…")
    wait(_run_migrations)
    splash.set_message("Preparando la ventana…")
    return _build_window()


def launch(app: QApplication) -> AppWindow | None:
    """Muestra el splash, carga la app y muestra la ventana principal.
    Si el arranque falla, avisa y devuelve ``None``."""
    splash = StartupSplash()
    splash.show_centered()
    try:
        ui = _start(splash)
    except Exception as exc:
        logging.getLogger(__name__).exception("DocPro no pudo iniciar")
        splash.finish()
        QMessageBox.critical(
            None,
            "DocPro",
            f"No se pudo iniciar DocPro.\n{str(exc)[:300]}\n\nRevisa docpro.log para más detalles.",
        )
        return None
    ui.window.show()
    splash.finish(ui.window)

    from docpro_frontend.services.warmup import warm_up_pdf_engine

    warm_up_pdf_engine()
    return ui


def main() -> None:
    _setup_logging()

    if not getattr(sys, "frozen", False):
        import hupper
        hupper.start_reloader("docpro_frontend.main.main")
        # parent process blocks here monitoring for file changes;
        # worker process returns immediately and falls through below

    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyleSheet(_GLOBAL_STYLE)

    ui = launch(app)
    if ui is None:
        sys.exit(1)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
