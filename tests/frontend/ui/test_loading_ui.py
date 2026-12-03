"""Pantalla de carga, widgets: ``Spinner`` (CG-01), ``LoadingOverlay`` (CG-02 a
CG-04), ``StartupSplash`` (CG-05) y spinner de las vistas previas (CG-06). IDs
nuevos; catálogo en ``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QLineEdit, QPushButton, QVBoxLayout, QWidget

pytestmark = pytest.mark.ui


def _shown(qtbot, widget: QWidget, size=(400, 300)) -> QWidget:
    qtbot.addWidget(widget)
    widget.resize(*size)
    widget.show()
    qtbot.waitExposed(widget)
    return widget


def _host(qtbot):
    """Ventana con un campo y un botón dentro (lo que el overlay cubre)."""
    host = QWidget()
    lay = QVBoxLayout(host)
    host.edit = QLineEdit()
    host.button = QPushButton("Acción")
    lay.addWidget(host.edit)
    lay.addWidget(host.button)
    return _shown(qtbot, host)


def _has_color(image, color: QColor) -> bool:
    target = color.rgb() & 0xFFFFFF
    for y in range(image.height()):
        for x in range(image.width()):
            if image.pixel(x, y) & 0xFFFFFF == target:
                return True
    return False


# ── CG-01: Spinner ──────────────────────────────────────────────────────────

def test_cg01_spinner_animates_only_while_visible(qtbot):
    """CG-01: el timer corre solo con el spinner visible; cada cuadro avanza el
    ángulo y da la vuelta en 360°."""
    from docpro_frontend.widgets import spinner as sp

    spinner = sp.Spinner(32)
    qtbot.addWidget(spinner)
    assert spinner.size().width() == 32 and spinner.sizeHint().width() == 32
    assert not spinner.is_spinning()

    spinner.show()
    qtbot.waitExposed(spinner)
    assert spinner.is_spinning()
    start = spinner.angle()
    qtbot.waitUntil(lambda: spinner.angle() != start, timeout=1000)

    spinner._angle = 360 - sp.STEP_DEG
    spinner._advance()
    assert spinner.angle() == 0

    spinner.hide()
    assert not spinner.is_spinning()


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_cg01_spinner_paints_theme_color(qtbot, mode):
    """CG-01: pinta el arco con el color del tema activo (claro u oscuro) y
    ``set_color_key`` lo cambia."""
    import docpro_frontend.theme as theme
    from docpro_frontend.widgets.spinner import Spinner

    theme.activate(mode)
    spinner = Spinner(40, "amber")
    qtbot.addWidget(spinner)
    assert _has_color(spinner.grab().toImage(), QColor(theme.current["amber"]))

    spinner.set_color_key("blue")
    assert _has_color(spinner.grab().toImage(), QColor(theme.current["blue"]))


# ── CG-02: LoadingOverlay — instancia, contador y retardo ───────────────────

def test_cg02_for_widget_reuses_one_overlay_per_widget(qtbot):
    """CG-02: ``for_widget`` crea el overlay la primera vez y luego lo reutiliza;
    cada widget tiene el suyo."""
    from docpro_frontend.widgets.loading_overlay import LoadingOverlay

    a, b = _host(qtbot), _host(qtbot)
    ov = LoadingOverlay.for_widget(a)
    assert LoadingOverlay.for_widget(a) is ov
    assert LoadingOverlay.for_widget(b) is not ov
    assert ov.parentWidget() is a and not ov.isVisible() and not ov.is_busy()


def test_cg02_delay_avoids_flicker_and_counter_nests(qtbot):
    """CG-02: no aparece antes del retardo (una tarea rápida no parpadea); aparece
    después; dos ``start`` necesitan dos ``stop``; ``stop`` de más no hace nada."""
    from docpro_frontend.widgets.loading_overlay import LoadingOverlay

    host = _host(qtbot)
    ov = LoadingOverlay(host, delay_ms=80)

    ov.start("Rápido…")
    ov.stop()
    qtbot.wait(150)
    assert not ov.isVisible()

    ov.start("Abriendo…")
    assert ov.is_busy() and not ov.isVisible()
    qtbot.waitUntil(ov.isVisible, timeout=1000)
    assert ov.message() == "Abriendo…"

    ov.start("Segunda tarea…")
    assert ov.pending() == 2 and ov.message() == "Segunda tarea…"
    ov.stop()
    assert ov.isVisible() and ov.is_busy()
    ov.stop()
    assert not ov.isVisible() and not ov.is_busy()
    ov.stop()
    assert ov.pending() == 0


def test_cg02_message_defaults(qtbot):
    """CG-02: mensaje vacío → "Cargando…"; ``set_message`` lo cambia en vivo."""
    from docpro_frontend.widgets.loading_overlay import DEFAULT_MESSAGE, LoadingOverlay

    host = _host(qtbot)
    ov = LoadingOverlay(host, delay_ms=0)
    ov.start("")
    assert ov.message() == DEFAULT_MESSAGE
    ov.set_message("Paso 2…")
    assert ov.message() == "Paso 2…"
    ov.stop()


# ── CG-03: geometría y pintado ──────────────────────────────────────────────

def test_cg03_covers_parent_and_follows_resize(qtbot):
    """CG-03: cubre todo el widget, queda encima de sus hijos, sigue sus cambios
    de tamaño y centra la tarjeta."""
    from docpro_frontend.widgets.loading_overlay import LoadingOverlay

    host = _host(qtbot)
    ov = LoadingOverlay(host, delay_ms=0)
    ov.start("Cargando…")
    assert ov.isVisible() and ov.geometry() == host.rect()
    assert host.children()[-1] is ov  # raise_(): último hijo = encima

    host.resize(620, 480)
    qtbot.waitUntil(lambda: ov.geometry() == host.rect(), timeout=1000)
    card = ov._card.geometry()
    assert abs(card.center().x() - ov.rect().center().x()) <= 1
    assert abs(card.center().y() - ov.rect().center().y()) <= 1
    ov.stop()


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_cg03_veil_uses_theme_background(qtbot, mode):
    """CG-03: el velo se pinta con el fondo del tema y deja ver lo de abajo
    (semitransparente)."""
    import docpro_frontend.theme as theme
    from docpro_frontend.widgets.loading_overlay import VEIL_ALPHA, LoadingOverlay

    theme.activate(mode)
    host = _host(qtbot)
    ov = LoadingOverlay(host, delay_ms=0)
    ov.start()
    pixel = QColor(ov.grab().toImage().pixel(2, 2))
    bg = QColor(theme.current["bg"])
    assert 0 < VEIL_ALPHA < 255
    assert abs(pixel.red() - bg.red()) < 40 and abs(pixel.blue() - bg.blue()) < 40
    ov.stop()


# ── CG-04: bloqueo de entrada ───────────────────────────────────────────────

def test_cg04_blocks_keyboard_and_mouse_while_busy(qtbot):
    """CG-04: con una tarea en curso (aunque el velo aún no se vea) no se puede
    escribir ni hacer clic en el widget cubierto; al terminar, sí."""
    from docpro_frontend.widgets.loading_overlay import LoadingOverlay

    host = _host(qtbot)
    clicks = []
    host.button.clicked.connect(lambda: clicks.append(1))
    ov = LoadingOverlay(host, delay_ms=10_000)  # velo oculto: igual bloquea

    ov.start("Guardando…")
    qtbot.keyClicks(host.edit, "abc")
    qtbot.mouseClick(host.button, qtbot_button())
    assert host.edit.text() == "" and clicks == []

    ov.stop()
    qtbot.keyClicks(host.edit, "abc")
    qtbot.mouseClick(host.button, qtbot_button())
    assert host.edit.text() == "abc" and clicks == [1]


def qtbot_button():
    from PySide6.QtCore import Qt

    return Qt.MouseButton.LeftButton


def test_cg04_other_windows_and_dialogs_still_work(qtbot):
    """CG-04: solo se bloquea el widget cubierto: otra ventana y los diálogos (aunque
    su padre sea el widget cubierto) siguen recibiendo teclado."""
    from docpro_frontend.widgets.loading_overlay import LoadingOverlay

    host, other = _host(qtbot), _host(qtbot)
    dialog = QDialog(host)  # lo libera ``host``
    dialog_edit = QLineEdit(dialog)
    dialog.show()
    ov = LoadingOverlay(host, delay_ms=0)
    ov.start()

    qtbot.keyClicks(other.edit, "ok")
    qtbot.keyClicks(dialog_edit, "si")
    assert other.edit.text() == "ok" and dialog_edit.text() == "si"
    ov.stop()


def test_cg04_blocks_shortcuts_of_covered_widgets_only(qtbot):
    """CG-04: los atajos (``QShortcut``) del widget cubierto se bloquean; los de
    otro widget no."""
    from docpro_frontend.widgets.loading_overlay import LoadingOverlay

    host, other = _host(qtbot), _host(qtbot)
    inside = QShortcut(QKeySequence("Ctrl+S"), host)
    outside = QShortcut(QKeySequence("Ctrl+S"), other)
    ov = LoadingOverlay(host, delay_ms=0)

    assert ov.eventFilter(inside, QEvent(QEvent.Type.Shortcut)) is False  # sin tarea
    ov.start()
    assert ov.eventFilter(inside, QEvent(QEvent.Type.Shortcut)) is True
    assert ov.eventFilter(host.edit, QEvent(QEvent.Type.ShortcutOverride)) is True
    assert ov.eventFilter(outside, QEvent(QEvent.Type.Shortcut)) is False
    assert ov.eventFilter(host.edit, QEvent(QEvent.Type.Paint)) is False  # se sigue pintando
    ov.stop()


def test_cg04_filter_removed_when_idle(qtbot):
    """CG-04: el filtro global se instala solo mientras hay tareas."""
    from docpro_frontend.widgets.loading_overlay import LoadingOverlay

    host = _host(qtbot)
    ov = LoadingOverlay(host, delay_ms=0)
    assert ov._filtering is False
    ov.start()
    ov.start()
    assert ov._filtering is True
    ov.stop()
    assert ov._filtering is True
    ov.stop()
    assert ov._filtering is False


# ── CG-05: StartupSplash ────────────────────────────────────────────────────

def test_cg05_splash_shows_steps_and_closes(qtbot):
    """CG-05: splash sin bordes, centrado, con spinner animado; ``set_message``
    cambia el paso; ``finish(window)`` lo cierra y deja la ventana delante."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication

    from docpro_frontend.widgets.startup_splash import HEIGHT, WIDTH, StartupSplash

    splash = StartupSplash()
    qtbot.addWidget(splash)
    assert splash.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert splash.size().width() == WIDTH and splash.size().height() == HEIGHT

    splash.show_centered()
    assert splash.isVisible() and splash.spinner.is_spinning()
    center = QGuiApplication.primaryScreen().availableGeometry().center()
    assert abs(splash.geometry().center().x() - center.x()) <= 1

    splash.set_message("Actualizando la base de datos…")
    assert splash.message() == "Actualizando la base de datos…"

    window = QWidget()
    qtbot.addWidget(window)
    window.show()
    splash.finish(window)
    assert not splash.isVisible() and not splash.spinner.is_spinning()
    assert window.isVisible()


