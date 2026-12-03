"""Búsqueda (FS-60, FS-61), historial (FS-62, FS-63) y clientes (FS-64)."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import text

from tests.factories import make_client, make_quote, make_report

SS = "docpro_frontend.services.search_service"


# ── FS-60 ───────────────────────────────────────────────────────────────────

@pytest.fixture
def search_svc(qtbot, db_engine, sync_pool):
    from docpro_frontend.services.search_service import SearchService

    return SearchService()


def _count_runs(monkeypatch):
    import importlib

    mod = importlib.import_module(SS)
    original = mod._run
    calls = []

    def spy(*args):
        calls.append(args)
        return original(*args)

    monkeypatch.setattr(mod, "_run", spy)
    return calls


def test_fs60_debounce_burst_runs_one_query(search_svc, qtbot, monkeypatch, session):
    """FS-60: una ráfaga de teclas → una sola consulta, 250 ms después de la última."""
    make_quote(session, observations="bomba centrífuga", commit=True)
    calls = _count_runs(monkeypatch)
    for partial in ("b", "bo", "bom", "bomb", "bomba"):
        search_svc.search(partial)
    assert search_svc._timer.isActive() and search_svc._timer.interval() == 250

    with qtbot.waitSignal(search_svc.results_ready, timeout=2000) as blocker:
        pass
    assert len(calls) == 1
    assert calls[0][0] == '"bomba"*'
    assert len(blocker.args[0]) == 1


def test_fs60_stale_results_are_discarded(search_svc, qtbot):
    """FS-60: un resultado con ``qid`` antiguo no se emite."""
    search_svc._query_id = 5
    emitted = []
    search_svc.results_ready.connect(emitted.append)
    search_svc._on_result([{"doc_id": 1}], 4)
    assert emitted == []
    search_svc._on_result([{"doc_id": 2}], 5)
    assert emitted == [[{"doc_id": 2}]]


@pytest.mark.parametrize("raw", ["", "a", " b ", '"*'])
def test_fs60_short_or_empty_query_returns_empty(search_svc, qtbot, monkeypatch, raw):
    """FS-60: menos de 2 caracteres útiles → [] sin consultar la BD."""
    calls = _count_runs(monkeypatch)
    with qtbot.waitSignal(search_svc.results_ready, timeout=2000) as blocker:
        search_svc.search(raw)
    assert blocker.args == [[]]
    assert calls == []


# ── FS-61 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('bomba "válvula"', '"bomba"* "válvula"*'),
        ("(motor) OR: x^2\\", '"motor"* "OR"* "x2"*'),
        ("a*b", '"ab"*'),
        ("COT-0023", '"COT-0023"*'),
        ("  ", ""),
    ],
)
def test_fs61_sanitize(raw, expected):
    """FS-61: quita ``"()*:^\\`` y convierte cada token en prefijo ``"tok"*``."""
    from docpro_frontend.services.search_service import _sanitize

    assert _sanitize(raw) == expected


@pytest.mark.parametrize("query", ["COT-0023", "COT-0023-A", "cot-00", "12.345.678-5", 'NEAR("x" y)', "AND OR NOT"])
def test_fs61_sanitized_queries_do_not_break_match(db_engine, session, query):
    """FS-61: consultas con guiones, puntos u operadores FTS no rompen ``MATCH``."""
    from docpro_frontend.services.search_service import _run, _sanitize

    client = make_client(session, rut="12.345.678-5", commit=True)
    make_quote(session, client=client, number="COT-0023", commit=True)
    make_quote(session, client=client, number="COT-0023-A", commit=True)
    results = _run(_sanitize(query), None, None)
    assert isinstance(results, list)
    if query.lower().startswith("cot") or query.startswith("12."):
        assert {r["number"] for r in results} >= ({"COT-0023-A"} if query.endswith("-A") else {"COT-0023", "COT-0023-A"})


# ── FS-62 ───────────────────────────────────────────────────────────────────

def _history(**kw):
    from docpro_frontend.services.history_service import _fetch_history

    params = {"page": 0, "page_size": 5, "type_filter": None, "status_filter": None, "search": "", "sort": "Más reciente"}
    params.update(kw)
    return _fetch_history(params)


def _seed_history(session):
    alfa = make_client(session, name="Alfa Ingeniería")
    beta = make_client(session, name="Beta Servicios")
    docs = []
    for i, (client, kind, status) in enumerate([
        (alfa, "quote", "Borrador"), (beta, "quote", "Aprobado"), (alfa, "report", "Finalizado"),
        (beta, "report", "Borrador"), (alfa, "quote", "Enviado"), (beta, "quote", "Rechazado"),
        (alfa, "report", "Enviado"),
    ]):
        factory = make_quote if kind == "quote" else make_report
        doc = factory(session, client=client, status=status)
        session.execute(
            text("UPDATE documents SET updated_at = :u WHERE id = :i"),
            {"u": f"2026-11-{10 + i:02d}T12:00:00Z", "i": doc.document_id},
        )
        docs.append(doc)
    session.commit()
    return alfa, beta, docs


def test_fs62_pagination_and_out_of_range_page(db_engine, session):
    """FS-62: paginación de 5 en 5; una página fuera de rango se acota a la última."""
    _seed_history(session)
    first = _history(page=0)
    assert (first["total_pages"], first["current_page"], len(first["rows"])) == (2, 0, 5)
    assert first["total_docs"] == 7
    last = _history(page=99)
    assert (last["current_page"], len(last["rows"])) == (1, 2)


