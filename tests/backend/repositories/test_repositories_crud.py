"""Repositorios: clientes (BR-01..04), cotizaciones (BR-10..12, BR-16, BR-17),
informes (BR-20..24), documentos (BR-30, BR-32, BR-33) y configuración / envíos /
plantillas (BR-50, BR-51)."""
from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest
import time_machine
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, NoResultFound

from tests.factories import make_client, make_quote, make_report

UTC_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _rows(session, sql, **params):
    return session.execute(text(sql), params).all()


def _items(*triples):
    return [{"quantity": q, "description": d, "unit_price": p, "position": i}
            for i, (q, d, p) in enumerate(triples, start=1)]


# ── BR-01..04: ClientRepository ─────────────────────────────────────────────

def test_br01_create_then_get_by_rut_returns_same_client(session):
    """BR-01: ``create`` + ``get_by_rut`` devuelve el mismo cliente."""
    from docpro_backend.repositories.config.clients import ClientRepository

    repo = ClientRepository(session)
    created = repo.create(rut="12.345.678-5", name="Ñandú SpA", address="Av. Bulnes 1",
                          email="a@b.cl", phone="+56 9 1111 2222")
    found = repo.get_by_rut("12.345.678-5")
    assert found.id == created.id
    assert (found.name, found.address, found.email, found.phone) == ("Ñandú SpA", "Av. Bulnes 1", "a@b.cl",
                                                                       "+56 9 1111 2222")


def test_br02_duplicate_rut_raises_integrity_error(session):
    """BR-02: RUT duplicado → ``IntegrityError``."""
    from docpro_backend.repositories.config.clients import ClientRepository

    repo = ClientRepository(session)
    repo.create(rut="12.345.678-5", name="Uno")
    with pytest.raises(IntegrityError):
        repo.create(rut="12.345.678-5", name="Dos")


def test_br03_unknown_rut_raises_and_partial_update(session):
    """BR-03: RUT inexistente → ``NoResultFound``; ``update`` con kwargs parciales
    solo cambia lo indicado."""
    from docpro_backend.repositories.config.clients import ClientRepository

    repo = ClientRepository(session)
    with pytest.raises(NoResultFound):
        repo.get_by_rut("99.999.999-9")
    client = repo.create(rut="12.345.678-5", name="Original", email="o@x.cl", phone="1")
    repo.update(client.id, email="nuevo@x.cl")
    session.expire_all()
    again = repo.get_by_id(client.id)
    assert (again.name, again.email, again.phone) == ("Original", "nuevo@x.cl", "1")


def test_br04_delete_client_with_documents_fails_by_fk(session):
    """BR-04: borrar un cliente con documentos → ``IntegrityError`` por FK
    (``PRAGMA foreign_keys=ON`` activo); sin documentos se borra."""
    from docpro_backend.repositories.config.clients import ClientRepository

    assert session.execute(text("PRAGMA foreign_keys")).scalar() == 1
    repo = ClientRepository(session)
    with_docs = make_client(session)
    make_quote(session, client=with_docs)
    empty = make_client(session)
    session.commit()

    with pytest.raises(IntegrityError):
        repo.delete(with_docs.id)
    session.rollback()
    repo.delete(empty.id)
    session.commit()
    assert {r[0] for r in _rows(session, "SELECT id FROM clients")} == {with_docs.id}


# ── BR-10..12, BR-16, BR-17: QuoteRepository ────────────────────────────────

def test_br10_create_quote_rows(session):
    """BR-10: ``create`` crea ``documents`` (quote, Borrador) + ``quotes`` + ítems
    con ``position``."""
    from docpro_backend.repositories.quotes.quotes import QuoteRepository

    client = make_client(session)
    doc, quote = QuoteRepository(session).create(
        client_id=client.id, number="COT-0100", issue_date="2026-12-01",
        items=_items((2, "Bomba", 1000), (1, "Válvula", 500)),
    )
    assert (doc.type, doc.status, doc.number, doc.client_id) == ("quote", "Borrador", "COT-0100", client.id)
    assert quote.document_id == doc.id
    items = _rows(session, "SELECT position, description, subtotal FROM quote_items WHERE document_id = :d "
                           "ORDER BY position", d=doc.id)
    assert items == [(1, "Bomba", 2000), (2, "Válvula", 500)]