# ── CG-06: vistas previas ───────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("module", "accent"),
    [("docpro_frontend.quote.views.preview_panel", "amber"),
     ("docpro_frontend.report.views.preview_panel", "blue")],
    ids=["cotizacion", "informe"],
)
def test_cg06_preview_loading_uses_spinner(qtbot, module, accent):
    """CG-06: "Generando vista previa…" muestra un spinner animado (ámbar en
    cotizaciones, azul en informes) que se detiene al terminar."""
    import importlib

    panel = _shown(qtbot, importlib.import_module(module).PreviewPanel(), (360, 500))
    spinner = panel._loading_spinner
    assert spinner._color_key == accent
    assert not spinner.is_spinning()

    panel.set_loading(True)
    assert spinner.is_spinning()
    panel.set_loading(False)
    assert not spinner.is_spinning()


# ── CG-15: overlay inmediato (trabajo en el hilo de la interfaz) ────────────

def test_cg15_immediate_shows_and_paints_at_once(qtbot):
    """CG-15: ``start(immediate=True)`` se muestra sin esperar el retardo (para
    trabajo que ocupa el hilo de la interfaz, como cambiar el tema)."""
    from docpro_frontend.widgets.loading_overlay import LoadingOverlay

    host = _host(qtbot)
    ov = LoadingOverlay(host, delay_ms=10_000)
    ov.start("Aplicando el tema…", immediate=True)
    assert ov.isVisible() and ov.geometry() == host.rect()
    ov.stop()
    assert not ov.isVisible()


def test_cg15_nested_task_restores_outer_message(qtbot):
    """CG-15: una tarea anidada (aplicar el tema dentro de cambiar de perfil)
    muestra su mensaje y, al terminar, vuelve el de la tarea exterior; una tarea
    inmediata anidada en una con retardo muestra el overlay ya."""
    from docpro_frontend.widgets.loading_overlay import LoadingOverlay

    host = _host(qtbot)
    ov = LoadingOverlay(host, delay_ms=10_000)
    ov.start("Cambiando de perfil…")
    assert not ov.isVisible()
    ov.start("Aplicando el tema…", immediate=True)
    assert ov.isVisible() and ov.message() == "Aplicando el tema…"
    ov.stop()
    assert ov.isVisible() and ov.message() == "Cambiando de perfil…"
    ov.stop()
    assert not ov.isVisible()
