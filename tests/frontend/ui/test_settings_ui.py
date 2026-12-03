"""Ajustes: guardia al volver (UI-60), tema (UI-61..63) y Groq / Gmail (UI-64)."""
from __future__ import annotations

import pytest


pytestmark = pytest.mark.ui


def _go_to_settings(ui):
    ui.dashboard.settings_requested.emit()
    assert ui.stack.currentWidget() is ui.settings


def _company(ui):
    return ui.settings.content.company_form


def _chip(ui, key):
    return ui.settings.content.appearance_form._chips[key]


def _click(qtbot, widget):
    from PySide6.QtCore import Qt

    qtbot.mouseClick(widget, Qt.MouseButton.LeftButton)


# ── UI-60 ───────────────────────────────────────────────────────────────────

def test_ui60_back_without_changes_navigates_directly(main_window, answer_dialogs):
    """UI-60: sin cambios, "← Inicio" vuelve al dashboard sin diálogo."""
    _go_to_settings(main_window)
    main_window.settings.back_requested.emit()
    assert main_window.stack.currentWidget() is main_window.dashboard
    assert answer_dialogs.records == []


def test_ui60_unsaved_change_cancel_stays(main_window, answer_dialogs):
    """UI-60: cambio sin guardar + "← Inicio" → diálogo; Cancelar se queda en Ajustes."""
    _go_to_settings(main_window)
    _company(main_window)._name.setText("Otra Razón Social")
    answer_dialogs.answer("Cancelar")
    main_window.settings.back_requested.emit()
    assert answer_dialogs.titles() == ["Cambios sin guardar"]
    assert set(answer_dialogs.records[0].buttons) == {"Volver sin guardar", "Cancelar"}
    assert main_window.stack.currentWidget() is main_window.settings
    assert main_window.settings_svc.has_unsaved_changes()


def test_ui60_unsaved_change_discard_navigates(main_window, answer_dialogs, db_engine):
    """UI-60: "Volver sin guardar" navega al dashboard y no persiste el cambio."""
    from sqlalchemy import text

    _go_to_settings(main_window)
    _company(main_window)._name.setText("Otra Razón Social")
    answer_dialogs.answer("Volver sin guardar")
    main_window.settings.back_requested.emit()
    assert main_window.stack.currentWidget() is main_window.dashboard
    with db_engine.connect() as con:
        names = [r[0] for r in con.execute(text("SELECT name FROM company_profile"))]
    assert "Otra Razón Social" not in names


# ── UI-61 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("key", ["dark", "light"])
def test_ui61_chip_emits_theme_changed_and_switches_tokens(settings_screen, qtbot, key):
    """UI-61: el chip emite ``theme_changed`` y ``theme.current`` cambia."""
    from docpro_frontend import theme

    settings_screen.svc.load_all()
    form = settings_screen.widget.content.appearance_form
    other = "light" if key == "dark" else "dark"
    form.set_theme(other)
    with qtbot.waitSignal(form.theme_changed, timeout=1000) as blocker:
        _click(qtbot, form._chips[key])
    assert blocker.args == [key]
    assert theme.current is (theme._DARK if key == "dark" else theme._LIGHT)
    assert form.get_data() == {"theme": key}


# ── UI-62 ───────────────────────────────────────────────────────────────────

def test_ui62_discard_reverts_previewed_theme(main_window, qtbot, answer_dialogs):
    """UI-62: con el tema guardado en claro, previsualizar oscuro y "Volver sin
    guardar" deja otra vez el tema claro."""
    from docpro_frontend import theme

    _go_to_settings(main_window)
    main_window.settings.content.appearance_form.set_theme("light")
    main_window.settings_svc.save_all()
    _go_to_settings(main_window)
    _click(qtbot, _chip(main_window, "dark"))
    assert theme.current is theme._DARK

    answer_dialogs.answer("Volver sin guardar")
    main_window.settings.back_requested.emit()
    assert main_window.stack.currentWidget() is main_window.dashboard
    assert theme.current is theme._LIGHT


# ── UI-63 ───────────────────────────────────────────────────────────────────