def test_br11_get_full_joins_and_orders_items(session):
    """BR-11: ``get_full`` devuelve (doc, quote, ítems ordenados por posición,
    cliente); el id de un informe → ``NoResultFound``."""
    from docpro_backend.repositories.quotes.quotes import QuoteRepository

    client = make_client(session)
    items = _items((1, "C", 30), (1, "A", 10), (1, "B", 20))
    items[0]["position"], items[1]["position"], items[2]["position"] = 3, 1, 2
    repo = QuoteRepository(session)
    doc, _ = repo.create(client_id=client.id, number="COT-0101", issue_date="2026-12-01", items=items)
    got_doc, got_quote, got_items, got_client = repo.get_full(doc.id)
    assert got_doc.id == doc.id and got_quote.document_id == doc.id and got_client.id == client.id
    assert [i.description for i in got_items] == ["A", "B", "C"]

    report = make_report(session, client=client)
    with pytest.raises(NoResultFound):
        repo.get_full(report.document_id)


def test_br12_update_replaces_items_with_new_ids_and_recalculates(session):
    """BR-12: ``update`` reemplaza todos los ítems (filas nuevas, IDs nuevos) y
    recalcula los totales."""
    from docpro_backend.repositories.quotes.quotes import QuoteRepository

    client = make_client(session)
    repo = QuoteRepository(session)
    doc, _ = repo.create(client_id=client.id, number="COT-0102", issue_date="2026-12-01",
                         items=_items((1, "Viejo 1", 100), (1, "Viejo 2", 200)))
    old_ids = {r[0] for r in _rows(session, "SELECT id FROM quote_items WHERE document_id = :d", d=doc.id)}
    # Otra cotización después, para que SQLite no reutilice los rowid liberados.
    repo.create(client_id=client.id, number="COT-0103", issue_date="2026-12-01", items=_items((1, "Otra", 1)))

    repo.update(doc.id, issue_date="2026-12-02", items=_items((3, "Nuevo", 1000)))
    rows = _rows(session, "SELECT id, description FROM quote_items WHERE document_id = :d", d=doc.id)
    assert [r[1] for r in rows] == ["Nuevo"]
    assert not ({r[0] for r in rows} & old_ids)
    totals = _rows(session, "SELECT neto, iva, total, issue_date FROM quotes WHERE document_id = :d", d=doc.id)
    assert totals == [(3000, 570, 3570, "2026-12-02")]


def test_br16_delete_quote_cascades(session):
    """BR-16: borrar una cotización elimina quotes, quote_items, document_versions y send_log."""
    from docpro_backend.repositories.mail.send_log import SendLogRepository
    from docpro_backend.repositories.quotes.quotes import QuoteRepository

    quote = make_quote(session, items=[(1, "Ítem", 100)])
    SendLogRepository(session).log_send(quote.document_id, "a@b.cl", "Asunto")
    session.commit()
    doc_id = quote.document_id
    tables = ("quotes", "quote_items", "document_versions", "send_log")
    assert all(_rows(session, f"SELECT 1 FROM {t} WHERE document_id = :d", d=doc_id) for t in tables)

    QuoteRepository(session).delete(doc_id)
    session.commit()
    assert _rows(session, "SELECT 1 FROM documents WHERE id = :d", d=doc_id) == []
    for t in tables:
        assert _rows(session, f"SELECT 1 FROM {t} WHERE document_id = :d", d=doc_id) == [], t


@pytest.mark.parametrize("other", ["quote", "report"])
def test_br17_duplicate_number_raises(session, other):
    """BR-17: número de documento duplicado (también entre cotización e informe) →
    ``IntegrityError``."""
    from docpro_backend.repositories.quotes.quotes import QuoteRepository
    from docpro_backend.repositories.reports.reports import ReportRepository

    client = make_client(session)
    QuoteRepository(session).create(client_id=client.id, number="DOC-0001", issue_date="2026-12-01")
    with pytest.raises(IntegrityError):
        if other == "quote":
            QuoteRepository(session).create(client_id=client.id, number="DOC-0001", issue_date="2026-12-01")
        else:
            ReportRepository(session).create(client_id=client.id, number="DOC-0001")


