"""Ajustes, cifrado y backup (FS-40, FS-41, FS-42, FS-45, FS-50 a FS-53).

FS-43 y FS-44 (numeración) están en ``tests/frontend/ui/test_numbering_ui.py``.
Todo corre sobre el HOME aislado: ``EncryptionService()`` escribe en el
``~/.docpro`` temporal de ``isolated_env``.
"""
from __future__ import annotations

import hashlib
import sqlite3

import pytest
from sqlalchemy import text

from tests.factories import make_quote


def _setting(db_engine, key):
    with db_engine.connect() as con:
        return con.execute(text("SELECT value FROM settings WHERE key = :k"), {"k": key}).scalar()


def _sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ── FS-40 ───────────────────────────────────────────────────────────────────

def _touch_company(screen):
    w = screen.widget.content.company_form._name
    old = w.text()
    w.setText(old + " SpA")
    return lambda: w.setText(old)


def _touch_numbering(screen):
    w = screen.quote_row._num_input
    old = w.text()
    w.setText(str(int(old) + 5))
    return lambda: w.setText(old)


def _touch_appearance(screen):
    form = screen.widget.content.appearance_form
    old = form.get_data()["theme"]
    form.set_theme("dark" if old != "dark" else "light")
    return lambda: form.set_theme(old)


def _touch_groq(screen):
    combo = screen.widget.content.groq_form._model_combo
    old = combo.currentIndex()
    combo.setCurrentIndex((old + 1) % combo.count())
    return lambda: combo.setCurrentIndex(old)


@pytest.mark.parametrize(
    "touch", [_touch_company, _touch_numbering, _touch_appearance, _touch_groq],
    ids=["perfil", "numeracion", "apariencia", "groq"],
)
def test_fs40_dirty_detection_per_form(settings_screen, touch):
    """FS-40: tras ``load_all`` no hay cambios; tocar cada formulario diferido → True;
    revertir el cambio → False."""
    svc = settings_screen.svc
    svc.load_all()
    assert svc.has_unsaved_changes() is False

    revert = touch(settings_screen)
    assert svc.has_unsaved_changes() is True
    revert()
    assert svc.has_unsaved_changes() is False


# ── FS-41 ───────────────────────────────────────────────────────────────────

def test_fs41_save_all_persists_everything(settings_screen, db_engine, isolated_env, tmp_path, answer_dialogs):
    """FS-41: ``save_all`` persiste perfil, ``firma.*``, prefijos, contadores, tema y
    ``groq_model``; la API key queda cifrada (no en texto plano) en ~/.docpro."""
    from PySide6.QtGui import QColor, QImage

    from docpro_frontend.services.encryption_service import EncryptionService

    svc, forms = settings_screen.svc, settings_screen.widget.content
    svc.load_all()

    company = forms.company_form
    company._name.setText("Servicios Técnicos Ñandú SpA")
    company._city.setText("Punta Arenas")
    company._phone.setText("+56 61 222 0000")
    company._email.setText("contacto@nandu.cl")
    company._firma_nombre.setText("María Pérez")
    company._firma_cargo.setText("Jefa de Mantención")
    img = QImage(20, 10, QImage.Format.Format_RGB32)
    img.fill(QColor("red"))
    src = tmp_path / "firma.png"
    img.save(str(src))
    answer_dialogs.answer_file(src)
    company._on_upload_imagen()

    settings_screen.quote_row._prefix_input.setText("CT-")
    settings_screen.quote_row._num_input.setText("40")
    settings_screen.report_row._prefix_input.setText("INF-")
    settings_screen.report_row._num_input.setText("7")
    forms.appearance_form.set_theme("dark")
    combo = forms.groq_form._model_combo
    combo.setCurrentIndex(combo.count() - 1)
    model = combo.currentText()
    forms.groq_form._key_field.set_text("gsk_secretoDePrueba123")

    svc.save_all()

    with db_engine.connect() as con:
        profile = con.execute(text("SELECT name, city, phone, email FROM company_profile")).one()
    assert profile == ("Servicios Técnicos Ñandú SpA", "Punta Arenas", "+56 61 222 0000", "contacto@nandu.cl")
    assert _setting(db_engine, "firma.nombre") == "María Pérez"
    assert _setting(db_engine, "firma.cargo") == "Jefa de Mantención"
    firma = _setting(db_engine, "firma.imagen")
    # v1.0.6: se guarda solo el nombre del archivo; vive en <perfil>/assets.
    from docpro_frontend.services import asset_service

    assert firma == "firma_imagen.png"
    stored = asset_service.resolve(firma)
    assert stored is not None and stored.is_relative_to(isolated_env.profile_dir)
    assert (_setting(db_engine, "quote_prefix"), _setting(db_engine, "quote_number")) == ("CT-", "40")
    assert (_setting(db_engine, "report_prefix"), _setting(db_engine, "report_number")) == ("INF-", "7")
    assert _setting(db_engine, "theme") == "dark"
    assert _setting(db_engine, "groq_model") == model

    enc_files = list(isolated_env.docpro_dir.glob("*.enc"))
    assert enc_files
    for f in enc_files:
        assert b"gsk_secretoDePrueba123" not in f.read_bytes()
    assert EncryptionService(secrets_dir=isolated_env.docpro_dir).load_groq_key() == "gsk_secretoDePrueba123"
    assert svc.has_unsaved_changes() is False