def test_fs62_filters_and_sort(db_engine, session):
    """FS-62: filtros por tipo y estado; orden más reciente / más antiguo / A-Z."""
    _, _, docs = _seed_history(session)
    numbers = lambda r: [row["number"] for row in r["rows"]]  # noqa: E731

    assert {r["doc_type"] for r in _history(type_filter="report", page_size=50)["rows"]} == {"report"}
    assert {r["status"] for r in _history(status_filter="Enviado", page_size=50)["rows"]} == {"Enviado"}
    assert _history(type_filter="quote", status_filter="Aprobado")["rows"][0]["number"] == docs[1].number

    newest = numbers(_history(page_size=50))
    assert newest == [d.number for d in reversed(docs)]
    assert numbers(_history(page_size=50, sort="Más antiguo")) == [d.number for d in docs]
    assert [r["client_name"] for r in _history(page_size=50, sort="A-Z")["rows"]][:4] == ["Alfa Ingeniería"] * 4


def test_fs62_search_by_number_and_client_name(db_engine, session):
    """FS-62: la búsqueda encuentra por número y por nombre de cliente."""
    _, _, docs = _seed_history(session)
    assert [r["number"] for r in _history(search=docs[0].number)["rows"]] == [docs[0].number]
    assert len(_history(search="beta", page_size=50)["rows"]) == 3


@pytest.mark.parametrize("by", ["rut", "contenido"])
def test_fs62_search_by_rut_and_content(db_engine, session, by):
    """FS-62: la búsqueda del historial también encuentra por RUT y por contenido (FTS)."""
    client = make_client(session, rut="12.345.678-5")
    doc = make_quote(session, client=client, observations="turbina de gas")
    session.commit()
    term = "12.345.678-5" if by == "rut" else "turbina"
    assert [r["doc_id"] for r in _history(search=term)["rows"]] == [doc.document_id]


# ── FS-63 ───────────────────────────────────────────────────────────────────

SANTIAGO = ZoneInfo("America/Santiago")
NOW_LOCAL = datetime(2026, 11, 30, 15, 0, 0, tzinfo=SANTIAGO)  # UTC-3 en verano
_skip_win = pytest.mark.skipif(sys.platform == "win32", reason="time-machine no puede cambiar la zona horaria en Windows (sin time.tzset)")


@_skip_win
@pytest.mark.parametrize(("minutes", "expected"), [(10, "hace 10 min"), (5 * 60, "hace 5 h")])
def test_fs63_utc_timestamp_shown_without_offset(minutes, expected):
    """FS-63: un ``updated_at`` UTC (``…Z``) se muestra relativo a la hora local real,
    sin desfase de 3–4 h."""
    from docpro_frontend.services.history_service import _rel_time

    with time_machine.travel(NOW_LOCAL, tick=False):
        utc = (NOW_LOCAL - timedelta(minutes=minutes)).astimezone(ZoneInfo("UTC"))
        assert _rel_time(utc.strftime("%Y-%m-%dT%H:%M:%SZ")) == expected


@_skip_win
def test_fs63_legacy_local_timestamp_still_correct():
    """FS-63 (decisión confirmada): los valores existentes en hora local (sin ``Z``)
    se siguen mostrando bien."""
    from docpro_frontend.services.history_service import _rel_time

    with time_machine.travel(NOW_LOCAL, tick=False):
        local = (NOW_LOCAL - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
        assert _rel_time(local) == "hace 10 min"


# ── FS-64 ───────────────────────────────────────────────────────────────────

def _clients(**kw):
    from docpro_frontend.services.clients_service import _fetch_clients

    params = {"page": 0, "page_size": 12, "search": "", "sort": "Más reciente"}
    params.update(kw)
    return _fetch_clients(params)


def test_fs64_pagination(db_engine, session):
    """FS-64: paginación de clientes; página fuera de rango se acota."""
    for _ in range(14):
        make_client(session)
    session.commit()
    first = _clients()
    assert (first["total_pages"], len(first["rows"]), first["total_clients"]) == (2, 12, 14)
    assert len(_clients(page=7)["rows"]) == 2


@pytest.mark.parametrize(
    "term",
    [
        pytest.param("Ñandú", id="nombre"),
        pytest.param("ferretería", id="nombre-minusculas"),
        pytest.param("ñandú", id="nombre-minusculas-no-ascii"),
        pytest.param("12.345.678", id="rut-canonico"),
        pytest.param("contacto@nandu", id="email"),
    ],
)
def test_fs64_search_by_name_rut_email(db_engine, session, term):
    """FS-64: búsqueda por nombre (sin distinguir mayúsculas), RUT (formato canónico) y email."""
    target = make_client(session, name="Ferretería Ñandú", rut="12.345.678-5", email="contacto@nandu.cl")
    make_client(session, name="Otro Cliente", email="otro@ejemplo.cl")
    session.commit()
    assert [r["client_id"] for r in _clients(search=term)["rows"]] == [target.id]


@pytest.mark.parametrize("term", ["12345678-5", "123456785", "12345678"])
def test_fs64_search_by_rut_any_format(db_engine, session, term):
    """FS-64: el RUT se encuentra escrito en cualquier formato."""
    target = make_client(session, rut="12.345.678-5")
    session.commit()
    assert [r["client_id"] for r in _clients(search=term)["rows"]] == [target.id]


def test_fs64_delete_client_with_documents_raises(db_engine, session):
    """FS-64: borrar un cliente con documentos → ValueError con mensaje; sin
    documentos → se borra."""
    from docpro_frontend.services.clients_service import _delete_client

    with_docs = make_client(session)
    make_quote(session, client=with_docs)
    make_quote(session, client=with_docs)
    empty = make_client(session)
    session.commit()

    with pytest.raises(ValueError, match="2 documentos"):
        _delete_client(with_docs.id)
    _delete_client(empty.id)
    with db_engine.connect() as con:
        ids = {r[0] for r in con.execute(text("SELECT id FROM clients"))}
    assert ids == {with_docs.id}
