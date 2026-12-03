"""Perfiles (v1.0.6), interfaz: ``ProfileChip`` (PF-12), diálogos de nombre
(PF-13) y cableado en la ventana principal (PF-14). IDs nuevos; catálogo en
``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QDialog

pytestmark = pytest.mark.ui

PROFILES = [{"slug": "uno", "name": "Taller Uno"}, {"slug": "dos", "name": "Taller Dos"}]


def _name_dialog_cls():
    from docpro_frontend.header.dialogs.profile_dialogs import _NameDialog

    return _NameDialog


def _typing(text, accept=True):
    def fn(dlg):
        dlg._input.setText(text)
        return QDialog.DialogCode.Accepted if accept else QDialog.DialogCode.Rejected
    return fn


# ── PF-12: ProfileChip ──────────────────────────────────────────────────────

def test_pf12_chip_label_menu_and_signals(qtbot):
    """PF-12: el chip muestra el perfil activo; el menú lista los perfiles (activo
    marcado y en negrita) más "Nuevo" y "Renombrar"; cada acción emite su señal."""
    from docpro_frontend.header.widgets.profile_chip import ProfileChip

    chip = ProfileChip()
    qtbot.addWidget(chip)
    chip.set_profiles(PROFILES, "dos")
    assert chip.text() == "Taller Dos  ▾"

    actions = [a for a in chip.menu().actions() if not a.isSeparator()]
    assert [a.text() for a in actions] == ["    Taller Uno", "•  Taller Dos", "+  Nuevo perfil…",
                                           "Renombrar perfil actual…"]
    assert actions[1].font().bold() and not actions[0].font().bold()

    with qtbot.waitSignal(chip.switch_requested) as sw:
        actions[0].trigger()
    assert sw.args == ["uno"]
    with qtbot.waitSignal(chip.new_profile_requested):
        actions[2].trigger()
    with qtbot.waitSignal(chip.rename_profile_requested):
        actions[3].trigger()

    chip.set_profiles(PROFILES, "borrado")
    assert chip.text() == "Perfil  ▾"
    assert len([a for a in chip.menu().actions() if not a.isSeparator()]) == 4  # se reconstruye, no se acumula


# ── PF-13: diálogos ─────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("handler", "expected"),
    [(_typing("  Taller Norte  "), "Taller Norte"), (_typing("   "), None), (_typing("X", accept=False), None)],
    ids=["acepta-y-recorta", "en-blanco", "cancelar"],
)
def test_pf13_prompt_new_profile(answer_dialogs, handler, expected):
    """PF-13: "Nuevo perfil" devuelve el nombre recortado; en blanco o cancelar → None."""
    from docpro_frontend.header.dialogs.profile_dialogs import prompt_new_profile

    answer_dialogs.handle(_name_dialog_cls(), handler)
    assert prompt_new_profile(None) == expected
    assert answer_dialogs.records[-1].title == "Nuevo perfil"


@pytest.mark.parametrize(
    ("typed", "expected"),
    [("Nuevo", "Nuevo"), ("Actual", None), ("  Actual ", None), ("", None)],
    ids=["cambia", "mismo-nombre", "mismo-con-espacios", "vacio"],
)
def test_pf13_prompt_rename_profile(answer_dialogs, typed, expected):
    """PF-13: "Renombrar" parte con el nombre actual; el mismo nombre o vacío → None."""
    from docpro_frontend.header.dialogs.profile_dialogs import prompt_rename_profile

    seen = {}

    def fn(dlg):
        seen["initial"] = dlg._input.text()
        return _typing(typed)(dlg)

    answer_dialogs.handle(_name_dialog_cls(), fn)
    assert prompt_rename_profile(None, "Actual") == expected
    assert seen["initial"] == "Actual"


# ── PF-14: ventana principal ────────────────────────────────────────────────

def _company_name(ui):
    return ui.settings.content.company_form.get_data()["name"]


def test_pf14_switch_profile_reloads_window(main_window, isolated_env):
    """PF-14: cambiar de perfil desde el chip actualiza título y chip, recarga
    Ajustes con los datos del perfil nuevo y vuelve al dashboard."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_backend.db.session import SessionLocal
    from docpro_backend.repositories.config.company_profile import CompanyProfileRepository

    ui = main_window
    s = SessionLocal()
    CompanyProfileRepository(s).save(name="Empresa de Pruebas")
    s.commit()
    s.close()
    ui.settings_svc.load_all()
    assert _company_name(ui) == "Empresa de Pruebas"
    assert ui.window.windowTitle() == "DocPro — Pruebas"

    ProfileContext.get().registry().create_profile("Segundo")
    ui.stack.setCurrentWidget(ui.settings)
    ui.dashboard.switch_profile_requested.emit("segundo")

    assert ui.window.windowTitle() == "DocPro — Segundo"
    assert ui.dashboard.profile_chip.text() == "Segundo  ▾"
    assert _company_name(ui) == ""
    assert ui.stack.currentWidget() is ui.dashboard
    assert (isolated_env.data_dir / "profiles" / "segundo" / "docpro.db").exists()


def test_pf14_new_and_rename_profile_from_menu(main_window, answer_dialogs):
    """PF-14: "Nuevo perfil" crea y activa; "Renombrar" cambia el título al instante."""
    ui = main_window
    answer_dialogs.handle(_name_dialog_cls(), _typing("Taller Norte"))
    ui.dashboard.new_profile_requested.emit()
    assert ui.window.windowTitle() == "DocPro — Taller Norte"
    labels = [a.text().strip() for a in ui.dashboard.profile_chip.menu().actions() if not a.isSeparator()]
    assert labels[:2] == ["Pruebas", "•  Taller Norte"]

    answer_dialogs._handlers.clear()
    answer_dialogs.handle(_name_dialog_cls(), _typing("Taller Norte SpA"))
    ui.dashboard.rename_profile_requested.emit()
    assert ui.window.windowTitle() == "DocPro — Taller Norte SpA"
    assert ui.dashboard.profile_chip.text() == "Taller Norte SpA  ▾"


def test_pf14_switch_failure_shows_error_and_stays(main_window, answer_dialogs, monkeypatch):
    """PF-14: si el cambio falla se muestra un aviso y el perfil no cambia."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_frontend.services import profile_service

    ProfileContext.get().registry().create_profile("Segundo")

    def boom(slug):
        raise profile_service.ProfileServiceError("disco lleno")

    monkeypatch.setattr(profile_service, "switch_to", boom)
    main_window.dashboard.switch_profile_requested.emit("segundo")
    rec = answer_dialogs.records[-1]
    assert rec.title == "Perfil" and "No se pudo cambiar de perfil: disco lleno" in rec.text
    assert main_window.window.windowTitle() == "DocPro — Pruebas"
