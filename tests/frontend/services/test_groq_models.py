"""Modelos de Groq: lista de Ajustes, modelo guardado y respaldo silencioso que
queda como elegido. IDs GM-01 a GM-04, catálogo en ``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import text

DATA = Path(__file__).resolve().parents[2] / "data" / "report_import"
SOURCE = (DATA / "ejemplo.md").read_text(encoding="utf-8")
EXPECTED = (DATA / "ejemplo_esperado.json").read_text(encoding="utf-8")


def _stored(db_engine) -> str | None:
    with db_engine.connect() as con:
        return con.execute(text("SELECT value FROM settings WHERE key = 'groq_model'")).scalar()


def _store(db_engine, model: str) -> None:
    with db_engine.begin() as con:
        con.execute(text("INSERT OR REPLACE INTO settings (key, value) VALUES ('groq_model', :m)"),
                    {"m": model})


def test_gm01_load_and_remember_model(db_engine):
    """GM-01: sin setting o con uno antiguo → el por defecto; ``remember_model``
    guarda solo un modelo de la lista y solo si cambia."""
    from docpro_frontend.services.groq_settings import load_model, remember_model

    assert load_model() == "llama-3.3-70b-versatile"
    _store(db_engine, "groq/compound-mini")
    assert load_model() == "llama-3.3-70b-versatile"

    assert remember_model("openai/gpt-oss-120b") is True
    assert _stored(db_engine) == "openai/gpt-oss-120b" and load_model() == "openai/gpt-oss-120b"
    assert remember_model("openai/gpt-oss-120b") is False
    assert remember_model("groq/compound-mini") is False and remember_model(None) is False
    assert _stored(db_engine) == "openai/gpt-oss-120b"


def test_gm02_settings_lists_three_models_and_shows_stored(settings_screen, db_engine):
    """GM-02: Ajustes ofrece exactamente los tres modelos, en orden; muestra el
    guardado (también el que dejó un respaldo) y uno antiguo como el por defecto."""
    combo = settings_screen.widget.content.groq_form._model_combo
    assert [combo.itemText(i) for i in range(combo.count())] == [
        "llama-3.1-8b-instant", "llama-3.3-70b-versatile", "openai/gpt-oss-120b"]

    _store(db_engine, "openai/gpt-oss-120b")
    settings_screen.svc.load_all()
    assert combo.currentText() == "openai/gpt-oss-120b"
    assert not settings_screen.svc.has_unsaved_changes()

    _store(db_engine, "meta-llama/llama-4-scout-17b-16e-instruct")
    settings_screen.svc.load_all()
    assert combo.currentText() == "llama-3.3-70b-versatile"


def test_gm03_import_fallback_is_silent_and_remembered(qtbot, fake_groq, online, sync_pool,
                                                      db_engine, enc_dir):
    """GM-03: al importar, si el modelo elegido no está disponible (404) responde
    otro sin avisar; queda como elegido y la revisión no muestra nota de respaldo."""
    from docpro_frontend.report.views.import_dialog import ImportReportDialog

    enc_dir.save_groq_key("gsk_x")
    _store(db_engine, "llama-3.1-8b-instant")
    fake_groq.replies["llama-3.1-8b-instant"] = fake_groq.status_error(404)
    fake_groq.default_reply = EXPECTED
    current = dict.fromkeys(("client.rut", "client.name", "client.address", "client.email",
                             "client.phone", "issue_date", "trabajo.local", "trabajo.fecha",
                             "trabajo.equipment_type", "trabajo.service"), "")
    dlg = ImportReportDialog(current, 0)
    qtbot.addWidget(dlg)
    dlg.set_text(SOURCE)
    dlg.interpret()

    assert dlg.current_page() == 1
    assert [c["model"] for c in fake_groq.calls] == ["llama-3.1-8b-instant", "llama-3.3-70b-versatile"]
    assert _stored(db_engine) == "llama-3.3-70b-versatile"
    assert "respaldo" not in dlg._warnings.text()
    assert not hasattr(dlg, "_model_note")


def test_gm04_all_models_unavailable_shows_error(qtbot, fake_groq, online, sync_pool,
                                                 db_engine, enc_dir):
    """GM-04: si ningún modelo responde, el diálogo lo dice y el modelo
    guardado no cambia."""
    from docpro_frontend.report.views.import_dialog import ImportReportDialog

    enc_dir.save_groq_key("gsk_x")
    _store(db_engine, "openai/gpt-oss-120b")
    fake_groq.default_reply = fake_groq.status_error(404)
    dlg = ImportReportDialog(dict.fromkeys(("client.rut",), ""), 0)
    qtbot.addWidget(dlg)
    dlg.set_text("Informe breve")
    dlg.interpret()

    assert dlg.current_page() == 0
    assert "Ningún modelo de Groq respondió" in dlg._error.text()
    assert len(fake_groq.calls) == 3
    assert _stored(db_engine) == "openai/gpt-oss-120b"
