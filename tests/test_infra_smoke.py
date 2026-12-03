"""Humo de la infraestructura de tests (Fase 0, sección 3 del plan).

Comprueba que las fixtures de ``conftest.py`` aíslan de verdad el entorno y
que funcionan como el resto de las fases espera.
"""
from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import text

from tests import conftest
from tests.factories import format_rut, make_client, make_quote, make_report, make_rut, rut_dv


# ── guard_real_db ───────────────────────────────────────────────────────────

def test_guard_watches_real_db_and_docpro_dir():
    """INFRA: el guard vigila ``docpro.db``, el respaldo y ``~/.docpro`` reales."""
    guarded = {str(p) for p in conftest.GUARDED_PATHS}
    assert str(conftest.REPO_ROOT / "docpro.db") in guarded
    assert str(conftest.REPO_ROOT / "docpro-backup-20261201.db") in guarded
    assert str(conftest.REAL_DOCPRO_DIR) in guarded
    assert str(conftest.REPO_ROOT / ".docpro") in guarded  # raíz de perfiles (dev)
    # El HOME real no es el HOME aislado del test.
    assert conftest.REAL_HOME != Path.home()


def test_guard_snapshot_detects_write(tmp_path):
    """INFRA: el mecanismo del guard detecta escrituras en un archivo y en un directorio."""
    db = tmp_path / "fake.db"
    sqlite3.connect(db).close()
    folder = tmp_path / "dotdocpro"
    folder.mkdir()
    (folder / "secret.key").write_bytes(b"k")

    before = conftest.snapshot_paths([db, folder])
    assert conftest.diff_snapshots(before, conftest.snapshot_paths([db, folder])) == []

    con = sqlite3.connect(db)
    con.execute("CREATE TABLE t (x)")
    con.commit()
    con.close()
    (folder / "groq_key.enc").write_bytes(b"x")

    changed = conftest.diff_snapshots(before, conftest.snapshot_paths([db, folder]))
    assert str(db) in changed
    assert str(folder / "groq_key.enc") in changed


# ── isolated_env ────────────────────────────────────────────────────────────

def test_isolated_env_redirects_everything(isolated_env, tmp_path):
    """INFRA: HOME, USERPROFILE, APPDATA, DOCPRO_DATA_DIR, DOCPRO_DB_PATH y tempdir
    apuntan a tmp_path, y la BD del perfil activo también."""
    from docpro_backend.db.engine import get_db_path, legacy_db_path
    from docpro_backend.db.profile_context import ProfileContext, default_root_dir

    for var in ("HOME", "USERPROFILE", "APPDATA", "DOCPRO_DATA_DIR", "DOCPRO_DB_PATH"):
        assert Path(os.environ[var]).is_relative_to(tmp_path), var
    assert Path.home() == isolated_env.home
    assert Path(tempfile.gettempdir()) == isolated_env.tmp
    assert get_db_path() == isolated_env.db_path
    assert isolated_env.db_path.is_relative_to(tmp_path)
    assert default_root_dir() == isolated_env.data_dir
    assert legacy_db_path().is_relative_to(tmp_path)
    ctx = ProfileContext.get()
    assert ctx.is_initialized() and ctx.active_name() == "Pruebas"
    assert ctx.secrets_dir() == isolated_env.docpro_dir
    assert os.environ["QT_QPA_PLATFORM"] == "offscreen"


def test_bootstrap_profiles_never_touches_real_data(isolated_env, tmp_path, monkeypatch):
    """INFRA (refactor 3.5 v2): ``bootstrap_profiles()`` con DOCPRO_DATA_DIR y
    DOCPRO_DB_PATH aislados migra la BD "legacy" temporal, no la real."""
    from docpro_backend.db.engine import legacy_db_path
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_frontend.services.profile_bootstrap import bootstrap_profiles

    legacy = legacy_db_path()
    sqlite3.connect(legacy).close()
    data = tmp_path / "otra-raiz"
    monkeypatch.setenv("DOCPRO_DATA_DIR", str(data))
    monkeypatch.setattr(ProfileContext, "_instance", None)
    bootstrap_profiles()

    ctx = ProfileContext.get()
    assert ctx.db_path().is_relative_to(data)
    assert ctx.db_path().is_file() and not legacy.exists()


def test_encryption_default_dir_is_isolated(isolated_env):
    """INFRA: ``EncryptionService()`` usa el directorio de secretos del perfil aislado."""
    from docpro_frontend.services.encryption_service import EncryptionService

    EncryptionService().save_groq_key("gsk_test")
    assert (isolated_env.docpro_dir / "secret.key").is_file()
    assert (isolated_env.docpro_dir / "groq_key.enc").is_file()


def test_enc_dir_roundtrip(enc_dir, isolated_env):
    """INFRA: ``enc_dir`` cifra y descifra en el directorio aislado."""
    enc_dir.save_groq_key("gsk_ñandú")
    assert enc_dir.load_groq_key() == "gsk_ñandú"
    assert b"gsk_" not in (isolated_env.docpro_dir / "groq_key.enc").read_bytes()


# ── db_engine / session ─────────────────────────────────────────────────────

