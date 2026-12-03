"""Ventana principal: arma la ``QMainWindow`` con sus pantallas y conecta
servicios y navegación. Se importa después de mostrar el splash de inicio
(``main.py``), porque importa todas las pantallas."""
import logging
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QMainWindow, QStackedWidget

from docpro_backend.db.profile_context import ProfileContext
import docpro_frontend.theme as theme
from docpro_frontend.dashboard_widget import DashboardWidget
from docpro_frontend.header.dialogs.profile_dialogs import (
    prompt_new_profile,
    prompt_rename_profile,
    show_error as show_profile_error,
)
from docpro_frontend.services import profile_service
from docpro_frontend.services.busy import busy_overlay
from docpro_frontend.services.gmail_service import GmailService
from docpro_frontend.services.settings_service import SettingsService
from docpro_frontend.services.quote_service import QuoteService
from docpro_frontend.services.report_service import ReportService
from docpro_frontend.settings.views.settings_widget import SettingsWidget
from docpro_frontend.quote.views.quote_widget import QuoteWidget
from docpro_frontend.report.views.report_widget import ReportWidget
from docpro_frontend.zoom_view import ZoomableView


class _CloseWatcher(QObject):
    """Al cerrar la ventana termina las sesiones de edición abiertas (versiona)."""

    def __init__(self, window: QMainWindow, on_close: Callable[[], None]) -> None:
        super().__init__(window)
        self._on_close = on_close
        window.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (API de Qt)
        if event.type() == QEvent.Type.Close:
            self._on_close()
        return False


@dataclass
class AppWindow:
    """Ventana principal armada por ``build_window()`` (sin mostrarla)."""

    window: QMainWindow
    stack: QStackedWidget
    zoom: ZoomableView
    dashboard: DashboardWidget
    settings: SettingsWidget
    quote_wgt: QuoteWidget
    report_wgt: ReportWidget
    gmail_svc: GmailService
    settings_svc: SettingsService
    quote_svc: QuoteService
    report_svc: ReportService
    back_to_dashboard: Callable[[], None]


