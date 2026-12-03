"""Tema de documento en Ajustes (v1.0.3+): ``ThemeForm`` (TA-06) y su guardado,
detección de cambios y vista previa (TA-07). IDs nuevos; catálogo en
``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

import base64

import pytest
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QDialog

pytestmark = pytest.mark.ui

PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


@pytest.fixture
def form(qtbot, isolated_env):
    from docpro_frontend.settings.views.theme_form import ThemeForm

    f = ThemeForm()
    qtbot.addWidget(f)
    return f


def _pick(color):
    def fn(dlg):
        dlg.setCurrentColor(QColor(color))
        dlg.done(QDialog.DialogCode.Accepted)
        return QDialog.DialogCode.Accepted
    return fn


# ── TA-06: ThemeForm ────────────────────────────────────────────────────────

def test_ta06_defaults_roundtrip_and_unknown_font(form):
    """TA-06: valores por defecto; ``set_data`` → ``get_data`` ida y vuelta; colores
    vacíos → por defecto; fuente desconocida → la primera (Arial)."""
    from docpro_frontend.settings.views.theme_form import DEFAULTS

    assert form.get_data() == DEFAULTS
    data = {"primary": "#B45309", "accent": "#FEF3C7", "text": "#222222", "font_family": "Georgia",
            "header_imagen": ""}
    form.set_data(**data)
    assert form.get_data() == data
    assert form._primary_btn.text() == "#B45309"
    form.set_data(primary="", font_family="Comic Sans")
    assert form.get_data()["primary"] == DEFAULTS["primary"] and form.get_data()["font_family"] == "Arial"


@pytest.mark.parametrize(("bg", "fg"), [("#111111", "#FFFFFF"), ("#FFFFFF", "#111111"), ("#B45309", "#FFFFFF"),
                                        ("#FEF3C7", "#111111")])
def test_ta06_readable_text_color(bg, fg):
    """TA-06: el texto del botón de color es blanco o negro según la luminancia."""
    from docpro_frontend.settings.views.theme_form import _readable_text_color

    assert _readable_text_color(bg) == fg


def test_ta06_pick_color(form, answer_dialogs, qtbot):
    """TA-06: elegir un color lo aplica y emite ``theme_changed``; cancelar no cambia nada."""
    answer_dialogs.handle(QColorDialog, _pick("#123456"))
    with qtbot.waitSignal(form.theme_changed):
        form._accent_btn.click()
    assert form.get_data()["accent"] == "#123456"

    answer_dialogs._handlers.clear()
    answer_dialogs.handle(QColorDialog, lambda d: QDialog.DialogCode.Rejected)
    with qtbot.assertNotEmitted(form.theme_changed):
        form._accent_btn.click()
    assert form.get_data()["accent"] == "#123456"


def test_ta06_upload_and_remove_header(form, answer_dialogs, qtbot, tmp_path, isolated_env):
    """TA-06: subir imagen la copia como ``assets/header.png`` del perfil, muestra la
    miniatura y emite ``theme_changed``; quitarla borra el archivo; cancelar no cambia."""
    src = tmp_path / "logo empresa.png"
    src.write_bytes(PNG_1PX)
    stored = isolated_env.profile_dir / "assets" / "header.png"

    form._btn_hdr_upload.click()  # sin respuesta = Cancelar
    assert form.get_data()["header_imagen"] == "" and not stored.exists()

    answer_dialogs.answer_file(str(src))
    with qtbot.waitSignal(form.theme_changed):
        form._btn_hdr_upload.click()
    assert form.get_data()["header_imagen"] == "header.png"
    assert stored.read_bytes() == PNG_1PX
    assert not form._hdr_thumbnail.pixmap().isNull() and form._btn_hdr_remove.isVisibleTo(form)

    with qtbot.waitSignal(form.theme_changed):
        form._btn_hdr_remove.click()
    assert form.get_data()["header_imagen"] == "" and not stored.exists()
    assert form._hdr_thumbnail.text() == "Sin imagen" and not form._btn_hdr_remove.isVisibleTo(form)


def test_ta06_set_data_with_missing_header_file(form):
    """TA-06: un ``header_imagen`` guardado cuyo archivo ya no existe se muestra como
    "Sin imagen" y ``get_data`` lo devuelve vacío."""
    form.set_data(header_imagen="header.png")
    assert form.get_data()["header_imagen"] == "" and form._hdr_thumbnail.text() == "Sin imagen"


# ── TA-07: guardado, cambios sin guardar y vista previa ─────────────────────

def test_ta07_theme_is_deferred_save_with_dirty_detection(settings_screen, session):
    """TA-07: cambiar el tema marca cambios sin guardar; no se persiste hasta
    "Guardar"; tras guardar queda limpio y los settings ``theme.*`` guardados."""
    from docpro_backend.repositories.config.settings import SettingRepository

    screen = settings_screen
    screen.svc.load_all()
    form = screen.widget.content.template_page.form
    assert not screen.svc.has_unsaved_changes()

    form.set_data(primary="#B45309", accent="#FEF3C7", text="#222222", font_family="Verdana")
    assert screen.svc.has_unsaved_changes()
    session.expire_all()
    assert SettingRepository(session).get_or_none("theme.primary") in (None, "")

    screen.svc.save_all()
    assert not screen.svc.has_unsaved_changes()
    session.expire_all()
    repo = SettingRepository(session)
    assert [repo.get_or_none(f"theme.{k}") for k in ("primary", "accent", "text", "font_family")] == [
        "#B45309", "#FEF3C7", "#222222", "Verdana"]

    screen.svc.load_all()
    assert form.get_data()["font_family"] == "Verdana"


def test_ta07_preview_renders_with_current_theme(qtbot, isolated_env, fake_weasyprint):
    """TA-07: tras un cambio en el formulario, la vista previa (con debounce) renderiza
    una cotización de ejemplo con el tema y el encabezado actuales."""
    from docpro_frontend.services import asset_service
    from docpro_frontend.settings.views.template_page import TemplatePage

    page = TemplatePage()
    qtbot.addWidget(page)
    (asset_service.assets_dir() / "header.png").write_bytes(PNG_1PX)
    page.form.set_data(primary="#0F766E", font_family="Georgia", header_imagen="header.png")
    page.form.theme_changed.emit()
    assert fake_weasyprint.calls == []  # todavía en debounce
    qtbot.waitUntil(lambda: len(fake_weasyprint.calls) == 1, timeout=3000)
    html = fake_weasyprint.last_html
    assert "#0F766E" in html and "Georgia, 'Times New Roman'" in html
    assert "data:image/png;base64," + base64.b64encode(PNG_1PX).decode() in html
    assert page._preview._tmp_pdf.is_relative_to(isolated_env.tmp)
