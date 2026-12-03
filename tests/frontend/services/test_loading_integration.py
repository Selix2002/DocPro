"""Pantalla de carga, integración: perfiles (CG-12), Ajustes — validar Groq y
backups (CG-13) y editores de cotización e informe (CG-14). Cada acción lenta corre
fuera del hilo de la interfaz o con el overlay de carga activo, y el overlay se
cierra al terminar (también si falla). IDs nuevos; catálogo en
``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

import importlib
import threading

import pytest

from tests.factories import make_client, make_quote, make_report

MAIN = threading.main_thread()


def _overlay(widget):
    from docpro_frontend.widgets.loading_overlay import LoadingOverlay

    return LoadingOverlay.for_widget(widget)


def _spy(monkeypatch, module, name, overlay, log, *, fail: Exception | None = None):
    """Reemplaza ``module.name`` por un envoltorio que anota (hilo de UI?, tareas
    del overlay, mensaje) y llama al original (o lanza ``fail``)."""
    original = getattr(module, name)

    def wrapper(*args, **kwargs):
        log.append((threading.current_thread() is MAIN, overlay.pending(), overlay.message()))
        if fail is not None:
            raise fail
        return original(*args, **kwargs)

    monkeypatch.setattr(module, name, wrapper)
    return log


# ── CG-12: perfiles ─────────────────────────────────────────────────────────

def test_cg12_switch_to_migrates_off_ui_thread(qtbot, isolated_env, monkeypatch):
    """CG-12: ``switch_to`` activa el perfil en el hilo de la interfaz (sus
    listeners tocan widgets) y migra la BD nueva en otro hilo."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_frontend.services import profile_service

    ctx = ProfileContext.get()
    ctx.registry().create_profile("Segundo")
    listener_threads, migration_threads = [], []
    ctx.add_listener(lambda: listener_threads.append(threading.current_thread()))
    real = profile_service.run_migrations

    def migrations():
        migration_threads.append(threading.current_thread())
        real()

    monkeypatch.setattr(profile_service, "run_migrations", migrations)
    profile_service.switch_to("segundo")

    assert ctx.active_slug() == "segundo"
    assert listener_threads and all(t is MAIN for t in listener_threads)
    assert len(migration_threads) == 1 and migration_threads[0] is not MAIN
    assert (isolated_env.data_dir / "profiles" / "segundo" / "docpro.db").exists()


@pytest.mark.parametrize(
    ("action", "service_fn", "message"),
    [("switch", "switch_to", "Cambiando de perfil…"),
     ("new", "create_and_activate", "Creando el perfil…")],
    ids=["cambiar", "nuevo"],
)
def test_cg12_window_overlay_during_profile_change(main_window, answer_dialogs, monkeypatch,
                                                    action, service_fn, message):
    """CG-12: cambiar o crear un perfil cubre toda la ventana con el overlay mientras
    dura; al terminar se cierra y la ventana queda en el perfil nuevo."""
    from PySide6.QtWidgets import QDialog

    from docpro_backend.db.profile_context import ProfileContext
    from docpro_frontend.header.dialogs.profile_dialogs import _NameDialog
    from docpro_frontend.services import profile_service

    ui = main_window
    ov = _overlay(ui.window)
    log = _spy(monkeypatch, profile_service, service_fn, ov, [])
    if action == "switch":
        ProfileContext.get().registry().create_profile("Segundo")
        ui.dashboard.switch_profile_requested.emit("segundo")
        expected = "DocPro — Segundo"
    else:
        def typing(dlg):
            dlg._input.setText("Taller Norte")
            return QDialog.DialogCode.Accepted
        answer_dialogs.handle(_NameDialog, typing)
        ui.dashboard.new_profile_requested.emit()
        expected = "DocPro — Taller Norte"

    assert log == [(True, 1, message)]
    assert ov.pending() == 0 and not ov.isVisible()
    assert ui.window.windowTitle() == expected