# ── BR-20..24: ReportRepository ─────────────────────────────────────────────

def _three_levels():
    return [
        {"temp_id": "a", "title": "Raíz A", "position": 1},
        {"temp_id": "a1", "parent_temp_id": "a", "title": "A.1", "position": 1, "content": "nivel 2"},
        {"temp_id": "a1x", "parent_temp_id": "a1", "title": "A.1.x", "position": 1, "content": "nivel 3"},
        {"temp_id": "a2", "parent_temp_id": "a", "title": "A.2", "position": 2},
        {"temp_id": "b", "title": "Raíz B", "position": 2, "content_json": '{"k": 1}'},
    ]


def test_br20_create_report_rows(session):
    """BR-20: ``create`` crea ``documents(type=report)`` + fila vacía en ``reports``."""
    from docpro_backend.repositories.reports.reports import ReportRepository

    client = make_client(session)
    doc, report = ReportRepository(session).create(client_id=client.id, number="IT-0100")
    assert (doc.type, doc.status, doc.number) == ("report", "Borrador", "IT-0100")
    assert _rows(session, "SELECT document_id FROM reports") == [(doc.id,)]
    assert _rows(session, "SELECT COUNT(*) FROM report_sections WHERE document_id = :d", d=doc.id) == [(0,)]


def test_br21_replace_sections_maps_temp_ids_and_deletes_previous(session):
    """BR-21: ``replace_sections`` mapea ``temp_id`` a ids reales con el ``parent_id``
    correcto y borra las secciones previas."""
    from docpro_backend.repositories.reports.reports import ReportRepository

    client = make_client(session)
    repo = ReportRepository(session)
    doc, _ = repo.create(client_id=client.id, number="IT-0101")
    repo.replace_sections(doc.id, [{"temp_id": "x", "title": "Previa", "position": 1}])
    created = repo.replace_sections(doc.id, _three_levels())

    by_title = {s.title: s for s in created}
    assert by_title["A.1"].parent_id == by_title["Raíz A"].id
    assert by_title["A.1.x"].parent_id == by_title["A.1"].id
    assert by_title["A.2"].parent_id == by_title["Raíz A"].id
    assert by_title["Raíz B"].parent_id is None and by_title["Raíz B"].content_json == '{"k": 1}'
    titles = [r[0] for r in _rows(session, "SELECT title FROM report_sections WHERE document_id = :d", d=doc.id)]
    assert "Previa" not in titles and len(titles) == 5


def test_br22_get_full_orders_roots_first_then_position(session):
    """BR-22: ``get_full`` ordena las raíces primero y luego por ``position``."""
    from docpro_backend.repositories.reports.reports import ReportRepository

    client = make_client(session)
    repo = ReportRepository(session)
    doc, _ = repo.create(client_id=client.id, number="IT-0102")
    repo.replace_sections(doc.id, [
        {"temp_id": "b", "title": "Raíz 2", "position": 2},
        {"temp_id": "b2", "parent_temp_id": "b", "title": "Hija 2", "position": 2},
        {"temp_id": "a", "title": "Raíz 1", "position": 1},
        {"temp_id": "b1", "parent_temp_id": "b", "title": "Hija 1", "position": 1},
    ])
    _, _, sections, _ = repo.get_full(doc.id)
    assert [s.title for s in sections] == ["Raíz 1", "Raíz 2", "Hija 1", "Hija 2"]