def test_ui63_existing_widgets_restyle_live(main_window, qtbot):
    """UI-63: al cambiar el tema, los widgets ya construidos se re-estilizan en vivo
    (su hoja de estilos cambia sin reconstruirlos)."""
    from PySide6.QtWidgets import QWidget

    _go_to_settings(main_window)
    form = main_window.settings.content.appearance_form
    form.set_theme("light")
    # El editor de cotizaciones ya está construido y no depende de los chips.
    styled = [w for w in main_window.quote_wgt.findChildren(QWidget) if w.styleSheet()]
    assert styled
    before = [w.styleSheet() for w in styled]
    _click(qtbot, form._chips["dark"])
    assert [w.styleSheet() for w in styled] != before


def test_ui63_system_follows_os_dark_mode(monkeypatch):
    """UI-63: ``activate("system")`` usa el esquema de color del SO (oscuro → tokens oscuros)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QStyleHints

    from docpro_frontend import theme

    monkeypatch.setattr(QStyleHints, "colorScheme", lambda self: Qt.ColorScheme.Dark)
    theme.activate("system")
    assert theme.current is theme._DARK


# ── UI-64 ───────────────────────────────────────────────────────────────────

def _badge(screen, key) -> str:
    return screen.widget.sidebar._items[key]._badge.text()


def _card_status(screen, key) -> str:
    return screen.widget.content._cards[key]._pill_text.text()


def test_ui64_groq_validate_emits_key_and_model(settings_screen, qtbot):
    """UI-64: "Validar" emite ``validate_requested(api_key, modelo)``."""
    settings_screen.svc.load_all()
    form = settings_screen.widget.content.groq_form
    form._key_field.set_text("gsk_prueba")
    form._model_combo.setCurrentIndex(form._model_combo.count() - 1)
    model = form._model_combo.currentText()
    with qtbot.waitSignal(form.validate_requested, timeout=1000) as blocker:
        _click(qtbot, form._validate_btn)
    assert blocker.args == ["gsk_prueba", model]


@pytest.mark.parametrize(
    ("error", "badge", "card"),
    [(None, "OK", "Validada"), ("auth", "Error", None)],
    ids=["valida", "invalida"],
)
def test_ui64_groq_tile_and_card_states(settings_screen, qtbot, fake_groq, error, badge, card):
    """UI-64: validar marca tile y card: "OK"/"Validada" si es válida; "Error" y el
    mensaje (recortado) si no."""
    settings_screen.svc.load_all()
    assert _badge(settings_screen, "groq") == "Sin key"
    if error:
        fake_groq.models_error = fake_groq.auth_error()
    form = settings_screen.widget.content.groq_form
    form._key_field.set_text("gsk_prueba")
    _click(qtbot, form._validate_btn)
    assert _badge(settings_screen, "groq") == badge
    status = _card_status(settings_screen, "groq")
    if card:
        assert status == card
    else:
        assert status and status != "Validada" and len(status) <= 20


def test_ui64_gmail_form_states(settings_screen, monkeypatch, enc_dir):
    """UI-64: Gmail: desconectado (botón conectar) → conectado (fila de cuenta, tile
    "Conectado") → error (mensaje visible, tile "Error") → desconectado."""
    import docpro_frontend.services.settings_service as ss

    svc = settings_screen.svc
    form = settings_screen.widget.content.gmail_form
    svc.load_all()
    vis = lambda w: w.isVisibleTo(form)  # noqa: E731
    assert vis(form._connect_btn) and not vis(form._account_row)
    assert _badge(settings_screen, "gmail") == "Desconectado"

    form.set_loading(True)
    assert vis(form._loading_lbl) and not vis(form._connect_btn)

    monkeypatch.setattr(ss, "run_oauth_flow", lambda: {"token": "t", "refresh_token": "r", "email": "yo@gmail.com"})
    form.connect_requested.emit()
    assert vis(form._account_row) and not vis(form._connect_btn) and not vis(form._loading_lbl)
    assert _badge(settings_screen, "gmail") == "Conectado"

    svc._on_gmail_auth_error("access_denied: el usuario canceló")
    assert vis(form._error_lbl) and "access_denied" in form._error_lbl.text()
    assert vis(form._connect_btn)
    assert _badge(settings_screen, "gmail") == "Error"

    form.disconnect_requested.emit()
    assert not vis(form._account_row) and vis(form._connect_btn)
    assert _badge(settings_screen, "gmail") == "Desconectado"
