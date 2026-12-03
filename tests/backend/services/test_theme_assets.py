"""Tema de documento y assets por perfil (v1.0.5/1.0.6): ``theme_service``
(TA-01..03), ``asset_service`` (TA-04) y su uso en los PDF (TA-05). IDs nuevos;
catálogo en ``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest

from tests.factories import make_quote, make_report

PNG = b"\x89PNG\r\n\x1a\nfake"


def _set(session, **values):
    from docpro_backend.repositories.config.settings import SettingRepository

    repo = SettingRepository(session)
    for k, v in values.items():
        repo.set(k.replace("__", "."), v)
    session.commit()


def _assets():
    from docpro_backend.db.profile_context import ProfileContext

    return ProfileContext.get().assets_dir()


# ── TA-01: get_theme / resolve_font_stack ───────────────────────────────────

def test_ta01_get_theme_defaults_and_stored(session):
    """TA-01: sin settings (o vacíos) se usan los valores por defecto; los guardados
    se devuelven, con la familia de fuente resuelta a su pila CSS."""
    from docpro_backend.services.theme_service import DEFAULT_THEME, FONT_STACKS, get_theme

    defaults = {k: DEFAULT_THEME[k] for k in ("primary", "accent", "text", "font_family")}
    assert get_theme(session) == defaults
    _set(session, theme__primary="", theme__font_family="")
    assert get_theme(session) == defaults
    _set(session, theme__primary="#B45309", theme__accent="#FEF3C7", theme__text="#222222",
         theme__font_family="Georgia")
    assert get_theme(session) == {"primary": "#B45309", "accent": "#FEF3C7", "text": "#222222",
                                  "font_family": FONT_STACKS["Georgia"]}


@pytest.mark.parametrize(
    ("name", "expected"),
    [("Verdana", "Verdana, Geneva, 'DejaVu Sans', sans-serif"), ("Comic Sans", "Comic Sans"),
     ("", "Arial, Helvetica, 'DejaVu Sans', sans-serif")],
)
def test_ta01_resolve_font_stack(name, expected):
    """TA-01: familia conocida → pila con respaldos; desconocida → tal cual; vacía → Arial."""
    from docpro_backend.services.theme_service import resolve_font_stack

    assert resolve_font_stack(name) == expected


# ── TA-02: @font-face en Windows ────────────────────────────────────────────

def test_ta02_font_face_css_only_on_windows_and_existing_files(tmp_path, monkeypatch):
    """TA-02: fuera de Windows no genera reglas; en Windows genera una por archivo de
    fuente existente (Helvetica usa los de Arial) y nada para familias desconocidas."""
    from docpro_backend.services import theme_service

    fonts = tmp_path / "Fonts"
    fonts.mkdir()
    (fonts / "arial.ttf").write_bytes(b"ttf")  # falta arialbd.ttf
    monkeypatch.setattr(theme_service, "_WINDOWS_FONTS_DIR", fonts)

    monkeypatch.setattr(theme_service, "sys", SimpleNamespace(platform="linux"))
    assert theme_service.build_font_face_css("Arial, sans-serif") == ""

    monkeypatch.setattr(theme_service, "sys", SimpleNamespace(platform="win32"))
    for stack in ("Arial, Helvetica, sans-serif", "'Helvetica', Arial"):
        css = theme_service.build_font_face_css(stack)
        assert css.count("@font-face") == 1
        assert (fonts / "arial.ttf").resolve().as_uri() in css and "font-weight: normal" in css
    assert theme_service.build_font_face_css("Georgia, serif") == ""  # sin archivos
    assert theme_service.build_font_face_css("Comic Sans") == ""
    assert theme_service.build_font_face_css("") == ""


# ── TA-03: imagen de encabezado ─────────────────────────────────────────────

def test_ta03_header_image_resolution(session, tmp_path, monkeypatch):
    """TA-03: sin setting o con archivo inexistente → None; nombre relativo se busca
    en ``<perfil>/assets``; ruta absoluta (legado) se respeta; ``.jpg`` → image/jpeg."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_backend.services.theme_service import get_header_imagen

    assert get_header_imagen(session) is None
    _set(session, header__imagen="header.png")
    assert get_header_imagen(session) is None
    (_assets() / "header.png").write_bytes(PNG)
    assert get_header_imagen(session) == "data:image/png;base64," + base64.b64encode(PNG).decode()

    legacy = tmp_path / "logo.JPG"
    legacy.write_bytes(b"jpg")
    _set(session, header__imagen=str(legacy))
    assert get_header_imagen(session) == "data:image/jpeg;base64," + base64.b64encode(b"jpg").decode()

    _set(session, header__imagen="header.png")
    monkeypatch.setattr(ProfileContext.get(), "_active_slug", None)
    assert get_header_imagen(session) is None  # sin perfil activo no hay dónde buscar


# ── TA-04: asset_service ────────────────────────────────────────────────────

def test_ta04_asset_service_store_resolve_remove(tmp_path, isolated_env):
    """TA-04: ``store`` copia al ``assets/`` del perfil activo y devuelve solo el
    nombre; ``resolve`` da la ruta si existe; ``remove`` borra; nombres vacíos no
    hacen nada."""
    from docpro_frontend.services import asset_service

    src = tmp_path / "original.png"
    src.write_bytes(PNG)
    assert asset_service.store(src, "firma_imagen.png") == "firma_imagen.png"
    stored = asset_service.resolve("firma_imagen.png")
    assert stored == isolated_env.profile_dir / "assets" / "firma_imagen.png" and stored.read_bytes() == PNG
    assert src.exists()  # copia, no mueve
    assert asset_service.resolve("no_existe.png") is None and asset_service.resolve("") is None
    asset_service.remove("firma_imagen.png")
    asset_service.remove("firma_imagen.png")  # idempotente
    asset_service.remove("")
    assert asset_service.resolve("firma_imagen.png") is None


def test_ta04_assets_are_per_profile(tmp_path):
    """TA-04: los assets de un perfil no se ven desde otro."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_frontend.services import asset_service

    src = tmp_path / "h.png"
    src.write_bytes(PNG)
    asset_service.store(src, "header.png")
    ctx = ProfileContext.get()
    ctx.registry().create_profile("Otro")
    ctx.set_active("otro")
    assert asset_service.resolve("header.png") is None
    ctx.set_active("pruebas")
    assert asset_service.resolve("header.png") is not None


# ── TA-05: el tema llega al PDF ─────────────────────────────────────────────

@pytest.mark.parametrize("kind", ["quote", "report"])
def test_ta05_pdf_uses_profile_theme_and_header(session, db_engine, fake_weasyprint, tmp_path, kind):
    """TA-05: los PDF de cotización e informe usan los colores, la fuente y la
    imagen de encabezado guardados en el perfil."""
    from docpro_frontend.services import quote_service, report_service

    _set(session, theme__primary="#B45309", theme__accent="#FEF3C7", theme__font_family="Georgia",
         header__imagen="header.png")
    (_assets() / "header.png").write_bytes(PNG)
    doc = make_quote(session, commit=True) if kind == "quote" else make_report(session, commit=True)
    svc = quote_service if kind == "quote" else report_service
    svc._render_pdf_to_path(doc.document_id, tmp_path / "out.pdf")

    html = fake_weasyprint.last_html
    assert "#B45309" in html and "Georgia, 'Times New Roman'" in html
    assert 'src="data:image/png;base64,' + base64.b64encode(PNG).decode() + '"' in html
    if kind == "quote":
        assert "#FEF3C7" in html