def test_br23_recursive_cte_returns_full_three_level_tree(session):
    """BR-23: una CTE recursiva sobre ``report_sections`` (lista de adyacencia)
    devuelve el árbol de 3 niveles completo, con su profundidad."""
    from docpro_backend.repositories.reports.reports import ReportRepository

    client = make_client(session)
    repo = ReportRepository(session)
    doc, _ = repo.create(client_id=client.id, number="IT-0103")
    repo.replace_sections(doc.id, _three_levels())
    rows = _rows(session, """
        WITH RECURSIVE tree(id, title, depth, path) AS (
            SELECT id, title, 1, printf('%03d', position) FROM report_sections
             WHERE document_id = :d AND parent_id IS NULL
            UNION ALL
            SELECT s.id, s.title, t.depth + 1, t.path || '.' || printf('%03d', s.position)
              FROM report_sections s JOIN tree t ON s.parent_id = t.id
        )
        SELECT title, depth FROM tree ORDER BY path
    """, d=doc.id)
    assert rows == [("Raíz A", 1), ("A.1", 2), ("A.1.x", 3), ("A.2", 2), ("Raíz B", 1)]


def test_br24_delete_report_cascades_sections_and_children(session):
    """BR-24: borrar un informe elimina sus secciones e hijos (``ON DELETE CASCADE``)."""
    from docpro_backend.repositories.reports.reports import ReportRepository

    client = make_client(session)
    repo = ReportRepository(session)
    doc, _ = repo.create(client_id=client.id, number="IT-0104")
    repo.replace_sections(doc.id, _three_levels())
    session.commit()
    repo.delete(doc.id)
    session.commit()
    for table in ("reports", "report_sections", "document_versions"):
        assert _rows(session, f"SELECT 1 FROM {table} WHERE document_id = :d", d=doc.id) == [], table


# ── BR-30, BR-32, BR-33: DocumentRepository y restricciones ─────────────────

def test_br30_update_status_timestamps_are_utc_iso(session):
    """BR-30: ``update_status`` guarda ``finalized_at`` y ``sent_at`` en ISO UTC (``…Z``)."""
    from zoneinfo import ZoneInfo

    from docpro_backend.repositories.documents.documents import DocumentRepository

    quote = make_quote(session)
    repo = DocumentRepository(session)
    when = datetime(2026, 11, 30, 15, 4, 5, tzinfo=ZoneInfo("America/Santiago"))
    with time_machine.travel(when, tick=False):
        repo.update_status(quote.document_id, "Finalizado")
        repo.update_status(quote.document_id, "Enviado")
    finalized_at, sent_at = _rows(session, "SELECT finalized_at, sent_at FROM documents WHERE id = :d",
                                  d=quote.document_id)[0]
    expected = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert UTC_ISO.match(finalized_at) and UTC_ISO.match(sent_at)
    assert finalized_at == sent_at == expected


@pytest.mark.parametrize(
    ("column", "value"),
    [("status", "Foo"), ("type", "x")],
)
def test_br32_check_constraints(session, column, value):
    """BR-32: ``status`` o ``type`` fuera de los valores permitidos → ``IntegrityError``."""
    client = make_client(session, commit=True)
    with pytest.raises(IntegrityError):
        session.execute(text(
            "INSERT INTO documents (type, number, status, client_id) VALUES (:t, 'X-1', :s, :c)"
        ), {"t": value if column == "type" else "quote", "s": value if column == "status" else "Borrador",
            "c": client.id})
        session.flush()


def test_br32_valid_statuses_accepted(session):
    """BR-32 (contraparte): los cinco estados válidos se aceptan."""
    client = make_client(session, commit=True)
    for i, status in enumerate(("Borrador", "Finalizado", "Enviado", "Aprobado", "Rechazado")):
        session.execute(text("INSERT INTO documents (type, number, status, client_id) VALUES ('quote', :n, :s, :c)"),
                        {"n": f"V-{i}", "s": status, "c": client.id})
    session.flush()