# ── FS-42 ───────────────────────────────────────────────────────────────────

def test_fs42_gmail_connect_disconnect_does_not_dirty(settings_screen, monkeypatch, enc_dir):
    """FS-42: conectar y desconectar Gmail se aplica al momento y no marca cambios."""
    import docpro_frontend.services.settings_service as ss

    monkeypatch.setattr(ss, "run_oauth_flow", lambda: {"token": "t", "refresh_token": "r", "email": "yo@gmail.com"})
    svc = settings_screen.svc
    svc.load_all()

    svc._on_gmail_connect()
    assert enc_dir.load_gmail_token()["email"] == "yo@gmail.com"
    assert svc.has_unsaved_changes() is False

    svc._on_gmail_disconnect()
    assert enc_dir.load_gmail_token() is None
    assert svc.has_unsaved_changes() is False


def test_fs42_backup_export_does_not_dirty(settings_screen, tmp_path, answer_dialogs, db_engine):
    """FS-42: exportar un backup es inmediato (registra last_backup) y no marca cambios."""
    svc = settings_screen.svc
    svc.load_all()
    answer_dialogs.answer_file(tmp_path / "copia.db")
    svc._on_backup_export()
    assert (tmp_path / "copia.db").exists()
    assert _setting(db_engine, "last_backup")
    assert svc.has_unsaved_changes() is False


# ── FS-45 ───────────────────────────────────────────────────────────────────

def _old_backup(db_at_revision, prefix="BK-"):
    path = db_at_revision("e5f6a7b8c9d0")
    con = sqlite3.connect(path)
    con.execute("INSERT INTO settings (key, value) VALUES ('quote_prefix', ?)", (prefix,))
    con.commit()
    con.close()
    return path


def test_fs45_restore_reloads_settings_from_backup(settings_screen, db_at_revision, answer_dialogs):
    """FS-45: restaurar → ``engine.dispose()`` + ``load_all``: los ajustes del backup
    aparecen en pantalla."""
    backup = db_at_revision("head")
    con = sqlite3.connect(backup)
    con.execute("INSERT INTO settings (key, value) VALUES ('quote_prefix', 'BK-')")
    con.commit()
    con.close()
    svc = settings_screen.svc
    svc.load_all()

    answer_dialogs.answer_file(backup).answer(answer_dialogs.ACCEPT)
    svc._on_backup_restore()
    assert settings_screen.quote_row.get_prefix() == "BK-"
    assert svc.has_unsaved_changes() is False


def test_fs45_restore_migrates_old_backup(settings_screen, db_at_revision, answer_dialogs, isolated_env, db_engine):
    """FS-45: un backup de una revisión antigua queda migrado a head tras restaurar,
    y la app puede seguir usándolo (p. ej. leer cotizaciones con show_iva)."""
    from tests.conftest import alembic_head, current_revision

    backup = _old_backup(db_at_revision)
    svc = settings_screen.svc
    svc.load_all()
    answer_dialogs.answer_file(backup).answer(answer_dialogs.ACCEPT)
    svc._on_backup_restore()

    assert current_revision(isolated_env.db_path) == alembic_head()
    with db_engine.connect() as con:
        con.execute(text("SELECT show_iva FROM quotes")).all()


# ── FS-50 / FS-51 ───────────────────────────────────────────────────────────

def test_fs50_key_generated_once_and_reused(tmp_path):
    """FS-50: genera ``secret.key`` si no existe y reutiliza el existente."""
    from docpro_frontend.services.encryption_service import EncryptionService

    base = tmp_path / "docpro"
    EncryptionService(secrets_dir=base)
    key = (base / "secret.key").read_bytes()
    EncryptionService(secrets_dir=base).save_groq_key("gsk_abc")
    assert (base / "secret.key").read_bytes() == key
    assert EncryptionService(secrets_dir=base).load_groq_key() == "gsk_abc"