def build_window(gmail_svc: GmailService | None = None) -> AppWindow:
    """Arma la ventana principal y conecta servicios y navegación.

    Requiere una ``QApplication`` existente y un perfil activo
    (``bootstrap_profiles()``). No arranca hupper, no migra, no muestra la
    ventana ni entra al loop de eventos.
    """
    from docpro_frontend.zoom_view import install_dialog_hoist

    install_dialog_hoist()
    window = QMainWindow()
    ctx = ProfileContext.get()

    def _refresh_title() -> None:
        window.setWindowTitle(f"DocPro — {ctx.active_name()}")

    _refresh_title()
    ctx.add_listener(_refresh_title)
    window.resize(1280, 800)
    window.setMinimumSize(960, 600)

    stack = QStackedWidget()
    dashboard  = DashboardWidget()
    settings   = SettingsWidget()
    quote_wgt  = QuoteWidget()
    report_wgt = ReportWidget()

    stack.addWidget(dashboard)
    stack.addWidget(settings)
    stack.addWidget(quote_wgt)
    stack.addWidget(report_wgt)
    stack.setCurrentWidget(dashboard)
    zoom = ZoomableView(stack)
    window.setCentralWidget(zoom)

    gmail_svc    = gmail_svc or GmailService()
    settings_svc = SettingsService(settings)
    settings_svc.load_all()

    quote_svc  = QuoteService(quote_wgt, gmail_svc)
    report_svc = ReportService(report_wgt, gmail_svc)

    def _end_edit_sessions() -> None:
        quote_svc.end_session(sync=True)
        report_svc.end_session(sync=True)

    _CloseWatcher(window, _end_edit_sessions)

    def go_to_settings():
        settings_svc.load_all()
        stack.setCurrentWidget(settings)

    def go_to_dashboard():
        dashboard.refresh()
        stack.setCurrentWidget(dashboard)

    def open_new_quote():
        quote_svc.open_new()
        stack.setCurrentWidget(quote_wgt)

    def open_new_quote_for_client(client_id: int):
        quote_svc.open_new_for_client(client_id)
        stack.setCurrentWidget(quote_wgt)

    def open_existing_quote(doc_id: int):
        quote_svc.open_existing(doc_id)
        stack.setCurrentWidget(quote_wgt)

    def open_new_report():
        report_svc.open_new()
        stack.setCurrentWidget(report_wgt)

    def open_existing_report(doc_id: int):
        report_svc.open_existing(doc_id)
        stack.setCurrentWidget(report_wgt)

    def back_to_dashboard():
        if settings_svc.has_unsaved_changes():
            from PySide6.QtWidgets import QMessageBox
            dlg = QMessageBox(settings)
            dlg.setWindowTitle("Cambios sin guardar")
            dlg.setText("Hay cambios sin guardar.")
            dlg.setInformativeText("¿Quieres volver al inicio sin guardarlos?")
            dlg.setIcon(QMessageBox.Icon.Warning)
            dlg.setStyleSheet("""
                QMessageBox          { background: #FFFFFF; }
                QMessageBox QLabel   { color: #111827; background: transparent; }
                QPushButton {
                    background: #F3F4F6; color: #111827;
                    border: 1px solid #D1D5DB; border-radius: 6px;
                    padding: 6px 20px; font-size: 15px;
                }
                QPushButton:hover    { background: #E5E7EB; }
                QPushButton:default  { background: #EF4444; color: #FFFFFF; border-color: #EF4444; }
                QPushButton:default:hover { background: #DC2626; }
            """)
            discard = dlg.addButton("Volver sin guardar", QMessageBox.ButtonRole.DestructiveRole)
            dlg.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
            dlg.setDefaultButton(discard)
            dlg.exec()
            if dlg.clickedButton() is not discard:
                return
            settings_svc.discard_changes()  # p. ej. revierte el tema previsualizado
        go_to_dashboard()

    def open_existing_document(doc_id: int, doc_type: str):
        if doc_type == "inf":
            open_existing_report(doc_id)
        else:
            open_existing_quote(doc_id)

    dashboard.new_quote_requested.connect(open_new_quote)
    dashboard.create_quote_requested.connect(open_new_quote)
    dashboard.create_quote_for_client.connect(open_new_quote_for_client)
    dashboard.draft_opened.connect(open_existing_document)
    dashboard.document_opened.connect(open_existing_document)

    dashboard.settings_requested.connect(go_to_settings)
    settings.back_requested.connect(back_to_dashboard)
    def after_settings_save():
        # SettingsService.save_all corre antes (se conectó primero); si el usuario
        # canceló el renombrado, sigue habiendo cambios sin guardar: quedarse.
        if not settings_svc.has_unsaved_changes():
            go_to_dashboard()

    settings.save_requested.connect(after_settings_save)

    dashboard.new_report_requested.connect(open_new_report)
    dashboard.create_report_requested.connect(open_new_report)

    quote_svc.navigation_back.connect(go_to_dashboard)
    report_svc.navigation_back.connect(go_to_dashboard)

    # ── Profile management ────────────────────────────────────────────
    def _refresh_profile_chip() -> None:
        dashboard.profile_chip.set_profiles(
            profile_service.list_profiles(),
            profile_service.active_slug(),
        )

    def _reload_after_switch() -> None:
        settings_svc.load_all()
        dashboard.refresh()
        stack.setCurrentWidget(dashboard)

    def _on_switch_profile(slug: str) -> None:
        if slug == profile_service.active_slug():
            return
        # Las migraciones del perfil corren en otro hilo (profile_service usa
        # busy.wait); el overlay tapa la ventana y bloquea la entrada mientras.
        with busy_overlay(window, "Cambiando de perfil…", immediate=True):
            try:
                profile_service.switch_to(slug)
            except Exception as exc:
                failure = exc
            else:
                failure = None
                _reload_after_switch()
        if failure is not None:
            logging.getLogger(__name__).error("Switch profile failed", exc_info=failure)
            show_profile_error(window, f"No se pudo cambiar de perfil: {failure}")

    def _on_new_profile() -> None:
        name = prompt_new_profile(window)
        if not name:
            return
        with busy_overlay(window, "Creando el perfil…", immediate=True):
            try:
                profile_service.create_and_activate(name)
            except Exception as exc:
                failure = exc
            else:
                failure = None
                _reload_after_switch()
        if failure is not None:
            logging.getLogger(__name__).error("Create profile failed", exc_info=failure)
            show_profile_error(window, f"No se pudo crear el perfil: {failure}")

    def _on_rename_profile() -> None:
        current_slug = profile_service.active_slug()
        current_name = profile_service.active_name()
        new_name = prompt_rename_profile(window, current_name)
        if not new_name:
            return
        try:
            profile_service.rename(current_slug, new_name)
        except Exception as exc:
            logging.getLogger(__name__).exception("Rename profile failed")
            show_profile_error(window, f"No se pudo renombrar: {exc}")

    dashboard.switch_profile_requested.connect(_on_switch_profile)
    dashboard.new_profile_requested.connect(_on_new_profile)
    dashboard.rename_profile_requested.connect(_on_rename_profile)
    ctx.add_listener(_refresh_profile_chip)
    _refresh_profile_chip()

    # Cambiar claro/oscuro re-estiliza todos los widgets en el hilo de la interfaz:
    # overlay inmediato sobre la ventana mientras dura (chips de Apariencia, cambio
    # de perfil con otro tema, cambio del SO en modo "Sistema"). Se instala después
    # del ``load_all`` inicial: al arrancar ya está el splash.
    theme.set_restyle_wrapper(lambda: busy_overlay(window, "Aplicando el tema…", immediate=True))

    return AppWindow(
        window=window,
        stack=stack,
        zoom=zoom,
        dashboard=dashboard,
        settings=settings,
        quote_wgt=quote_wgt,
        report_wgt=report_wgt,
        gmail_svc=gmail_svc,
        settings_svc=settings_svc,
        quote_svc=quote_svc,
        report_svc=report_svc,
        back_to_dashboard=back_to_dashboard,
    )