def test_br33_list_history_filters_and_order(session):
    """BR-33: ``list_history`` filtra por tipo, estado y cliente, y ordena por
    ``updated_at`` descendente."""
    from docpro_backend.repositories.documents.documents import DocumentRepository

    alfa, beta = make_client(session, name="Alfa"), make_client(session, name="Beta")
    docs = [make_quote(session, client=alfa), make_report(session, client=beta),
            make_quote(session, client=beta, status="Finalizado")]
    for i, d in enumerate(docs):
        session.execute(text("UPDATE documents SET updated_at = :u WHERE id = :i"),
                        {"u": f"2026-11-0{i + 1}T10:00:00Z", "i": d.document_id})
    session.flush()
    repo = DocumentRepository(session)
    ids = lambda rows: [d.id for d, _ in rows]  # noqa: E731

    assert ids(repo.list_history()) == [d.document_id for d in reversed(docs)]
    assert ids(repo.list_history(type="report")) == [docs[1].document_id]
    assert ids(repo.list_history(status="Finalizado")) == [docs[2].document_id]
    assert ids(repo.list_history(client_id=beta.id)) == [docs[2].document_id, docs[1].document_id]
    assert all(c.id == beta.id for _, c in repo.list_history(client_id=beta.id))


@pytest.mark.parametrize(
    ("query", "target"),
    [
        pytest.param('"COT-0777"', "quote", id="numero"),
        pytest.param("Turbinas*", "quote", id="nombre"),
        pytest.param('"76.543.210-3"', "quote", id="rut"),
        pytest.param("Pelton", "quote", id="observaciones"),
        pytest.param("rodamiento", "report", id="texto-de-seccion"),
    ],
)
def test_br33_search_fts(session, query, target):
    """BR-33: ``search_fts`` encuentra por número, nombre de cliente, RUT,
    observaciones de la cotización y texto de sección del informe."""
    from docpro_backend.repositories.documents.documents import DocumentRepository

    client = make_client(session, name="Turbinas Australes", rut="76.543.210-3")
    quote = make_quote(session, client=client, number="COT-0777", observations="Revisión de rodete Pelton")
    other = make_client(session, name="Otra Empresa")
    report = make_report(session, client=other, sections=[
        {"title": "Diagnóstico", "content": "Falla en el rodamiento principal", "subsections": []},
    ])
    session.commit()
    found = {d.id for d, _ in DocumentRepository(session).search_fts(query)}
    assert found == {quote.document_id if target == "quote" else report.document_id}


# ── BR-50, BR-51: settings, perfil, envíos y plantillas ─────────────────────

def test_br50_settings_upsert_and_single_company_profile(session):
    """BR-50: ``SettingRepository.set`` hace upsert; ``CompanyProfileRepository.save``
    dos veces deja una sola fila de perfil."""
    from docpro_backend.repositories.config.company_profile import CompanyProfileRepository
    from docpro_backend.repositories.config.settings import SettingRepository

    settings = SettingRepository(session)
    settings.set("quote_prefix", "CT-")
    settings.set("quote_prefix", "CX-")
    assert settings.get("quote_prefix") == "CX-"
    assert _rows(session, "SELECT COUNT(*) FROM settings WHERE key = 'quote_prefix'") == [(1,)]
    assert settings.get_or_none("no_existe") is None
    with pytest.raises(NoResultFound):
        settings.get("no_existe")

    profiles = CompanyProfileRepository(session)
    profiles.save(name="Primera", city="Osorno")
    profiles.save(name="Segunda", city="Punta Arenas", email="c@x.cl")
    assert _rows(session, "SELECT name, city, email FROM company_profile") == [("Segunda", "Punta Arenas", "c@x.cl")]


def test_br51_send_log_order_and_template_usage_default(session):
    """BR-51: ``log_send`` + ``list_by_document`` en orden descendente por fecha;
    ``usage_count`` de una plantilla nueva es 0."""
    from docpro_backend.repositories.documents.section_templates import SectionTemplateRepository
    from docpro_backend.repositories.mail.send_log import SendLogRepository

    quote = make_quote(session)
    repo = SendLogRepository(session)
    first = repo.log_send(quote.document_id, "uno@x.cl", "Primero")
    second = repo.log_send(quote.document_id, "dos@x.cl", "Segundo")
    first.sent_at, second.sent_at = "2026-11-01T10:00:00Z", "2026-11-02T10:00:00Z"
    session.flush()
    assert [e.recipient for e in repo.list_by_document(quote.document_id)] == ["dos@x.cl", "uno@x.cl"]

    template = SectionTemplateRepository(session).create(name="Diagnóstico", title="Diagnóstico")
    session.flush()
    session.refresh(template)
    assert template.usage_count == 0
