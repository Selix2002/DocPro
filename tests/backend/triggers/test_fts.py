"""Índice FTS5 ``fts_documents`` (unlinked, ``content=''``) y sus triggers.

Ojo: ``INSERT INTO fts_documents(fts_documents) VALUES('integrity-check')`` pasa
aunque haya tokens obsoletos; por eso estos tests buscan el término VIEJO.
"""
from __future__ import annotations

from sqlalchemy import text

from tests.factories import make_client, make_quote, make_report, report_section_inputs


def fts_rowids(session, query: str) -> list[int]:
    """rowids que devuelve el índice crudo (sin JOIN con documents)."""
    session.flush()
    rows = session.execute(text("SELECT rowid FROM fts_documents WHERE fts_documents MATCH :q"), {"q": query})
    return [r[0] for r in rows]


def search_ids(session, query: str) -> list[int]:
    """ids que devuelve la búsqueda de la app (DocumentRepository.search_fts)."""
    from docpro_backend.repositories import DocumentRepository

    session.flush()
    return [doc.id for doc, _ in DocumentRepository(session).search_fts(query)]


def _update_observations(session, doc_id, observations):
    from docpro_backend.repositories import QuoteRepository

    QuoteRepository(session).update(doc_id, "2026-12-01", observations=observations, items=[])


def test_bt05_new_document_searchable_by_number_and_rut(session):
    """BT-05: un documento nuevo se encuentra por número y por RUT."""
    client = make_client(session, rut="12.345.678-5")
    doc_id = make_quote(session, client=client, number="COT-0042").document_id
    assert search_ids(session, '"COT-0042"') == [doc_id]
    assert search_ids(session, '"12.345.678-5"') == [doc_id]


def test_bt06_observations_change_drops_old_tokens(session):
    """BT-06: observaciones "bomba" → "válvula": la nueva se encuentra y la vieja no."""
    doc_id = make_quote(session, observations="Cambio de bomba centrífuga").document_id
    _update_observations(session, doc_id, "Cambio de válvula de retención")

    assert search_ids(session, "válvula") == [doc_id]
    assert search_ids(session, "bomba") == []


def test_bt07_section_insert_is_searchable(session):
    """BT-07 (insertar): el texto de una sección nueva se encuentra."""
    doc_id = make_report(session, sections=[{"title": "Diagnóstico", "content": "turbopropulsor dañado"}]).document_id
    assert search_ids(session, "turbopropulsor") == [doc_id]


def test_bt07_section_edit_drops_old_tokens(session):
    """BT-07 (editar): tras editar la sección, el texto viejo ya no se encuentra."""
    from docpro_backend.services import report_service

    doc_id = make_report(session, sections=[{"title": "Diagnóstico", "content": "turbopropulsor"}]).document_id
    report_service.update_sections(session, doc_id, report_section_inputs([{"title": "Diagnóstico", "content": "compresor"}]))

    assert search_ids(session, "compresor") == [doc_id]
    assert search_ids(session, "turbopropulsor") == []


def test_bt07_section_delete_drops_tokens(session):
    """BT-07 (borrar): tras borrar las secciones, su texto ya no se encuentra."""
    from docpro_backend.services import report_service

    doc_id = make_report(session, sections=[{"title": "Diagnóstico", "content": "turbopropulsor"}]).document_id
    report_service.update_sections(session, doc_id, [])
    assert search_ids(session, "turbopropulsor") == []


def test_bt08_client_rename_updates_index(session):
    """BT-08: al renombrar el cliente, el nombre nuevo se encuentra y el viejo no."""
    from docpro_backend.repositories import ClientRepository

    client = make_client(session, name="Ferretería Alfa")
    doc_id = make_quote(session, client=client).document_id
    ClientRepository(session).update(client.id, name="Comercial Beta")

    assert search_ids(session, "beta") == [doc_id]
    assert search_ids(session, "alfa") == []


def test_bt09_deleted_document_not_returned_by_search(session):
    """BT-09: un documento borrado no aparece en la búsqueda de la app (y la
    búsqueda no falla: hoy el índice queda corrupto y ``ORDER BY rank`` lanza
    ``DatabaseError: database disk image is malformed``)."""
    from docpro_backend.repositories import QuoteRepository

    doc_id = make_quote(session, number="COT-0099", observations="turbina").document_id
    QuoteRepository(session).delete(doc_id)
    assert search_ids(session, "turbina") == []
    assert search_ids(session, '"COT-0099"') == []


def test_bt09_deleted_document_leaves_no_rowid_in_index(session):
    """BT-09 (índice crudo): no quedan rowids del documento borrado. Importa porque
    ``documents.id`` puede reutilizarse (sin AUTOINCREMENT) y un documento nuevo
    heredaría los tokens obsoletos."""
    from docpro_backend.repositories import QuoteRepository

    client = make_client(session, name="Cliente Gamma")
    doc_id = make_quote(session, client=client, observations="turbina").document_id
    QuoteRepository(session).delete(doc_id)
    assert fts_rowids(session, "turbina") == []
    assert fts_rowids(session, "gamma") == []


def test_bt10_one_rowid_per_document_after_many_updates(session):
    """BT-10: tras N updates, MATCH devuelve un rowid por documento (sin duplicados)."""
    from docpro_backend.repositories import DocumentRepository

    doc_id = make_quote(session, number="COT-0007").document_id
    for i in range(6):
        _update_observations(session, doc_id, f"revisión {i} motor")
        session.execute(text("UPDATE documents SET status = status WHERE id = :i"), {"i": doc_id})
    DocumentRepository(session).update_status(doc_id, "Finalizado")

    assert fts_rowids(session, "motor") == [doc_id]
    assert fts_rowids(session, '"COT-0007"') == [doc_id]


def test_bt11_renamed_number_is_searchable(session):
    """BT-11 (trigger): un número renombrado con sufijo se encuentra; el viejo no."""
    doc_id = make_quote(session, number="COT-0023").document_id
    session.execute(text("UPDATE documents SET number = 'COT-0023-A' WHERE id = :i"), {"i": doc_id})
    assert search_ids(session, '"COT-0023-A"') == [doc_id]
    assert search_ids(session, '"COT-0023-B"') == []


def test_bt11_reset_then_search_finds_suffixed_number(session):
    """BT-11: tras un reseteo, FTS encuentra COT-0023-A."""
    from docpro_backend.services.number_service import reset_counter

    doc_id = make_quote(session, number="COT-0023").document_id
    reset_counter(session, "quote", 1)
    assert search_ids(session, '"COT-0023-A"') == [doc_id]


def test_bt12_unicode61_ignores_diacritics(session):
    """BT-12: el tokenizer unicode61 hace que "valvula" encuentre "válvula" (y "ñandu" a "Ñandú")."""
    client = make_client(session, name="Comercial Ñandú")
    doc_id = make_quote(session, client=client, observations="Válvula de retención").document_id
    assert search_ids(session, "valvula") == [doc_id]
    assert search_ids(session, "ñandu") == [doc_id]