def test_cg12_failure_closes_overlay_before_error(main_window, monkeypatch):
    """CG-12: si el cambio falla, el overlay ya está cerrado cuando aparece el aviso
    y la ventana sigue en el perfil anterior."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_frontend import app_window
    from docpro_frontend.services import profile_service

    ProfileContext.get().registry().create_profile("Segundo")
    ov = _overlay(main_window.window)

    def boom(slug):
        raise profile_service.ProfileServiceError("disco lleno")

    shown = []
    monkeypatch.setattr(profile_service, "switch_to", boom)
    monkeypatch.setattr(app_window, "show_profile_error", lambda parent, text: shown.append((text, ov.pending())))
    main_window.dashboard.switch_profile_requested.emit("segundo")

    assert shown == [("No se pudo cambiar de perfil: disco lleno", 0)]
    assert main_window.window.windowTitle() == "DocPro — Pruebas"


# ── CG-13: Ajustes ──────────────────────────────────────────────────────────

@pytest.mark.parametrize(("ok", "status"), [(True, "Validada"), (False, "API key inválida")])
def test_cg13_groq_validate_off_ui_thread(settings_screen, monkeypatch, ok, status):
    """CG-13: "Validar" consulta Groq fuera del hilo de la interfaz, con el overlay
    sobre Ajustes; el resultado se refleja en la tarjeta y el overlay se cierra."""
    svc = settings_screen.svc
    svc.load_all()
    ov = _overlay(settings_screen.widget)
    calls = []

    def validate(api_key, model):
        calls.append((threading.current_thread() is MAIN, ov.pending(), ov.message(), api_key))
        return (True, "API key válida") if ok else (False, "API key inválida")

    cards = []
    monkeypatch.setattr(svc._groq_svc, "validate", validate)
    monkeypatch.setattr(settings_screen.widget.content, "update_card_status",
                        lambda key, text, state: cards.append((key, text)))
    svc._on_groq_validate("gsk_prueba", "llama-3.3-70b-versatile")

    assert calls == [(False, 1, "Validando la API key…", "gsk_prueba")]
    assert cards == [("groq", status)]
    assert ov.pending() == 0


def test_cg13_backup_export_copies_off_ui_thread(settings_screen, tmp_path, answer_dialogs, monkeypatch):
    """CG-13: exportar copia la BD fuera del hilo de la interfaz, con el overlay
    sobre Ajustes."""
    from docpro_frontend.services import backup_service

    svc = settings_screen.svc
    svc.load_all()
    ov = _overlay(settings_screen.widget)
    log = _spy(monkeypatch, backup_service.shutil, "copy2", ov, [])
    answer_dialogs.answer_file(tmp_path / "copia.db")
    svc._on_backup_export()

    assert log == [(False, 1, "Exportando la copia de seguridad…")]
    assert (tmp_path / "copia.db").exists() and ov.pending() == 0


def test_cg13_backup_restore_copy_and_migration_off_ui_thread(settings_screen, db_at_revision,
                                                              answer_dialogs, monkeypatch, isolated_env):
    """CG-13: restaurar copia el archivo y migra la BD fuera del hilo de la
    interfaz, cada paso con su mensaje; al final el overlay se cierra y la BD queda
    en la última revisión."""
    from docpro_frontend.services import backup_service, profile_bootstrap
    from tests.conftest import alembic_head, current_revision

    backup = db_at_revision("e5f6a7b8c9d0")
    svc = settings_screen.svc
    svc.load_all()
    ov = _overlay(settings_screen.widget)
    copies = _spy(monkeypatch, backup_service.shutil, "copy2", ov, [])
    migrations = _spy(monkeypatch, profile_bootstrap, "run_migrations", ov, [])
    answer_dialogs.answer_file(backup).answer(answer_dialogs.ACCEPT)
    svc._on_backup_restore()

    assert copies and all(c == (False, 1, "Restaurando la copia de seguridad…") for c in copies)
    assert migrations == [(False, 1, "Actualizando la base de datos…")]
    assert ov.pending() == 0
    assert current_revision(isolated_env.db_path) == alembic_head()


# ── CG-14: editores ─────────────────────────────────────────────────────────

EDITORS = {
    "quote": dict(
        fixture="quote_editor", factory=make_quote, module="docpro_frontend.services.quote_service",
        load="_load_quote", duplicate="_duplicate_quote", send_render="_render_pdf_for_send",
        noun="la cotización", accent="amber",
    ),
    "report": dict(
        fixture="report_editor", factory=make_report, module="docpro_frontend.services.report_service",
        load="_load_report", duplicate="_duplicate_report", send_render="_render_report_for_send",
        noun="el informe", accent="blue",
    ),
}


@pytest.fixture(params=["quote", "report"], ids=["cotizacion", "informe"])
def editor(request, session):
    cfg = EDITORS[request.param]
    ed = request.getfixturevalue(cfg["fixture"])
    ed.cfg = cfg
    ed.module = importlib.import_module(cfg["module"])
    ed.overlay = _overlay(ed.widget)
    return ed


def _doc(editor, session, **kwargs):
    client = make_client(session, email="compras@cliente.cl", commit=True)
    return editor.cfg["factory"](session, client=client, commit=True, **kwargs)


def test_cg14_editor_overlay_accent(editor):
    """CG-14: el spinner del overlay usa el color del editor (ámbar / azul)."""
    assert editor.overlay._spinner._color_key == editor.cfg["accent"]


def test_cg14_open_existing_shows_overlay(editor, session, monkeypatch):
    """CG-14: abrir un documento carga con el overlay "Abriendo…" y lo cierra al
    terminar, con el documento cargado."""
    doc = _doc(editor, session)
    log = _spy(monkeypatch, editor.module, editor.cfg["load"], editor.overlay, [])
    editor.svc.open_existing(doc.document_id)

    assert log == [(True, 1, f"Abriendo {editor.cfg['noun']}…")]  # pool síncrono
    assert editor.overlay.pending() == 0 and not editor.overlay.isVisible()
    assert editor.svc._doc_id == doc.document_id


def test_cg14_open_failure_closes_overlay(editor, session, monkeypatch, answer_dialogs):
    """CG-14: si la carga falla, el overlay se cierra igual (no queda la pantalla
    bloqueada)."""
    doc = _doc(editor, session)
    _spy(monkeypatch, editor.module, editor.cfg["load"], editor.overlay, [], fail=RuntimeError("BD bloqueada"))
    editor.svc.open_existing(doc.document_id)
    assert editor.overlay.pending() == 0


def test_cg14_duplicate_shows_overlay(editor, session, monkeypatch, answer_dialogs):
    """CG-14: duplicar muestra "Duplicando…" y luego abre la copia ("Abriendo…")."""
    doc = _doc(editor, session, status="Finalizado")
    editor.svc.open_existing(doc.document_id)
    dup = _spy(monkeypatch, editor.module, editor.cfg["duplicate"], editor.overlay, [])
    load = _spy(monkeypatch, editor.module, editor.cfg["load"], editor.overlay, [])
    answer_dialogs.answer(answer_dialogs.ACCEPT)
    editor.header.duplicate_requested.emit()

    assert dup == [(True, 1, f"Duplicando {editor.cfg['noun']}…")]
    assert load == [(True, 1, f"Abriendo {editor.cfg['noun']}…")]
    assert editor.overlay.pending() == 0 and editor.svc._doc_id != doc.document_id


def test_cg14_restore_version_shows_overlay(editor, session, monkeypatch, answer_dialogs):
    """CG-14: restaurar una versión corre con "Restaurando la versión…"."""
    doc = _doc(editor, session)
    editor.svc.open_existing(doc.document_id)
    log = _spy(monkeypatch, editor.module, "restore_version", editor.overlay, [])
    answer_dialogs.answer("Restaurar")
    editor.svc._on_restore_version(1)

    assert log == [(True, 1, "Restaurando la versión…")]
    assert editor.overlay.pending() == 0


def test_cg14_export_pdf_shows_overlay(editor, session, monkeypatch, answer_dialogs, tmp_path):
    """CG-14: exportar el PDF muestra "Exportando el PDF…" y genera el archivo."""
    doc = _doc(editor, session)
    editor.svc.open_existing(doc.document_id)
    log = _spy(monkeypatch, editor.module, "_render_pdf_to_path", editor.overlay, [])
    answer_dialogs.answer_file(tmp_path / "salida.pdf")
    editor.header.generate_pdf_requested.emit()

    assert log == [(True, 1, "Exportando el PDF…")]
    assert (tmp_path / "salida.pdf").exists() and editor.overlay.pending() == 0


def test_cg14_export_pdf_failure_closes_overlay_then_warns(editor, session, monkeypatch, answer_dialogs, tmp_path):
    """CG-14: si exportar falla, el overlay se cierra y se muestra el error."""
    doc = _doc(editor, session)
    editor.svc.open_existing(doc.document_id)
    _spy(monkeypatch, editor.module, "_render_pdf_to_path", editor.overlay, [], fail=OSError("sin espacio"))
    answer_dialogs.answer_file(tmp_path / "salida.pdf")
    editor.header.generate_pdf_requested.emit()

    assert editor.overlay.pending() == 0
    rec = answer_dialogs.records[-1]
    assert rec.title == "Error al exportar PDF" and "sin espacio" in rec.text


def test_cg14_send_shows_overlay_for_pdf_and_email(editor, session, monkeypatch, answer_dialogs, fake_gmail):
    """CG-14: enviar por Gmail muestra "Preparando el PDF…" mientras genera el
    adjunto y "Enviando el correo…" mientras envía; al terminar, Enviado."""
    from PySide6.QtWidgets import QDialog

    from docpro_frontend.mail.views.email_composer_dialog import EmailComposerDialog

    doc = _doc(editor, session, status="Finalizado")
    editor.svc.open_existing(doc.document_id)
    render = _spy(monkeypatch, editor.module, editor.cfg["send_render"], editor.overlay, [])
    send = _spy(monkeypatch, editor.module, "_send_email_via_gmail", editor.overlay, [])
    answer_dialogs.handle(EmailComposerDialog, lambda dlg: QDialog.DialogCode.Accepted)
    editor.header.send_requested.emit()

    assert render == [(True, 1, "Preparando el PDF…")]
    assert send == [(True, 1, "Enviando el correo…")]
    assert editor.overlay.pending() == 0 and editor.svc._status == "Enviado"


# ── CG-15: tema y perfil con overlay inmediato ──────────────────────────────

def _record_restyle(monkeypatch, overlay, log):
    import docpro_frontend.theme as theme

    real = theme._restyle_live

    def wrapper(old, new):
        log.append((overlay.isVisible(), overlay.pending(), overlay.message()))
        real(old, new)

    monkeypatch.setattr(theme, "_restyle_live", wrapper)
    return log


def _shown_window(qtbot, ui):
    ui.window.show()
    qtbot.waitExposed(ui.window)
    return _overlay(ui.window)


def test_cg15_theme_chip_shows_loader_on_window(main_window, qtbot, monkeypatch):
    """CG-15: elegir Oscuro/Claro en Apariencia muestra el overlay "Aplicando el
    tema…" sobre la ventana, ya visible mientras se re-estiliza; elegir el mismo
    tema no lo muestra."""
    import docpro_frontend.theme as theme

    ui = main_window
    ov = _shown_window(qtbot, ui)
    log = _record_restyle(monkeypatch, ov, [])
    chips = ui.settings.content.appearance_form

    chips.theme_changed.emit("dark")
    assert log == [(True, 1, "Aplicando el tema…")]
    assert theme.current is theme._DARK and not ov.isVisible() and ov.pending() == 0

    chips.theme_changed.emit("dark")  # sin cambio: nada que re-estilizar
    assert len(log) == 1
    chips.theme_changed.emit("light")
    assert log[-1] == (True, 1, "Aplicando el tema…") and not ov.isVisible()


def test_cg15_profile_switch_loader_visible_and_theme_nested(main_window, qtbot, monkeypatch):
    """CG-15: cambiar de perfil muestra el overlay al instante (aunque migrar sea
    rápido); si el perfil nuevo usa otro tema, durante el re-estilizado se lee
    "Aplicando el tema…" y luego vuelve "Cambiando de perfil…"."""
    import docpro_frontend.theme as theme
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_backend.db.session import SessionLocal
    from docpro_backend.repositories.config.settings import SettingRepository
    from docpro_frontend.services import profile_service

    ui = main_window
    ov = _shown_window(qtbot, ui)
    ProfileContext.get().registry().create_profile("Segundo")
    real_switch = profile_service.switch_to
    during_switch, after_switch = [], []

    def switch(slug):
        during_switch.append((ov.isVisible(), ov.message()))
        real_switch(slug)
        s = SessionLocal()  # el perfil nuevo guarda el modo oscuro
        SettingRepository(s).set("theme", "dark")
        s.commit()
        s.close()
        after_switch.append(ov.message())

    monkeypatch.setattr(profile_service, "switch_to", switch)
    restyles = _record_restyle(monkeypatch, ov, [])
    ui.dashboard.switch_profile_requested.emit("segundo")

    assert during_switch == [(True, "Cambiando de perfil…")]
    assert after_switch == ["Cambiando de perfil…"]
    assert restyles == [(True, 2, "Aplicando el tema…")]
    assert theme.current is theme._DARK
    assert ov.pending() == 0 and not ov.isVisible()
    assert ui.window.windowTitle() == "DocPro — Segundo"
