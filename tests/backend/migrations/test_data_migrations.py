"""Migraciones de datos (P0): IVA desactivado con IVA guardado (``c2d3e4f5a6b7``)
y RUT no normalizados (``d4e5f6a7b8c9``). Parten de ``f1a2b3c4d5e6`` con datos insertados
a mano y ejecutan ``upgrade head``."""
from __future__ import annotations

import sqlite3

BASE_REVISION = "f1a2b3c4d5e6"
NOW = "2026-11-30T12:00:00Z"


def _insert_client(con, rut, name):
    cur = con.execute(
        "INSERT INTO clients (rut, name, created_at) VALUES (?, ?, ?)", (rut, name, NOW)
    )
    return cur.lastrowid


def _insert_quote(con, client_id, number, neto, iva, total, show_iva):
    cur = con.execute(
        "INSERT INTO documents (type, number, status, client_id, created_at, updated_at) "
        "VALUES ('quote', ?, 'Borrador', ?, ?, ?)",
        (number, client_id, NOW, NOW),
    )
    doc_id = cur.lastrowid
    con.execute(
        "INSERT INTO quotes (document_id, issue_date, neto, iva, total, show_iva) VALUES (?, ?, ?, ?, ?, ?)",
        (doc_id, "2026-11-30", neto, iva, total, show_iva),
    )
    return doc_id


def test_bs17_bm10_iva_off_quotes_are_recalculated(db_at_revision):
    """BS-17 / BM-10: cotizaciones con show_iva=0 e iva>0 quedan con iva=0 y
    total=neto; las que tienen IVA activo no cambian."""
    path = db_at_revision(BASE_REVISION)
    con = sqlite3.connect(path)
    client = _insert_client(con, "12.345.678-5", "Cliente IVA")
    off = _insert_quote(con, client, "COT-0001", 10000, 1900, 11900, 0)
    on = _insert_quote(con, client, "COT-0002", 10000, 1900, 11900, 1)
    con.commit()
    con.close()

    db_at_revision.upgrade(path)

    con = sqlite3.connect(path)
    try:
        rows = dict(
            (r[0], r[1:]) for r in con.execute("SELECT document_id, neto, iva, total FROM quotes")
        )
    finally:
        con.close()
    assert rows[off] == (10000, 0, 10000)
    assert rows[on] == (10000, 1900, 11900)


def test_bm09_rut_migration_normalizes_without_losing_documents(db_at_revision):
    """BM-09: la migración normaliza los RUT existentes al formato canónico
    (12.345.678-5) sin perder documentos; los RUT con DV inválido se conservan."""
    path = db_at_revision(BASE_REVISION)
    con = sqlite3.connect(path)
    c1 = _insert_client(con, "12345678-5", "Sin puntos")
    c2 = _insert_client(con, "765432103", "Sin guion")  # 76.543.210-3
    c3 = _insert_client(con, "10.000.013-k", "K minúscula")
    bad = _insert_client(con, "11.111.111-2", "DV inválido")
    for i, cid in enumerate((c1, c2, c3, bad), start=1):
        _insert_quote(con, cid, f"COT-{i:04d}", 1000, 190, 1190, 1)
    con.commit()
    con.close()

    db_at_revision.upgrade(path)

    con = sqlite3.connect(path)
    try:
        ruts = dict(con.execute("SELECT id, rut FROM clients"))
        docs = dict(con.execute("SELECT number, client_id FROM documents"))
    finally:
        con.close()
    assert ruts[c1] == "12.345.678-5"
    assert ruts[c2] == "76.543.210-3"
    assert ruts[c3] == "10.000.013-K"
    assert ruts[bad] == "11.111.111-2"  # el inválido se conserva; la interfaz lo marca
    assert docs == {"COT-0001": c1, "COT-0002": c2, "COT-0003": c3, "COT-0004": bad}


def test_bm09_rut_migration_never_merges_clients(db_at_revision):
    """BM-09: si dos clientes quedarían con el mismo RUT canónico, el segundo se deja
    sin normalizar (no se fusionan clientes ni se mueven documentos); lo que no
    parece un RUT no se toca."""
    path = db_at_revision(BASE_REVISION)
    con = sqlite3.connect(path)
    canonical = _insert_client(con, "12.345.678-5", "Ya canónico")
    legacy = _insert_client(con, "12345678-5", "Mismo RUT, otro formato")
    weird = _insert_client(con, "SIN RUT", "Texto libre")
    for i, cid in enumerate((canonical, legacy, weird), start=1):
        _insert_quote(con, cid, f"COT-{i:04d}", 1000, 190, 1190, 1)
    con.commit()
    con.close()

    db_at_revision.upgrade(path)

    con = sqlite3.connect(path)
    try:
        ruts = dict(con.execute("SELECT id, rut FROM clients"))
        docs = dict(con.execute("SELECT number, client_id FROM documents"))
    finally:
        con.close()
    assert ruts == {canonical: "12.345.678-5", legacy: "12345678-5", weird: "SIN RUT"}
    assert docs == {"COT-0001": canonical, "COT-0002": legacy, "COT-0003": weird}


def test_bm_report_issue_date_backfilled_from_created_at(db_at_revision):
    """e6f7a8b9c0d1: los informes existentes reciben como fecha de emisión la fecha
    de su ``created_at`` (la que ya mostraba su PDF)."""
    path = db_at_revision(BASE_REVISION)
    con = sqlite3.connect(path)
    client = _insert_client(con, "12.345.678-5", "Cliente Informe")
    cur = con.execute(
        "INSERT INTO documents (type, number, status, client_id, created_at, updated_at) "
        "VALUES ('report', 'IT-0001', 'Borrador', ?, '2025-07-04 15:20:00', ?)",
        (client, NOW),
    )
    con.execute("INSERT INTO reports (document_id) VALUES (?)", (cur.lastrowid,))
    con.commit()
    con.close()

    db_at_revision.upgrade(path)

    con = sqlite3.connect(path)
    try:
        assert con.execute("SELECT issue_date FROM reports").fetchall() == [("2025-07-04",)]
    finally:
        con.close()
