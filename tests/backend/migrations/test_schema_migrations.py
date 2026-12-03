"""Cadena Alembic y migraciones de esquema (BM-01..08, BM-11, BM-12).

Cada test parte de ``db_at_revision(rev)`` (BD temporal migrada solo hasta
``rev``), inserta datos con SQL crudo y sigue migrando.
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
from pathlib import Path

import pytest

from tests.conftest import ALEMBIC_SCRIPTS

NOW = "2026-11-30T12:00:00Z"
REVISIONS = [
    "baa89440b9ab", "7f3a9c2d8e1b", "a1b2c3d4e5f6", "c9e1f04a7b2d",
    "d3e4f5a6b7c8", "e5f6a7b8c9d0", "f1a2b3c4d5e6", "b1c2d3e4f5a6",
    "c2d3e4f5a6b7", "d4e5f6a7b8c9", "e6f7a8b9c0d1", "f7a8b9c0d1e2",
]


# ── helpers ──────────────────────────────────────────────────────────────────

def _con(path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def _rows(path, sql, params=()):
    con = _con(path)
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def _norm(sql: str | None) -> str:
    """SQL normalizado: sin diferencias de espacios, comillas ni ``"tabla"``."""
    s = re.sub(r"\s+", " ", sql or "").strip()
    s = s.replace('"', "'")
    return re.sub(r"\s*([(),])\s*", r"\1", s)


def schema_shape(path) -> dict:
    """Forma semántica del esquema: columnas, índices y triggers."""
    con = sqlite3.connect(path)
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "AND name NOT LIKE 'fts_documents_%' ORDER BY name"
        )]
        cols = {
            t: [(r[1], r[2].upper(), r[3], r[5]) for r in con.execute(f"PRAGMA table_info('{t}')")]
            for t in tables
        }
        indexes = sorted(r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
        ))
        triggers = {
            r[0]: _norm(r[1]) for r in con.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'")
        }
        return {"tables": tables, "columns": cols, "indexes": indexes, "triggers": triggers}
    finally:
        con.close()


def _seed_docs(path, *, with_versions=True) -> dict:
    """Cliente + cotización con ítems + informe con secciones padre/hija."""
    con = _con(path)
    try:
        cid = con.execute(
            "INSERT INTO clients (rut, name, created_at) VALUES ('12.345.678-5', 'Comercial Ñandú', ?)", (NOW,)
        ).lastrowid
        q = con.execute(
            "INSERT INTO documents (type, number, status, client_id, created_at, updated_at) "
            "VALUES ('quote', 'COT-0001', 'Enviado', ?, ?, ?)", (cid, NOW, NOW)
        ).lastrowid
        con.execute(
            "INSERT INTO quotes (document_id, issue_date, observations, neto, iva, total) "
            "VALUES (?, '2026-11-30', 'bomba centrífuga', 38990, 7408, 46398)", (q,)
        )
        con.execute(
            "INSERT INTO quote_items (document_id, position, quantity, description, unit_price, subtotal) "
            "VALUES (?, 1, 2, 'Válvula', 15000, 30000), (?, 2, 1, 'Flete', 8990, 8990)", (q, q)
        )
        r = con.execute(
            "INSERT INTO documents (type, number, status, client_id, created_at, updated_at) "
            "VALUES ('report', 'IT-0001', 'Borrador', ?, ?, ?)", (cid, NOW, NOW)
        ).lastrowid
        con.execute("INSERT INTO reports (document_id) VALUES (?)", (r,))
        root = con.execute(
            "INSERT INTO report_sections (document_id, parent_id, title, content, position) "
            "VALUES (?, NULL, 'Diagnóstico', 'turbina', 1)", (r,)
        ).lastrowid
        con.execute(
            "INSERT INTO report_sections (document_id, parent_id, title, content, position) "
            "VALUES (?, ?, 'Mediciones', 'vibración', 1)", (r, root)
        )
        if with_versions:
            con.execute(
                "INSERT INTO document_versions (document_id, version_num, snapshot_json, created_at) "
                "VALUES (?, 1, '{}', ?)", (q, NOW)
            )
        con.commit()
        return {"client": cid, "quote": q, "report": r}
    finally:
        con.close()


def _data_dump(path) -> dict:
    tables = ("clients", "documents", "quotes", "quote_items", "reports", "report_sections", "document_versions")
    con = sqlite3.connect(path)
    try:
        out = {}
        for t in tables:
            cols = [r[1] for r in con.execute(f"PRAGMA table_info('{t}')") if r[1] != "show_iva"]
            out[t] = con.execute(f"SELECT {', '.join(cols)} FROM {t} ORDER BY 1").fetchall()
        return out
    finally:
        con.close()


def _fts(path, query) -> list[int]:
    return [r[0] for r in _rows(path, "SELECT rowid FROM fts_documents WHERE fts_documents MATCH ?", (query,))]


# ── BM-01 ────────────────────────────────────────────────────────────────────

def test_bm01_single_head_and_linear_chain():
    """BM-01: un único head y ``down_revision`` lineal (sin ramas ni merges)."""
    from alembic.script import ScriptDirectory

    script = ScriptDirectory(str(ALEMBIC_SCRIPTS))
    assert script.get_heads() == [REVISIONS[-1]]
    chain = [rev.revision for rev in reversed(list(script.walk_revisions()))]
    assert chain == REVISIONS
    for rev in script.walk_revisions():
        assert not isinstance(rev.down_revision, (tuple, list)), rev.revision


def test_bm01_upgrade_base_to_head_on_empty_db(db_at_revision):
    """BM-01: ``upgrade head`` sobre una BD vacía llega al head con todas las tablas."""
    path = db_at_revision("head")
    assert db_at_revision.current(path) == db_at_revision.head()
    tables = set(schema_shape(path)["tables"])
    assert {
        "company_profile", "clients", "documents", "quotes", "quote_items", "reports",
        "report_sections", "document_versions", "send_log", "settings", "section_templates",
        "fts_documents",
    } <= tables
    assert _rows(path, "PRAGMA integrity_check") == [("ok",)]


# ── BM-02 ────────────────────────────────────────────────────────────────────

def _autogen_diff(db_engine) -> list:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from docpro_backend.schema import Base

    def include(obj, name, type_, reflected, compare_to):
        return not (type_ == "table" and name and name.startswith("fts_documents"))

    with db_engine.connect() as con:
        ctx = MigrationContext.configure(con, opts={"include_object": include, "compare_type": True})
        diff = compare_metadata(ctx, Base.metadata)
        con.close()
    return diff


def _touches_observations_json(entry) -> bool:
    entries = entry if isinstance(entry, list) else [entry]
    return all(isinstance(e, tuple) and len(e) > 3 and e[3] == "observations_json" for e in entries)


def test_bm02_autogenerate_diff_is_empty(db_engine):
    """BM-02: el diff de autogenerate entre los modelos y la BD migrada está vacío
    (se excluye ``fts_documents``; los triggers no los compara Alembic). Los
    server defaults se comparan en BM-08. La columna ``quotes.observations_json``
    se verifica aparte (bug nuevo P)."""
    assert [d for d in _autogen_diff(db_engine) if not _touches_observations_json(d)] == []


def test_bm02_observations_json_type_matches_model(db_engine):
    """BM-02: ``quotes.observations_json`` tiene en la BD el mismo tipo que en el modelo."""
    assert _autogen_diff(db_engine) == []


# ── BM-03 ────────────────────────────────────────────────────────────────────

def test_bm03_second_upgrade_is_noop(db_at_revision):
    """BM-03: ``upgrade head`` dos veces seguidas: la segunda no cambia esquema ni datos."""
    path = db_at_revision("head")
    _seed_docs(path)
    shape, data = schema_shape(path), _data_dump(path)
    raw_sql = _rows(path, "SELECT type, name, sql FROM sqlite_master ORDER BY name")

    db_at_revision.upgrade(path)

    assert db_at_revision.current(path) == db_at_revision.head()
    assert schema_shape(path) == shape
    assert _data_dump(path) == data
    assert _rows(path, "SELECT type, name, sql FROM sqlite_master ORDER BY name") == raw_sql


# ── BM-04 ────────────────────────────────────────────────────────────────────

def test_bm04_literal_current_timestamp_becomes_real_date(db_at_revision):
    """BM-04 (``c9e1f04a7b2d``): documentos con created_at='CURRENT_TIMESTAMP'
    quedan con una fecha real; el resto de filas no cambia."""
    path = db_at_revision("a1b2c3d4e5f6")
    con = _con(path)
    cid = con.execute("INSERT INTO clients (rut, name, created_at) VALUES ('1-9', 'Cliente', ?)", (NOW,)).lastrowid
    bad = con.execute(
        "INSERT INTO documents (type, number, status, client_id, created_at, updated_at) "
        "VALUES ('quote', 'COT-0001', 'Borrador', ?, 'CURRENT_TIMESTAMP', 'CURRENT_TIMESTAMP')", (cid,)
    ).lastrowid
    ok = con.execute(
        "INSERT INTO documents (type, number, status, client_id, created_at, updated_at) "
        "VALUES ('quote', 'COT-0002', 'Finalizado', ?, ?, ?)", (cid, NOW, NOW)
    ).lastrowid
    con.commit()
    con.close()

    db_at_revision.upgrade(path, "c9e1f04a7b2d")

    rows = dict((r[0], r[1:]) for r in _rows(path, "SELECT id, number, status, created_at, updated_at FROM documents"))
    number, status, created, updated = rows[bad]
    assert (number, status) == ("COT-0001", "Borrador")
    assert re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}", created)
    assert re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}", updated)
    assert rows[ok] == ("COT-0002", "Finalizado", NOW, NOW)


# ── BM-05 ────────────────────────────────────────────────────────────────────

def test_bm05_status_check_patch_keeps_rows_indexes_and_triggers(db_at_revision):
    """BM-05 (``d3e4f5a6b7c8``): con documentos, ítems y secciones, el CHECK acepta
    Aprobado/Rechazado y filas, índices y triggers quedan intactos; integrity_check ok."""
    path = db_at_revision("c9e1f04a7b2d")
    ids = _seed_docs(path)
    before_shape, before_data = schema_shape(path), _data_dump(path)

    db_at_revision.upgrade(path, "d3e4f5a6b7c8")

    after = schema_shape(path)
    assert after["indexes"] == before_shape["indexes"]
    assert after["triggers"] == before_shape["triggers"]
    assert after["columns"] == before_shape["columns"]
    assert _data_dump(path) == before_data
    assert _rows(path, "PRAGMA integrity_check") == [("ok",)]

    con = _con(path)
    for status in ("Aprobado", "Rechazado"):
        con.execute("UPDATE documents SET status = ? WHERE id = ?", (status, ids["quote"]))
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE documents SET status = 'Inventado' WHERE id = ?", (ids["quote"],))
    con.rollback()
    con.close()
    # Los triggers siguen funcionando: el índice FTS encuentra la sección del informe.
    assert _fts(path, "turbina") == [ids["report"]]


# ── BM-06 ────────────────────────────────────────────────────────────────────

def test_bm06_fts_rebuilt_with_current_client_name(db_at_revision):
    """BM-06 (``e5f6a7b8c9d0``): el índice FTS se reconstruye con el nombre actual
    del cliente y existe ``fts_clients_au``."""
    path = db_at_revision("d3e4f5a6b7c8")
    ids = _seed_docs(path)
    con = _con(path)
    con.execute("UPDATE clients SET name = 'Industrias Beta' WHERE id = ?", (ids["client"],))
    con.commit()
    con.close()
    assert _fts(path, "beta") == []  # sin trigger en clients: índice desactualizado

    db_at_revision.upgrade(path, "e5f6a7b8c9d0")

    assert sorted(_fts(path, "beta")) == sorted([ids["quote"], ids["report"]])
    assert _fts(path, "ñandu") == []
    assert "fts_clients_au" in schema_shape(path)["triggers"]


# ── BM-07 ────────────────────────────────────────────────────────────────────

def test_bm07_existing_quotes_get_show_iva_1(db_at_revision):
    """BM-07 (``f1a2b3c4d5e6``): las cotizaciones existentes quedan con show_iva=1."""
    path = db_at_revision("e5f6a7b8c9d0")
    ids = _seed_docs(path)
    before = _data_dump(path)

    db_at_revision.upgrade(path, "f1a2b3c4d5e6")

    assert _rows(path, "SELECT document_id, show_iva FROM quotes") == [(ids["quote"], 1)]
    assert _data_dump(path) == before


# ── BM-08 ────────────────────────────────────────────────────────────────────

def test_bm08_documents_defaults_are_real_values(db_at_revision):
    """BM-08: un insert en documents sin status ni created_at/updated_at produce
    'Borrador' (sin comillas) y fechas reales."""
    path = db_at_revision("head")
    con = _con(path)
    try:
        cid = con.execute("INSERT INTO clients (rut, name, created_at) VALUES ('1-9', 'Cliente', ?)",
                          (NOW,)).lastrowid
        con.execute("INSERT INTO documents (type, number, client_id) VALUES ('quote', 'COT-0001', ?)", (cid,))
        status, created, updated = con.execute("SELECT status, created_at, updated_at FROM documents").fetchone()
    finally:
        con.close()
    assert status == "Borrador"
    assert created != "CURRENT_TIMESTAMP" and re.match(r"^\d{4}-\d{2}-\d{2}", created)
    assert updated != "CURRENT_TIMESTAMP" and re.match(r"^\d{4}-\d{2}-\d{2}", updated)


@pytest.mark.parametrize("table", ["clients", "document_versions", "section_templates", "send_log"])
def test_bm08_created_at_default_is_real_date(db_at_revision, table):
    """BM-08: el default de created_at produce una fecha real, no el literal
    'CURRENT_TIMESTAMP'."""
    path = db_at_revision("head")
    default = next(r[4] for r in _rows(path, f"PRAGMA table_info('{table}')") if r[1] in ("created_at", "sent_at"))
    con = sqlite3.connect(":memory:")
    try:
        value = con.execute(f"SELECT {default}").fetchone()[0]
    finally:
        con.close()
    assert value != "CURRENT_TIMESTAMP"
    assert re.match(r"^\d{4}-\d{2}-\d{2}", value)


# ── BM-11 ────────────────────────────────────────────────────────────────────

def _stepwise_db(db_at_revision) -> Path:
    """BD migrada revisión a revisión, con datos insertados en el camino."""
    path = db_at_revision(REVISIONS[0])
    _seed_docs(path)
    for rev in REVISIONS[1:]:
        db_at_revision.upgrade(path, rev)
    return path


def test_bm11_stepwise_migrated_db_has_no_drift(db_at_revision):
    """BM-11: una BD migrada paso a paso (con datos) tiene las mismas columnas,
    índices y triggers que una migrada desde cero hasta head."""
    fresh = db_at_revision("head")
    stepwise = _stepwise_db(db_at_revision)
    assert schema_shape(stepwise) == schema_shape(fresh)


def test_bm11_given_db_has_no_drift(db_at_revision, tmp_path):
    """BM-11: la BD indicada en ``DOCPRO_DRIFT_DB`` (se lee una COPIA en tmp_path,
    nunca el archivo original) tiene el mismo esquema que una migrada desde cero."""
    given = os.environ.get("DOCPRO_DRIFT_DB")
    if not given:
        pytest.skip("DOCPRO_DRIFT_DB no definido (ruta de la BD a comparar)")
    copy = tmp_path / "drift_copy.db"
    shutil.copyfile(given, copy)
    fresh = db_at_revision("head")
    assert db_at_revision.current(copy) == db_at_revision.head()
    assert schema_shape(copy) == schema_shape(fresh)


# ── BM-12 ────────────────────────────────────────────────────────────────────

def test_bm12_downgrade_d3e4_moves_approved_rejected_to_sent(db_at_revision):
    """BM-12: el downgrade de ``d3e4f5a6b7c8`` lleva Aprobado/Rechazado a Enviado y
    el CHECK vuelve a rechazarlos."""
    path = db_at_revision("d3e4f5a6b7c8")
    ids = _seed_docs(path)
    con = _con(path)
    con.execute("UPDATE documents SET status = 'Aprobado' WHERE id = ?", (ids["quote"],))
    con.execute("UPDATE documents SET status = 'Rechazado' WHERE id = ?", (ids["report"],))
    con.commit()
    con.close()

    db_at_revision.downgrade(path, "c9e1f04a7b2d")

    assert _rows(path, "SELECT status FROM documents ORDER BY id") == [("Enviado",), ("Enviado",)]
    con = _con(path)
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE documents SET status = 'Aprobado' WHERE id = ?", (ids["quote"],))
    con.close()
    assert _rows(path, "PRAGMA integrity_check") == [("ok",)]


def test_bm12_a1b2_upgrade_without_city_is_noop(db_at_revision):
    """BM-12: ``a1b2c3d4e5f6`` sobre una BD sin columna city no hace nada."""
    path = db_at_revision("7f3a9c2d8e1b")
    _seed_docs(path)
    shape, data = schema_shape(path), _data_dump(path)

    db_at_revision.upgrade(path, "a1b2c3d4e5f6")
    db_at_revision.upgrade(path, "a1b2c3d4e5f6")

    assert schema_shape(path) == shape
    assert _data_dump(path) == data


def test_bm12_a1b2_downgrade_upgrade_cycle(db_at_revision):
    """BM-12: un ciclo downgrade/upgrade de ``a1b2c3d4e5f6`` deja el mismo esquema y
    los mismos clientes (hoy el upgrade con city presente falla al renombrar la
    tabla temporal por el trigger ``fts_documents_ai``)."""
    path = db_at_revision("a1b2c3d4e5f6")
    _seed_docs(path)
    shape, data = schema_shape(path), _data_dump(path)

    db_at_revision.downgrade(path, "7f3a9c2d8e1b")
    assert "city" in [c[0] for c in schema_shape(path)["columns"]["clients"]]
    db_at_revision.upgrade(path, "a1b2c3d4e5f6")

    assert schema_shape(path) == shape
    assert _data_dump(path) == data
    assert _rows(path, "PRAGMA foreign_key_check") == []