def test_db_engine_is_temp_and_migrated(db_engine, isolated_env):
    """INFRA: la BD del test está en tmp, migrada a head y con FK activadas."""
    from docpro_backend.db.session import SessionLocal

    assert Path(db_engine.url.database) == isolated_env.db_path
    s = SessionLocal()
    try:
        assert s.get_bind() is db_engine
    finally:
        s.close()
    with db_engine.connect() as con:
        rev = con.execute(text("SELECT version_num FROM alembic_version")).scalar()
        fk = con.execute(text("PRAGMA foreign_keys")).scalar()
        tables = {r[0] for r in con.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
    assert rev == conftest.alembic_head()
    assert fk == 1
    assert {"clients", "documents", "quotes", "reports", "report_sections", "fts_documents"} <= tables


def test_get_engine_is_the_test_engine(db_engine):
    """INFRA: ``get_engine()`` y el ``engine`` perezoso del módulo son el engine del test.

    (``docpro_backend.db.engine`` a nivel de paquete es el submódulo, no el Engine:
    el ``__getattr__`` del paquete nunca se ejecuta una vez importado el submódulo.)"""
    import importlib

    from docpro_backend.db.engine import get_engine

    assert get_engine() is db_engine
    assert importlib.import_module("docpro_backend.db.engine").engine is db_engine


def test_session_rolls_back(session, db_engine):
    """INFRA: lo creado con ``session`` (sin commit) no persiste."""
    make_client(session)
    session.rollback()
    with db_engine.connect() as con:
        assert con.execute(text("SELECT COUNT(*) FROM clients")).scalar() == 0


def test_each_test_gets_a_fresh_db_part1(session):
    """INFRA: cada test parte de una copia limpia (parte 1: escribe y hace commit)."""
    make_client(session, commit=True)


def test_each_test_gets_a_fresh_db_part2(db_engine):
    """INFRA: cada test parte de una copia limpia (parte 2: no ve lo anterior)."""
    with db_engine.connect() as con:
        assert con.execute(text("SELECT COUNT(*) FROM clients")).scalar() == 0


def test_db_at_revision(db_at_revision):
    """INFRA: ``db_at_revision`` migra solo hasta la revisión pedida y luego a head."""
    path = db_at_revision("c9e1f04a7b2d")
    assert db_at_revision.current(path) == "c9e1f04a7b2d"
    db_at_revision.upgrade(path)
    assert db_at_revision.current(path) == db_at_revision.head()


# ── factories ───────────────────────────────────────────────────────────────

def test_factory_rut_dv():
    """INFRA: el generador de RUT calcula el DV módulo 11 (incluidos K y 0)."""
    assert format_rut(12345678) == "12.345.678-5"
    assert rut_dv(11111111) == "1"
    assert rut_dv(10000013) == "K"
    assert rut_dv(10000004) == "0"
    assert make_rut() != make_rut()


def test_factories_build_documents(session):
    """INFRA: las factories crean cotizaciones e informes por el camino de estados válido."""
    quote = make_quote(session, status="Aprobado")
    assert quote.status == "Aprobado"
    assert quote.finalized_at and quote.sent_at
    assert len(quote.items) == 2
    assert "Ñandú" in quote.client_name

    report = make_report(session, status="Enviado")
    assert report.status == "Enviado"
    by_id = {s.id: s for s in report.sections}
    children = [s for s in report.sections if s.parent_id is not None]
    assert {by_id[c.parent_id].title for c in children} == {"Diagnóstico"}
    assert any(s.title == "Trabajo efectuado" and s.content_json for s in report.sections)


# ── sync_pool ───────────────────────────────────────────────────────────────

def test_sync_pool_runs_workers_synchronously(sync_pool):
    """INFRA: ``sync_pool`` ejecuta el worker y entrega la señal antes de volver."""
    from docpro_frontend.services import quote_service
    from docpro_frontend.services.worker import Worker

    got = []
    worker = Worker(lambda: 42)
    worker.signals.result.connect(got.append)
    quote_service.QThreadPool.globalInstance().start(worker)
    assert got == [42]
    assert sync_pool.started == [worker]


def test_sync_pool_with_real_service(sync_pool, session, qtbot):
    """INFRA: un servicio real (clientes) carga datos de la BD temporal de forma síncrona."""
    from docpro_frontend.services.clients_service import ClientsService

    make_client(session, name="Ferretería Ñuble", commit=True)
    svc = ClientsService()
    with qtbot.waitSignal(svc.loaded, timeout=1000) as blocker:
        svc.load(search="Ñuble")
    assert "Ferretería Ñuble" in repr(blocker.args)


# ── answer_dialogs ──────────────────────────────────────────────────────────

def test_answer_dialogs_message_box(answer_dialogs):
    """INFRA: ``answer_dialogs`` pulsa el botón pedido por texto."""
    from PySide6.QtWidgets import QMessageBox

    dlg = QMessageBox()
    dlg.setWindowTitle("Finalizar cotización")
    confirm = dlg.addButton("Finalizar", QMessageBox.ButtonRole.AcceptRole)
    dlg.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)

    answer_dialogs.answer("Finalizar")
    dlg.exec()
    assert dlg.clickedButton() is confirm
    assert answer_dialogs.titles() == ["Finalizar cotización"]