def test_fs50_roundtrip_without_plaintext(enc_dir, isolated_env):
    """FS-50: roundtrip de la key de Groq y del token dict; los ``.enc`` no
    contienen texto plano."""
    token = {"token": "ya29.tokenSecreto", "refresh_token": "1//refrescoSecreto", "email": "yo@gmail.com"}
    enc_dir.save_groq_key("gsk_claveMuySecreta")
    enc_dir.save_gmail_token(token)

    assert enc_dir.load_groq_key() == "gsk_claveMuySecreta"
    assert enc_dir.load_gmail_token() == token
    blob = b"".join(f.read_bytes() for f in isolated_env.docpro_dir.glob("*.enc"))
    for secret in (b"gsk_claveMuySecreta", b"ya29.tokenSecreto", b"1//refrescoSecreto", b"yo@gmail.com"):
        assert secret not in blob
    enc_dir.clear_gmail_token()
    assert enc_dir.load_gmail_token() is None


def _with_other_key(base):
    from cryptography.fernet import Fernet

    (base / "secret.key").write_bytes(Fernet.generate_key())


def _with_corrupt_key(base):
    (base / "secret.key").write_bytes(b"esto no es una clave fernet")


@pytest.mark.parametrize("damage", [_with_other_key, _with_corrupt_key], ids=["key-distinta", "key-corrupta"])
def test_fs51_wrong_or_corrupt_key_is_handled(tmp_path, damage):
    """FS-51: con una key distinta o corrupta, leer los secretos no lanza: devuelve
    None (como si no estuvieran configurados)."""
    from docpro_frontend.services.encryption_service import EncryptionService

    base = tmp_path / "docpro"
    enc = EncryptionService(secrets_dir=base)
    enc.save_groq_key("gsk_abc")
    enc.save_gmail_token({"token": "t"})
    damage(base)

    enc2 = EncryptionService(secrets_dir=base)
    assert enc2.load_groq_key() is None
    assert enc2.load_gmail_token() is None


def test_fs51_wrong_key_does_not_break_load_all(settings_screen, enc_dir, isolated_env):
    """FS-51: con una key distinta, ``SettingsService.load_all`` no rompe; Groq y Gmail
    aparecen como no configurados."""
    enc_dir.save_groq_key("gsk_abc")
    enc_dir.save_gmail_token({"token": "t", "email": "yo@gmail.com"})
    _with_other_key(isolated_env.docpro_dir)

    from docpro_frontend.services.settings_service import SettingsService

    svc = SettingsService(settings_screen.widget)
    svc.load_all()
    assert settings_screen.widget.content.groq_form.get_data()["api_key"] == ""


# ── FS-52 ───────────────────────────────────────────────────────────────────

def test_fs52_export_copies_byte_by_byte(db_engine, isolated_env, tmp_path, answer_dialogs, session):
    """FS-52: exportar copia la BD byte a byte y devuelve un timestamp ISO."""
    from datetime import datetime

    from docpro_frontend.services.backup_service import BackupService

    make_quote(session, commit=True)
    session.close()  # antes del dispose: si no, su conexión queda abierta (ResourceWarning)
    db_engine.dispose()
    dest = tmp_path / "export" / "copia.db"
    dest.parent.mkdir()
    answer_dialogs.answer_file(dest)
    stamp = BackupService().export(isolated_env.db_path)

    assert _sha(dest) == _sha(isolated_env.db_path)
    datetime.fromisoformat(stamp)


def test_fs52_export_cancelled_returns_none(isolated_env, tmp_path, answer_dialogs):
    """FS-52: cancelar el diálogo → None y no se copia nada."""
    from docpro_frontend.services.backup_service import BackupService

    answer_dialogs.answer_file(None)
    assert BackupService().export(isolated_env.db_path) is None
    assert list(tmp_path.glob("*.db")) == []


# ── FS-53 ───────────────────────────────────────────────────────────────────

def test_fs53_restore_rejects_non_sqlite(db_engine, isolated_env, tmp_path, answer_dialogs):
    """FS-53: un archivo que no es SQLite se rechaza y la BD no cambia."""
    from docpro_frontend.services.backup_service import BackupService

    db_engine.dispose()
    before = _sha(isolated_env.db_path)
    fake = tmp_path / "no_es_bd.db"
    fake.write_bytes(b"PK\x03\x04 esto es un zip")
    answer_dialogs.answer_file(fake)

    assert BackupService().restore(isolated_env.db_path) is False
    assert answer_dialogs.titles()[-1] == "Archivo inválido"
    assert _sha(isolated_env.db_path) == before


@pytest.mark.parametrize("step", ["dialogo-archivo", "confirmacion"])
def test_fs53_restore_cancel_leaves_db_untouched(db_engine, db_at_revision, isolated_env, answer_dialogs, step):
    """FS-53: cancelar (en el selector de archivo o en la confirmación) no toca la BD."""
    from docpro_frontend.services.backup_service import BackupService

    db_engine.dispose()
    before = _sha(isolated_env.db_path)
    if step == "dialogo-archivo":
        answer_dialogs.answer_file(None)
    else:
        answer_dialogs.answer_file(db_at_revision("head")).answer(answer_dialogs.REJECT)

    assert BackupService().restore(isolated_env.db_path) is False
    assert _sha(isolated_env.db_path) == before
