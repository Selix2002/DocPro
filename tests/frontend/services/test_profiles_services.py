"""Perfiles (v1.0.6), servicios: migración inicial y arranque (PF-08, PF-09) y
``profile_service`` (PF-10, PF-11). IDs nuevos; catálogo en ``tests/IDS_NUEVOS.md``.

``profile_bootstrap`` MUEVE archivos desde ``~/.docpro`` y desde la BD legada: cada
test redirige ambas rutas a ``tmp_path`` y lo verifica antes de llamar."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import text


@pytest.fixture
def fresh_install(tmp_path, monkeypatch):
    """Instalación sin ``profiles.json``: raíz de datos, BD legada y ``~/.docpro``
    falsos, todo bajo ``tmp_path``; ``ProfileContext`` sin inicializar."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_frontend.services import profile_bootstrap

    root = tmp_path / "fresh"
    data_dir, legacy_db, legacy_secrets = root / "data", root / "legacy" / "docpro.db", root / "home" / ".docpro"
    legacy_secrets.mkdir(parents=True)
    monkeypatch.setenv("DOCPRO_DATA_DIR", str(data_dir))
    monkeypatch.setenv("DOCPRO_DB_PATH", str(legacy_db))
    monkeypatch.setattr(profile_bootstrap, "_LEGACY_SECRETS_DIR", legacy_secrets)
    monkeypatch.setattr(ProfileContext, "_instance", None)

    from docpro_backend.db.engine import legacy_db_path

    assert legacy_db_path().is_relative_to(tmp_path)
    assert profile_bootstrap._LEGACY_SECRETS_DIR.is_relative_to(tmp_path)
    return type("Fresh", (), {"data_dir": data_dir, "legacy_db": legacy_db, "secrets": legacy_secrets})


