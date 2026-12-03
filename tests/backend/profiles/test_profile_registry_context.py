"""Perfiles (v1.0.6), capa de datos: ``ProfileRegistry`` (PF-01..05),
``ProfileContext`` (PF-06) y ``default_root_dir`` (PF-07). IDs nuevos, fuera del
plan; catálogo en ``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

import json

import pytest


@pytest.fixture
def registry(tmp_path):
    from docpro_backend.db.profile_registry import ProfileRegistry

    return ProfileRegistry(tmp_path / "root")


# ── PF-01: slugify ──────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("name", "slug"),
    [("Servicios Ñandú SpA", "servicios-nandu-spa"), ("  Él & Ella / Ltda.  ", "el-ella-ltda"),
     ("ÁÉÍÓÚ üñ", "aeiou-un"), ("***", "perfil"), ("", "perfil"), ("Taller 2026", "taller-2026")],
)
def test_pf01_slugify(name, slug):
    """PF-01: ``slugify`` quita tildes y diacríticos, pasa a minúsculas, une con
    guiones y usa ``perfil`` si no queda nada."""
    from docpro_backend.db.profile_registry import ProfileRegistry

    assert ProfileRegistry.slugify(name) == slug


# ── PF-02: crear ────────────────────────────────────────────────────────────

def test_pf02_create_profiles_unique_slugs_and_first_active(registry):
    """PF-02: el primer perfil queda activo; nombres que dan el mismo slug reciben
    ``-2``, ``-3``; se crea la carpeta; un nombre en blanco se llama ``Perfil``."""
    a = registry.create_profile("Taller Sur")
    b = registry.create_profile("Taller  SUR")
    c = registry.create_profile("taller-sur")
    blank = registry.create_profile("   ")
    assert [a["slug"], b["slug"], c["slug"]] == ["taller-sur", "taller-sur-2", "taller-sur-3"]
    assert blank["name"] == "Perfil" and blank["slug"] == "perfil"
    assert registry.get_active_slug() == "taller-sur"
    assert all(registry.profile_dir(p["slug"]).is_dir() for p in (a, b, c, blank))
    assert [p["name"] for p in registry.list_profiles()] == ["Taller Sur", "Taller  SUR", "taller-sur", "Perfil"]


def test_pf02_create_with_set_active(registry):
    """PF-02: ``set_active=True`` cambia el perfil activo; sin él se conserva."""
    registry.create_profile("Uno")
    registry.create_profile("Dos")
    assert registry.get_active_slug() == "uno"
    registry.create_profile("Tres", set_active=True)
    assert registry.get_active_slug() == "tres"


# ── PF-03: renombrar ────────────────────────────────────────────────────────

def test_pf03_rename_keeps_slug(registry):
    """PF-03: renombrar cambia solo el nombre (la carpeta y el slug se conservan);
    nombre vacío o perfil inexistente → ``ProfileRegistryError``."""
    from docpro_backend.db.profile_registry import ProfileRegistryError

    registry.create_profile("Original")
    registry.rename_profile("original", "  Nuevo nombre  ")
    assert registry.get_by_slug("original")["name"] == "Nuevo nombre"
    with pytest.raises(ProfileRegistryError):
        registry.rename_profile("original", "   ")
    with pytest.raises(ProfileRegistryError):
        registry.rename_profile("no-existe", "X")


# ── PF-04: eliminar ─────────────────────────────────────────────────────────

def test_pf04_delete_guards(registry):
    """PF-04: no se puede eliminar el perfil activo ni el último."""
    from docpro_backend.db.profile_registry import ProfileRegistryError

    registry.create_profile("Único")
    with pytest.raises(ProfileRegistryError, match="activo"):
        registry.delete_profile("unico")

    data = json.loads((registry.profile_dir("x").parents[1] / "profiles.json").read_text(encoding="utf-8"))
    data["active"] = "otro"
    (registry.profile_dir("x").parents[1] / "profiles.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ProfileRegistryError, match="último"):
        registry.delete_profile("unico")


@pytest.mark.parametrize("trash", [True, False])
def test_pf04_delete_moves_to_trash_or_removes(registry, trash):
    """PF-04: eliminar un perfil inactivo lo saca del registro y mueve su carpeta a
    ``profiles/_trash`` (o la borra con ``trash=False``)."""
    registry.create_profile("Activo")
    registry.create_profile("Viejo")
    (registry.profile_dir("viejo") / "docpro.db").write_bytes(b"datos")
    registry.delete_profile("viejo", trash=trash)

    assert registry.get_by_slug("viejo") is None
    assert not registry.profile_dir("viejo").exists()
    trashed = list((registry.profile_dir("x").parent / "_trash").glob("viejo-*")) if trash else []
    if trash:
        assert len(trashed) == 1 and (trashed[0] / "docpro.db").read_bytes() == b"datos"
    else:
        assert not (registry.profile_dir("x").parent / "_trash").exists()


# ── PF-05: activo y archivo corrupto ────────────────────────────────────────

def test_pf05_set_active_unknown_and_corrupt_file(registry):
    """PF-05: activar un slug inexistente → error; ``profiles.json`` corrupto →
    ``ProfileRegistryError``; sin activo → error."""
    from docpro_backend.db.profile_registry import ProfileRegistryError

    with pytest.raises(ProfileRegistryError):
        registry.get_active_slug()
    registry.create_profile("Uno")
    with pytest.raises(ProfileRegistryError):
        registry.set_active("no-existe")
    assert registry.get_active_slug() == "uno"

    (registry.profile_dir("x").parents[1] / "profiles.json").write_text("{no es json", encoding="utf-8")
    with pytest.raises(ProfileRegistryError, match="corrupto"):
        registry.list_profiles()


def test_pf05_save_is_atomic_no_tmp_left(registry):
    """PF-05: el guardado escribe en ``.json.tmp`` y reemplaza; no deja el temporal."""
    registry.create_profile("Uno")
    root = registry.profile_dir("x").parents[1]
    assert (root / "profiles.json").exists() and not (root / "profiles.json.tmp").exists()


# ── PF-06: ProfileContext ───────────────────────────────────────────────────

def test_pf06_uninitialized_context_raises(monkeypatch):
    """PF-06: un contexto sin inicializar no da rutas ni nombres (``RuntimeError``)."""
    from docpro_backend.db.profile_context import ProfileContext

    monkeypatch.setattr(ProfileContext, "_instance", None)
    ctx = ProfileContext.get()
    assert not ctx.is_initialized()
    for call in (ctx.active_slug, ctx.active_name, ctx.registry, ctx.db_path,
                 lambda: ctx.set_active("x"), lambda: ctx.rename("x", "y")):
        with pytest.raises(RuntimeError):
            call()


def test_pf06_paths_switch_rename_and_listeners(isolated_env):
    """PF-06: rutas del perfil activo; ``set_active`` y ``rename`` actualizan el
    nombre y avisan a los listeners; un listener que falla no corta a los demás."""
    from docpro_backend.db.profile_context import ProfileContext

    ctx = ProfileContext.get()
    assert ctx.db_path() == isolated_env.profile_dir / "docpro.db"
    assert ctx.secrets_dir() == isolated_env.profile_dir
    assert ctx.assets_dir() == isolated_env.profile_dir / "assets" and ctx.assets_dir().is_dir()

    calls = []

    def broken():
        raise RuntimeError("listener roto")

    ctx.add_listener(broken)
    ctx.add_listener(lambda: calls.append(ctx.active_name()))
    other = ctx.registry().create_profile("Segundo")
    ctx.set_active(other["slug"])
    assert (ctx.active_slug(), ctx.active_name()) == ("segundo", "Segundo")
    assert ctx.registry().get_active_slug() == "segundo"
    ctx.rename("segundo", "Segundo renombrado")
    ctx.rename("pruebas", "Pruebas renombrado")  # inactivo: no cambia el nombre activo
    assert ctx.active_name() == "Segundo renombrado"
    assert calls == ["Segundo", "Segundo renombrado", "Segundo renombrado"]
    with pytest.raises(ValueError):
        ctx.set_active("no-existe")


# ── PF-07: default_root_dir ─────────────────────────────────────────────────

def test_pf07_default_root_dir_honors_override(tmp_path, monkeypatch):
    """PF-07: ``DOCPRO_DATA_DIR`` manda sobre la ruta por defecto y se crea si falta."""
    from docpro_backend.db.profile_context import default_root_dir

    target = tmp_path / "otra" / "raiz"
    monkeypatch.setenv("DOCPRO_DATA_DIR", str(target))
    assert default_root_dir() == target and target.is_dir()