def test_answer_dialogs_static_and_files(answer_dialogs, tmp_path):
    """INFRA: estáticos de QMessageBox, QFileDialog y QInputDialog."""
    from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

    SB = QMessageBox.StandardButton
    QMessageBox.critical(None, "Error", "algo falló")  # un solo botón: no consume respuesta
    answer_dialogs.answer("Yes")
    assert QMessageBox.warning(None, "Restaurar", "¿Seguro?", SB.Yes | SB.Cancel, SB.Cancel) == SB.Yes

    target = tmp_path / "backup ñ.db"
    answer_dialogs.answer_file(target)
    assert QFileDialog.getSaveFileName(None, "Exportar", "", "*.db") == (str(target), "")
    assert QFileDialog.getOpenFileName(None, "Abrir", "", "*.db") == ("", "")  # sin respuesta = cancelar

    answer_dialogs.answer_input("COT-0099")
    assert QInputDialog.getText(None, "Editar número", "Número:") == ("COT-0099", True)
    assert [r.kind for r in answer_dialogs.records] == ["critical", "warning", "save", "open", "input"]


def test_answer_dialogs_unexpected_dialog_fails_fast(answer_dialogs):
    """INFRA: un diálogo con opciones sin respuesta encolada falla en vez de colgarse."""
    from PySide6.QtWidgets import QDialog, QMessageBox

    dlg = QMessageBox()
    dlg.addButton("Sí", QMessageBox.ButtonRole.AcceptRole)
    dlg.addButton("No", QMessageBox.ButtonRole.RejectRole)
    with pytest.raises(AssertionError, match="sin respuesta"):
        dlg.exec()
    with pytest.raises(AssertionError, match="QDialog modal inesperado"):
        QDialog().exec()

    answer_dialogs.handle(QDialog, lambda d: QDialog.DialogCode.Accepted)
    assert QDialog().exec() == QDialog.DialogCode.Accepted.value


# ── red, Groq, Gmail, WeasyPrint, openUrl ───────────────────────────────────

def test_offline_patches_every_import(offline):
    """INFRA: ``offline`` parchea ``is_online`` en network, gmail_service y groq_service."""
    from docpro_frontend.services import gmail_service, groq_service, network

    assert not network.is_online()
    assert not gmail_service.is_online()
    assert not groq_service.is_online("api.groq.com")
    assert not gmail_service.GmailService().is_online()


def test_fake_groq(online, fake_groq):
    """INFRA: ``fake_groq`` responde, falla por modelo y construye errores reales del SDK."""
    from docpro_frontend.services.groq_service import GroqService

    fake_groq.replies["llama-3.3-70b-versatile"] = fake_groq.status_error(503)
    text_out, model = GroqService().improve_text("texto", "gsk_x", "llama-3.3-70b-versatile")
    assert (text_out, model) == ("Texto mejorado por IA.", "openai/gpt-oss-120b")
    assert [c["model"] for c in fake_groq.calls] == ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"]

    fake_groq.models_error = fake_groq.auth_error()
    assert GroqService().validate("gsk_x", "m") == (False, "API key inválida")


def test_fake_gmail_and_open_url(fake_gmail, open_url_spy):
    """INFRA: ``fake_gmail`` simula estado y envío; ``openUrl`` nunca abre nada real."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    svc = fake_gmail.service
    assert svc.is_online() and svc.is_connected() and svc.get_credentials() is not None
    fake_gmail.set_connected(False)
    assert not svc.is_connected() and svc.get_credentials() is None
    assert svc.build_mailto("a@b.cl", "Cotización COT-0001").endswith("Cotizaci%C3%B3n%20COT-0001")

    QDesktopServices.openUrl(QUrl("mailto:a@b.cl"))
    open_url_spy.assert_called_once()
    assert fake_gmail.open_url is open_url_spy


def test_fake_weasyprint_writes_valid_pdf(session, fake_weasyprint, tmp_path):
    """INFRA: ``fake_weasyprint`` escribe un PDF válido y guarda el HTML renderizado."""
    import pymupdf

    from docpro_backend.services import pdf_service

    quote = make_quote(session)
    out = tmp_path / "Cotización ñ.pdf"
    pdf_service.render_quote_pdf(quote, None, out)
    assert quote.number in fake_weasyprint.last_html
    doc = pymupdf.open(out)
    try:
        assert doc.page_count == 1
    finally:
        doc.close()


# ── main_window ─────────────────────────────────────────────────────────────

def test_main_window_builds(main_window, sync_pool, qtbot):
    """INFRA (refactor 3.5.3): ``build_window()`` arma la ventana sin hupper, migraciones ni sys.exit."""
    ui = main_window
    assert ui.stack.count() == 4
    assert ui.stack.currentWidget() is ui.dashboard
    assert ui.gmail_svc is ui.quote_svc._gmail_svc
    ui.window.show()
    qtbot.waitExposed(ui.window)