def _legacy_db(path: Path, company: str | None, firma: str | None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE company_profile (id INTEGER PRIMARY KEY, name TEXT)")
    con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    if company is not None:
        con.execute("INSERT INTO company_profile (name) VALUES (?)", (company,))
    if firma is not None:
        con.execute("INSERT INTO settings VALUES ('firma.imagen', ?)", (firma,))
    con.commit()
    con.close()


# ── PF-08: migración inicial ────────────────────────────────────────────────

def test_pf08_initial_migration_moves_legacy_install(fresh_install):
    """PF-08: primera ejecución con instalación previa → perfil con el nombre de la
    empresa; BD, secretos y firma se mueven al perfil; ``firma.imagen`` queda como
    nombre de archivo."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_frontend.services.profile_bootstrap import bootstrap_profiles

    old_firma = fresh_install.secrets / "firma_imagen.png"
    _legacy_db(fresh_install.legacy_db, "Servicios Ñandú SpA", str(old_firma))
    for name in ("secret.key", "groq_key.enc", "gmail_token.enc"):
        (fresh_install.secrets / name).write_bytes(name.encode())
    old_firma.write_bytes(b"png")

    bootstrap_profiles()

    ctx = ProfileContext.get()
    assert (ctx.active_slug(), ctx.active_name()) == ("servicios-nandu-spa", "Servicios Ñandú SpA")
    dest = ctx.profile_dir()
    assert dest == fresh_install.data_dir / "profiles" / "servicios-nandu-spa"
    assert not fresh_install.legacy_db.exists() and (dest / "docpro.db").exists()
    for name in ("secret.key", "groq_key.enc", "gmail_token.enc"):
        assert (dest / name).read_bytes() == name.encode() and not (fresh_install.secrets / name).exists()
    assert (dest / "assets" / "firma_imagen.png").read_bytes() == b"png" and not old_firma.exists()
    con = sqlite3.connect(dest / "docpro.db")
    assert con.execute("SELECT value FROM settings WHERE key = 'firma.imagen'").fetchone() == ("firma_imagen.png",)
    con.close()


def test_pf08_no_legacy_creates_principal_and_is_idempotent(fresh_install, monkeypatch):
    """PF-08: sin instalación previa se crea "Principal"; un segundo arranque solo
    activa (no crea otro perfil)."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_frontend.services.profile_bootstrap import bootstrap_profiles

    bootstrap_profiles()
    assert ProfileContext.get().active_name() == "Principal"
    monkeypatch.setattr(ProfileContext, "_instance", None)
    bootstrap_profiles()
    profiles = json.loads((fresh_install.data_dir / "profiles.json").read_text(encoding="utf-8"))["profiles"]
    assert [p["name"] for p in profiles] == ["Principal"]
    assert ProfileContext.get().active_slug() == "principal"


def test_pf08_corrupt_active_slug_is_reseeded(fresh_install):
    """PF-08: si el slug activo no está en la lista, se activa el primer perfil."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_backend.db.profile_registry import ProfileRegistry
    from docpro_frontend.services.profile_bootstrap import bootstrap_profiles

    reg = ProfileRegistry(fresh_install.data_dir)
    reg.create_profile("Primero")
    reg.create_profile("Segundo")
    data = json.loads((fresh_install.data_dir / "profiles.json").read_text(encoding="utf-8"))
    data["active"] = "borrado"
    (fresh_install.data_dir / "profiles.json").write_text(json.dumps(data), encoding="utf-8")

    bootstrap_profiles()
    assert ProfileContext.get().active_slug() == "primero"
    assert reg.get_active_slug() == "primero"


# ── PF-09: no pisa datos existentes ─────────────────────────────────────────

def test_pf09_safe_move_keeps_legacy_when_destination_exists(tmp_path):
    """PF-09: si el destino ya existe, el archivo legado se conserva (no se pisa)."""
    from docpro_frontend.services.profile_bootstrap import _safe_move

    src, dst = tmp_path / "a" / "secret.key", tmp_path / "b" / "secret.key"
    src.parent.mkdir()
    dst.parent.mkdir()
    src.write_bytes(b"legado")
    dst.write_bytes(b"nuevo")
    _safe_move(src, dst)
    assert src.read_bytes() == b"legado" and dst.read_bytes() == b"nuevo"


def test_pf09_unreadable_legacy_db_falls_back_to_principal(fresh_install):
    """PF-09: una BD legada sin ``company_profile`` (o ilegible) no rompe el
    arranque: el perfil se llama "Principal" y la BD igual se mueve."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_frontend.services.profile_bootstrap import bootstrap_profiles

    fresh_install.legacy_db.parent.mkdir(parents=True, exist_ok=True)
    sqlite3.connect(fresh_install.legacy_db).close()
    bootstrap_profiles()
    assert ProfileContext.get().active_name() == "Principal"
    assert (ProfileContext.get().profile_dir() / "docpro.db").exists()


# ── PF-10 / PF-11: profile_service ──────────────────────────────────────────

def _client_names():
    from docpro_backend.db.session import SessionLocal

    s = SessionLocal()
    try:
        return [r[0] for r in s.execute(text("SELECT name FROM clients ORDER BY name"))]
    finally:
        s.close()


def test_pf10_create_and_activate_migrates_and_isolates_data(db_engine, isolated_env):
    """PF-10: crear un perfil lo activa, migra su BD vacía y aísla los datos; al
    volver al primero sus datos siguen ahí."""
    from docpro_backend.db.engine import get_engine
    from docpro_backend.db.session import SessionLocal
    from docpro_frontend.services import profile_service
    from tests.factories import make_client

    s = SessionLocal()
    make_client(s, name="Cliente del perfil Pruebas", commit=True)
    s.close()

    entry = profile_service.create_and_activate("  Taller Norte  ")
    assert entry["name"] == "Taller Norte" and profile_service.active_slug() == "taller-norte"
    assert profile_service.active_name() == "Taller Norte"
    new_db = isolated_env.data_dir / "profiles" / "taller-norte" / "docpro.db"
    assert Path(get_engine().url.database) == new_db and new_db.exists()
    assert _client_names() == []

    profile_service.switch_to("pruebas")
    assert _client_names() == ["Cliente del perfil Pruebas"]
    assert {p["slug"] for p in profile_service.list_profiles()} == {"pruebas", "taller-norte"}
    get_engine().dispose()


def test_pf11_guards(db_engine, monkeypatch):
    """PF-11: nombre vacío → ``ProfileServiceError``; cambiar al perfil activo no hace
    nada (no migra); slug inexistente → error; renombrar vacío → error."""
    from docpro_frontend.services import profile_service

    with pytest.raises(profile_service.ProfileServiceError):
        profile_service.create_and_activate("   ")
    called = []
    monkeypatch.setattr(profile_service, "run_migrations", lambda: called.append(1))
    profile_service.switch_to("pruebas")
    assert called == []
    with pytest.raises(profile_service.ProfileServiceError):
        profile_service.switch_to("no-existe")
    with pytest.raises(profile_service.ProfileServiceError):
        profile_service.rename("pruebas", "  ")
    profile_service.rename("pruebas", "Pruebas 2")
    assert profile_service.active_name() == "Pruebas 2"
