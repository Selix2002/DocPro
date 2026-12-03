"""MO: modo oscuro completo (normalización de hojas por rol) y diálogos abiertos
desde la vista con zoom (antes se veían como un rectángulo negro)."""
from __future__ import annotations

import pytest


# ── MO-01: normalización por rol ────────────────────────────────────────────

def test_mo01_role_aware_and_idempotent():
    """MO-01: el mismo color cambia según su rol (#E5E7EB borde → borde oscuro;
    #111827 texto → texto claro, fondo → se queda) y normalizar dos veces no
    cambia nada."""
    from docpro_frontend.theme import normalize_stylesheet

    qss = ("QFrame { background: #FFFFFF; border: 1px solid #E5E7EB; color: #111827; }"
           "QLabel:hover { background-color: white; color: #6B7280; }"
           "QWidget#Dark { background: #111827; }")
    dark = normalize_stylesheet(qss, True)
    assert "background: #1F2937" in dark and "border: 1px solid #374151" in dark
    assert "color: #F9FAFB" in dark and "color: #9CA3AF" in dark
    assert "background-color: #1F2937" in dark and "background: #111827" in dark
    assert normalize_stylesheet(dark, True) == dark
    light = normalize_stylesheet(dark, False)
    assert normalize_stylesheet(light, False) == light
    assert "color: #111827" in light and "border: 1px solid #E5E7EB" in light


def test_mo01_unknown_light_background_is_darkened():
    """MO-01: un fondo claro sin entrada en el mapa también se oscurece."""
    from docpro_frontend.theme import _luminance, normalize_stylesheet

    out = normalize_stylesheet("background: #FFF7ED;", True)
    color = out.split(":")[1].strip(" ;")
    assert _luminance(color) < 0.2


# ── MO-02: widgets nuevos en modo oscuro ────────────────────────────────────

def test_mo02_new_widget_with_light_literals_gets_dark(qtbot):
    """MO-02: con el modo oscuro activo, una hoja con colores claros fijos que se
    asigna después (widget nuevo o re-estilizado) se oscurece al vuelo; las
    muestras marcadas ``themeFixed`` no se tocan."""
    from PySide6.QtWidgets import QLabel

    from docpro_frontend import theme

    theme.activate("dark")
    label = QLabel("hola")
    qtbot.addWidget(label)
    label.setStyleSheet("background: #FFFFFF; color: #111827;")
    assert label.styleSheet() == "background: #1F2937; color: #F9FAFB;"

    swatch = QLabel()
    qtbot.addWidget(swatch)
    swatch.setProperty("themeFixed", True)
    swatch.setStyleSheet("background: #FFFFFF;")
    assert swatch.styleSheet() == "background: #FFFFFF;"


def test_mo02_palette_follows_theme(qtbot):
    """MO-02: la paleta de Qt (diálogos y controles sin hoja propia) sigue al
    tema de la app, no al del SO."""
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QApplication

    from docpro_frontend import theme

    theme.activate("dark")
    assert QApplication.palette().color(QPalette.ColorRole.Window).name().upper() == theme._DARK["bg"]
    theme.activate("light")
    assert QApplication.palette().color(QPalette.ColorRole.Window).name().upper() == theme._LIGHT["bg"]


# ── MO-03: ida y vuelta en vivo ─────────────────────────────────────────────

def test_mo03_live_roundtrip_restores_light_exactly(qtbot):
    """MO-03: claro → oscuro → claro deja la hoja original intacta."""
    from PySide6.QtWidgets import QLabel

    from docpro_frontend import theme

    theme.activate("light")
    label = QLabel()
    qtbot.addWidget(label)
    original = "background: #F9FAFB; color: #9CA3AF; border: 1px solid #E5E7EB;"
    label.setStyleSheet(original)
    theme.activate("dark")
    assert label.styleSheet() != original
    theme.activate("light")
    assert label.styleSheet() == original


# ── MO-04: diálogos desde la vista con zoom ─────────────────────────────────

@pytest.mark.parametrize("kind", ["messagebox", "dialog"])
def test_mo04_dialog_from_zoomed_editor_is_real_window(main_window, qtbot, kind):
    """MO-04: un diálogo cuyo padre está dentro del editor (escena con zoom) se
    abre como ventana propia de la ventana principal, no embebido en la escena."""
    from PySide6.QtWidgets import QDialog, QMessageBox

    parent = main_window.quote_wgt
    assert any(w.graphicsProxyWidget() is not None for w in _ancestors(parent))
    dlg = QMessageBox(parent) if kind == "messagebox" else QDialog(parent)
    assert dlg.graphicsProxyWidget() is None
    assert dlg.parentWidget() is main_window.window
    assert dlg.isWindow()


def _ancestors(w):
    while w is not None:
        yield w
        w = w.parentWidget()
