"""Pantalla de carga, servicios: ``busy.wait`` (CG-07), ``busy.run_busy`` (CG-08),
``busy.busy_overlay`` (CG-09), precarga del motor PDF (CG-10) y arranque con
splash (CG-11). IDs nuevos; catálogo en ``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

import importlib
import logging
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMainWindow, QWidget

MAIN = threading.main_thread()


def _target(qtbot) -> QWidget:
    w = QWidget()
    qtbot.addWidget(w)
    w.resize(300, 200)
    w.show()
    return w


def _overlay(widget):
    from docpro_frontend.widgets.loading_overlay import LoadingOverlay

    return LoadingOverlay.for_widget(widget)


# ── CG-07: wait ─────────────────────────────────────────────────────────────

def test_cg07_wait_runs_in_other_thread_and_returns(qtbot):
    """CG-07: ``wait`` corre la función fuera del hilo de la interfaz y devuelve
    su resultado."""
    from docpro_frontend.services.busy import wait

    seen = []
    assert wait(lambda: seen.append(threading.current_thread()) or 42) == 42
    assert seen and seen[0] is not MAIN


def test_cg07_wait_reraises_the_same_exception(qtbot):
    """CG-07: una excepción de la función se relanza tal cual en el llamador."""
    from docpro_frontend.services.busy import wait

    class Boom(Exception):
        pass

    def fail():
        raise Boom("disco lleno")

    with pytest.raises(Boom, match="disco lleno"):
        wait(fail)


def test_cg07_wait_keeps_ui_responsive(qtbot):
    """CG-07: mientras espera, el hilo de la interfaz sigue procesando eventos
    (timers, pintado): la ventana no se congela."""
    from docpro_frontend.services.busy import wait

    fired = []
    QTimer.singleShot(0, lambda: fired.append(threading.current_thread()))

    def slow():
        time.sleep(0.3)
        return list(fired)

    during = wait(slow)
    assert during and during[0] is MAIN


def test_cg07_wait_without_app_or_off_ui_thread_runs_inline(qtbot, monkeypatch):
    """CG-07: sin ``QApplication``, o llamado desde otro hilo, corre la función
    directamente en el hilo actual."""
    from docpro_frontend.services import busy

    monkeypatch.setattr(busy, "QCoreApplication", SimpleNamespace(instance=lambda: None))
    assert busy.wait(threading.current_thread) is MAIN
    monkeypatch.undo()

    out = []
    t = threading.Thread(target=lambda: out.append(busy.wait(threading.current_thread) is threading.current_thread()))
    t.start()
    t.join()
    assert out == [True]


# ── CG-08: run_busy ─────────────────────────────────────────────────────────

def test_cg08_run_busy_shows_overlay_during_task(qtbot, sync_pool):
    """CG-08: mientras corre la tarea el overlay del widget está activo con el
    mensaje; se cierra antes de ``on_result`` (que puede abrir diálogos)."""
    from docpro_frontend.services.busy import run_busy

    target = _target(qtbot)
    ov = _overlay(target)
    during, at_result = [], []

    def task():
        during.append((ov.pending(), ov.message()))
        return "listo"

    run_busy(target, task, lambda v: at_result.append((v, ov.pending())), message="Abriendo…")
    assert during == [(1, "Abriendo…")]
    assert at_result == [("listo", 0)]
    assert len(sync_pool.started) == 1
    assert not ov.isVisible()  # tarea rápida: el velo no llegó a mostrarse


def test_cg08_run_busy_error_closes_overlay(qtbot, sync_pool, caplog):
    """CG-08: si la tarea falla se cierra el overlay y se llama a ``on_error`` con
    el mensaje; sin ``on_error`` se registra un aviso."""
    from docpro_frontend.services.busy import run_busy

    target = _target(qtbot)
    ov = _overlay(target)
    errors = []

    def fail():
        raise ValueError("sin conexión")

    run_busy(target, fail, on_error=lambda m: errors.append((m, ov.pending())))
    assert errors == [("sin conexión", 0)]

    with caplog.at_level(logging.WARNING, logger="docpro_frontend.services.busy"):
        run_busy(target, fail)
    assert ov.pending() == 0
    assert "sin conexión" in caplog.text


def test_cg08_run_busy_without_target(qtbot, sync_pool):
    """CG-08: sin widget (``None``) corre igual, sin overlay."""
    from docpro_frontend.services.busy import run_busy

    got = []
    run_busy(None, lambda: 7, got.append)
    assert got == [7]


def test_cg08_run_busy_real_thread_overlay_until_done(qtbot):
    """CG-08 (pool real): el overlay sigue activo y se muestra mientras la tarea
    no termina; al terminar se cierra y llega el resultado."""
    from docpro_frontend.services.busy import run_busy

    target = _target(qtbot)
    ov = _overlay(target)
    gate = threading.Event()
    got = []

    run_busy(target, lambda: gate.wait(5) and "ok", got.append, message="Generando…")
    assert ov.is_busy()
    qtbot.waitUntil(ov.isVisible, timeout=2000)
    gate.set()
    qtbot.waitUntil(lambda: got == ["ok"], timeout=5000)
    assert not ov.is_busy() and not ov.isVisible()


def test_cg08_run_busy_widget_closed_before_finish(qtbot):
    """CG-08 (pool real): si el widget se destruye antes de que termine la tarea,
    el resultado llega igual y no falla al cerrar el overlay."""
    import shiboken6

    from docpro_frontend.services.busy import run_busy

    target = QWidget()
    gate = threading.Event()
    got = []
    run_busy(target, lambda: gate.wait(5) and 1, got.append)
    shiboken6.delete(target)
    gate.set()
    qtbot.waitUntil(lambda: got == [1], timeout=5000)


# ── CG-09: busy_overlay ─────────────────────────────────────────────────────

def test_cg09_busy_overlay_context(qtbot):
    """CG-09: el overlay está activo durante el bloque y se cierra al salir, también
    si el bloque lanza una excepción; sin widget entrega ``None``."""
    from docpro_frontend.services.busy import busy_overlay

    target = _target(qtbot)
    with busy_overlay(target, "Validando…") as ov:
        assert ov.pending() == 1 and ov.message() == "Validando…"
    assert ov.pending() == 0

    with pytest.raises(RuntimeError):
        with busy_overlay(target, "x"):
            raise RuntimeError("falló")
    assert ov.pending() == 0

    with busy_overlay(None) as none:
        assert none is None


# ── CG-10: precarga del motor PDF ───────────────────────────────────────────

def test_cg10_warm_up_imports_pdf_engine_in_pool(qtbot, sync_pool, monkeypatch):
    """CG-10: ``warm_up_pdf_engine`` importa el módulo de PDF en un ``Worker``."""
    from docpro_frontend.services import warmup

    monkeypatch.setattr(warmup, "PDF_ENGINE_MODULE", "json")
    monkeypatch.delitem(sys.modules, "json")
    warmup.warm_up_pdf_engine()
    assert len(sync_pool.started) == 1
    assert "json" in sys.modules


def test_cg10_warm_up_failure_only_logs(qtbot, sync_pool, monkeypatch, caplog):
    """CG-10: si el import falla (p. ej. falta Pango) solo se registra un aviso."""
    from docpro_frontend.services import warmup

    monkeypatch.setattr(warmup, "PDF_ENGINE_MODULE", "docpro_modulo_que_no_existe")
    with caplog.at_level(logging.WARNING, logger="docpro_frontend.services.warmup"):
        warmup.warm_up_pdf_engine()
    assert "No se pudo precargar el motor PDF" in caplog.text


def test_cg10_default_module_is_pdf_service():
    """CG-10: por defecto precarga ``pdf_service`` (el que importa WeasyPrint)."""
    from docpro_frontend.services import warmup

    assert warmup.PDF_ENGINE_MODULE == "docpro_backend.services.pdf_service"


# ── CG-11: arranque con splash ──────────────────────────────────────────────

class _Startup:
    """``main.launch`` con perfiles, migraciones y ventana simulados."""

    def __init__(self, qtbot, monkeypatch, *, fail_at: str | None = None) -> None:
        main = importlib.import_module("docpro_frontend.main")
        from docpro_frontend.services import warmup

        self.steps: list[tuple[str, str, bool]] = []
        self.splashes: list = []
        self.warmed = []
        self.window = QMainWindow()
        qtbot.addWidget(self.window)
        outer = self

        class Splash(main.StartupSplash):
            def __init__(self):
                super().__init__()
                outer.splashes.append(self)

        def step(name):
            def fn():
                outer.steps.append((name, outer.splashes[-1].message(), threading.current_thread() is MAIN))
                if fail_at == name:
                    raise RuntimeError(f"falló {name}")
            return fn

        def build():
            step("window")()
            return SimpleNamespace(window=self.window)

        monkeypatch.setattr(main, "StartupSplash", Splash)
        monkeypatch.setattr(main, "_bootstrap_profiles", step("profiles"))
        monkeypatch.setattr(main, "_run_migrations", step("migrations"))
        monkeypatch.setattr(main, "_build_window", build)
        monkeypatch.setattr(warmup, "warm_up_pdf_engine", lambda: self.warmed.append(True))
        self.main = main


def test_cg11_launch_steps_off_ui_thread_then_window(qtbot, monkeypatch, qapp):
    """CG-11: el splash muestra cada paso; perfiles y migraciones corren fuera del
    hilo de la interfaz, la ventana en él; al final se muestra la ventana, se
    cierra el splash y se precarga el motor PDF."""
    st = _Startup(qtbot, monkeypatch)
    ui = st.main.launch(qapp)

    assert st.steps == [
        ("profiles", "Cargando perfil…", False),
        ("migrations", "Actualizando la base de datos…", False),
        ("window", "Preparando la ventana…", True),
    ]
    assert ui.window is st.window and st.window.isVisible()
    assert len(st.splashes) == 1 and not st.splashes[0].isVisible()
    assert st.warmed == [True]


def test_cg11_launch_failure_warns_and_returns_none(qtbot, monkeypatch, qapp, answer_dialogs):
    """CG-11: si falla una migración se cierra el splash, se avisa con el error y
    no se arma la ventana."""
    st = _Startup(qtbot, monkeypatch, fail_at="migrations")
    assert st.main.launch(qapp) is None

    assert [s[0] for s in st.steps] == ["profiles", "migrations"]
    rec = answer_dialogs.records[-1]
    assert rec.title == "DocPro" and "falló migrations" in rec.text
    assert not st.splashes[0].isVisible()
    assert not st.window.isVisible() and st.warmed == []


@pytest.mark.parametrize(("ui", "code"), [(object(), 0), (None, 1)], ids=["ok", "fallo"])
def test_cg11_main_exit_code(monkeypatch, qapp, ui, code):
    """CG-11: ``main`` reutiliza la ``QApplication``, aplica la hoja global y sale
    con el código del loop, o con 1 si el arranque falló (sin entrar al loop)."""
    main = importlib.import_module("docpro_frontend.main")

    saved_style = qapp.styleSheet()
    loops = []
    monkeypatch.setattr(main, "_setup_logging", lambda: None)
    monkeypatch.setattr(sys, "frozen", True, raising=False)  # sin hupper
    monkeypatch.setattr(main, "launch", lambda app: ui if app is qapp else None)
    monkeypatch.setattr(qapp, "exec", lambda: loops.append(1) or 0)
    try:
        with pytest.raises(SystemExit) as exc:
            main.main()
        assert exc.value.code == code
        assert "font-family" in qapp.styleSheet()
        assert loops == ([1] if ui is not None else [])
    finally:
        qapp.setStyleSheet(saved_style)


# ── CG-15: overlay inmediato y envoltorio del cambio de tema ────────────────

def test_cg15_busy_overlay_immediate(qtbot):
    """CG-15: ``busy_overlay(..., immediate=True)`` muestra el overlay al entrar."""
    from docpro_frontend.services.busy import busy_overlay

    target = _target(qtbot)
    qtbot.waitExposed(target)
    with busy_overlay(target, "Aplicando el tema…", immediate=True) as ov:
        assert ov.isVisible()
    assert not ov.isVisible()


def test_cg15_theme_wrapper_only_when_palette_changes(qtbot, monkeypatch):
    """CG-15: el envoltorio de ``theme.activate`` rodea el re-estilizado solo si
    el tema cambia de verdad (claro → oscuro), no si queda igual."""
    from contextlib import contextmanager

    import docpro_frontend.theme as theme

    events = []

    @contextmanager
    def wrapper():
        events.append("enter")
        yield
        events.append("exit")

    real = theme._restyle_live
    monkeypatch.setattr(theme, "_restyle_live", lambda old, new: (events.append("restyle"), real(old, new)))
    theme.set_restyle_wrapper(wrapper)

    theme.activate("light")
    assert events == []
    theme.activate("dark")
    assert events == ["enter", "restyle", "exit"]
    assert theme.current is theme._DARK


def test_cg15_theme_wrapper_failure_does_not_block_theme(qtbot, caplog):
    """CG-15: si el envoltorio falla, el tema se cambia igual (y se registra)."""
    import docpro_frontend.theme as theme

    def broken():
        raise RuntimeError("ventana destruida")

    theme.set_restyle_wrapper(broken)
    with caplog.at_level(logging.ERROR, logger="docpro_frontend.theme"):
        theme.activate("dark")
    assert theme.current is theme._DARK
    assert "restyle wrapper failed" in caplog.text
    theme.set_restyle_wrapper(None)
    theme.activate("light")
    assert theme.current is theme._LIGHT
