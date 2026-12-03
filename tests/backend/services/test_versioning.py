"""Versionado (sección 2 + decisiones confirmadas):

- Snapshot al crear, uno al salir del editor por sesión de edición (solo si hubo
  cambios) y uno al finalizar. Los autosaves no versionan.
- Tope de 20 versiones por documento: se poda siempre la más antigua (incluida
  la v1); ``version_num`` sigue creciendo y no se reutiliza.
- Restaurar solo en Borrador; ítems/secciones se reinsertan con IDs nuevos.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from tests.factories import make_client, make_quote, make_report, report_section_inputs
from tests.support import expected_totals


def versions(session, doc_id) -> list[int]:
    session.flush()
    rows = session.execute(
        text("SELECT version_num FROM document_versions WHERE document_id = :i ORDER BY version_num"),
        {"i": doc_id},
    )
    return [r[0] for r in rows]


def _quote_input(client_id, pairs, show_iva=True, observations=None):
    from docpro_backend.dtos import QuoteInput, QuoteItemInput

    return QuoteInput(
        client_id=client_id, number="", issue_date="2026-12-01", observations=observations,
        show_iva=show_iva,
        items=[QuoteItemInput(quantity=q, description=f"Ítem {p}", unit_price=p) for q, p in pairs],
    )


# ── BR-40 ───────────────────────────────────────────────────────────────────

def test_br40_version_num_is_correlative_per_document(session):
    """BR-40: save_snapshot asigna version_num correlativo por documento."""
    from docpro_backend.repositories import DocumentVersionRepository

    a = make_quote(session).document_id
    b = make_quote(session).document_id
    repo = DocumentVersionRepository(session)
    base_a, base_b = len(versions(session, a)), len(versions(session, b))

    nums_a = [repo.save_snapshot(a, "{}").version_num for _ in range(3)]
    nums_b = [repo.save_snapshot(b, "{}").version_num for _ in range(2)]
    assert nums_a == [base_a + 1, base_a + 2, base_a + 3]
    assert nums_b == [base_b + 1, base_b + 2]


# ── BR-41 ───────────────────────────────────────────────────────────────────

def _quote_with_v1_then_edited(session):
    """Cotización con v1 = 2 ítems e IVA; luego editada a 1 ítem sin IVA.

    Devuelve (doc_id, v1, ids de los ítems en el momento de v1). Después se crea
    otra cotización para que el máximo rowid de ``quote_items`` quede por encima:
    así "IDs nuevos generados por SQLite" no coincide por casualidad con los
    originales (``quote_items`` no usa AUTOINCREMENT y reutiliza rowids)."""
    from docpro_backend.services import quote_service

    client = make_client(session)
    created = quote_service.create_quote(session, _quote_input(client.id, [(2, 15000), (1, 8990)], show_iva=True, observations="Original"))
    doc_id = created.document_id
    v1 = versions(session, doc_id)[0]
    v1_item_ids = {i.id for i in created.items}
    quote_service.update_quote(session, doc_id, _quote_input(client.id, [(5, 100)], show_iva=False, observations="Editada"))
    make_quote(session, client=client)
    return doc_id, v1, v1_item_ids


def test_br41_restore_quote_reinserts_items_with_new_ids(session):
    """BR-41: restaurar una cotización reinserta los ítems del snapshot con IDs
    nuevos generados por SQLite (distintos de los que tenían al tomar el snapshot)."""
    from docpro_backend.repositories import DocumentVersionRepository
    from docpro_backend.services import quote_service

    doc_id, v1, v1_item_ids = _quote_with_v1_then_edited(session)

    DocumentVersionRepository(session).restore(doc_id, v1)
    restored = quote_service.get_quote(session, doc_id)

    assert [(i.quantity, i.unit_price) for i in restored.items] == [(2, 15000), (1, 8990)]
    assert restored.observations == "Original"
    assert v1_item_ids.isdisjoint({i.id for i in restored.items})


def test_br41_restore_ignores_ids_in_snapshot_json(session):
    """BR-41: si el JSON trae IDs de ítems, restore no los reutiliza."""
    from docpro_backend.repositories import DocumentVersionRepository
    from docpro_backend.services import quote_service

    doc_id = make_quote(session).document_id
    snap = {
        "version": 1,
        "document": {"id": doc_id, "number": "", "status": "Borrador", "client_id": 0},
        "quote": {"issue_date": "2026-12-01", "observations": None, "neto": 1000, "iva": 190, "total": 1190},
        "items": [{"id": 987654, "position": 1, "quantity": 1, "description": "Ítem", "unit_price": 1000, "subtotal": 1000}],
    }
    v = DocumentVersionRepository(session).save_snapshot(doc_id, json.dumps(snap)).version_num
    DocumentVersionRepository(session).restore(doc_id, v)
    assert [i.id for i in quote_service.get_quote(session, doc_id).items] != [987654]


def test_br41_restore_quote_restores_show_iva_and_iva(session):
    """BR-41: restaurar recupera show_iva y el IVA del snapshot."""
    from docpro_backend.repositories import DocumentVersionRepository
    from docpro_backend.services import quote_service

    doc_id, v1, _ = _quote_with_v1_then_edited(session)
    DocumentVersionRepository(session).restore(doc_id, v1)
    restored = quote_service.get_quote(session, doc_id)

    exp = expected_totals([(2, 15000), (1, 8990)], show_iva=True)
    assert restored.show_iva is True
    assert (restored.neto, restored.iva, restored.total) == (exp["neto"], exp["iva"], exp["total"])


def test_bs16_snapshot_json_includes_show_iva(session):
    """BS-16 (apoyo a BR-41): el JSON del snapshot incluye show_iva."""
    doc_id = make_quote(session, show_iva=False).document_id
    snap = session.execute(
        text("SELECT snapshot_json FROM document_versions WHERE document_id = :i ORDER BY version_num LIMIT 1"),
        {"i": doc_id},
    ).scalar()
    assert json.loads(snap)["quote"].get("show_iva") is False


# ── BR-42 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "status",
    [
        "Borrador", "Finalizado", "Enviado", "Aprobado", "Rechazado",
    ],
)
def test_br42_restore_only_allowed_in_borrador(session, status):
    """BR-42: restaurar solo se permite sobre documentos en Borrador; en otro estado
    lanza excepción y el documento no cambia."""
    from docpro_backend.repositories import DocumentRepository, DocumentVersionRepository, InvalidTransitionError

    doc_id = make_quote(session, status=status).document_id
    v1 = versions(session, doc_id)[0]
    repo = DocumentVersionRepository(session)

    if status == "Borrador":
        assert repo.restore(doc_id, v1).status == "Borrador"
        return
    with pytest.raises(InvalidTransitionError, match="restaurar"):
        with session.begin_nested():
            repo.restore(doc_id, v1)
    session.expire_all()
    assert DocumentRepository(session).get_by_id(doc_id).status == status


# ── BR-43 ───────────────────────────────────────────────────────────────────

def test_br43_restore_report_keeps_hierarchy(session):
    """BR-43: restaurar un informe conserva la jerarquía padre/hijo de 3 niveles."""
    from docpro_backend.dtos.reports import SectionInput
    from docpro_backend.repositories import DocumentVersionRepository
    from docpro_backend.services import report_service

    tree = [{
        "title": "Diagnóstico", "content": "Raíz",
        "subsections": [{"title": "Mediciones", "content": "Hija"}],
    }]
    report = make_report(session, sections=tree, with_trabajo=False)
    doc_id = report.document_id
    # Tercer nivel: nieta bajo "Mediciones".
    child = next(s for s in report.sections if s.title == "Mediciones")
    inputs = [
        SectionInput(
            temp_id=f"s{s.id}", parent_temp_id=f"s{s.parent_id}" if s.parent_id else None,
            title=s.title, content=s.content, content_json=s.content_json, position=s.position,
        )
        for s in report.sections
    ]
    inputs.append(SectionInput(temp_id="nieta", parent_temp_id=f"s{child.id}", title="Detalle", content="Nieta", position=1))
    report = report_service.update_sections(session, doc_id, inputs)
    report_service._save_snapshot(session, report)
    snap_version = versions(session, doc_id)[-1]

    report_service.update_sections(session, doc_id, report_section_inputs([{"title": "Plana", "content": "x"}]))
    DocumentVersionRepository(session).restore(doc_id, snap_version)
    restored = report_service.get_report(session, doc_id)

    by_id = {s.id: s for s in restored.sections}

    def parent_title(title):
        s = next(x for x in restored.sections if x.title == title)
        return by_id[s.parent_id].title if s.parent_id else None

    assert parent_title("Diagnóstico") is None
    assert parent_title("Mediciones") == "Diagnóstico"
    assert parent_title("Detalle") == "Mediciones"


# ── BR-44 ───────────────────────────────────────────────────────────────────

def test_br44_versions_capped_at_20_pruning_oldest(session):
    """BR-44: con más de 20 versiones se poda la más antigua (incluida la v1);
    version_num sigue creciendo y no se reutiliza."""
    from docpro_backend.repositories import DocumentVersionRepository

    doc_id = make_quote(session).document_id
    repo = DocumentVersionRepository(session)
    while max(versions(session, doc_id), default=0) < 25:
        repo.save_snapshot(doc_id, "{}")

    assert versions(session, doc_id) == list(range(6, 26))
    assert repo.save_snapshot(doc_id, "{}").version_num == 26
    assert versions(session, doc_id) == list(range(7, 27))


# ── BS-11 / BS-21 / BV-* ────────────────────────────────────────────────────

def _quote_autosave(session, doc_id, client_id, n):
    from docpro_backend.services import quote_service

    quote_service.update_quote(session, doc_id, _quote_input(client_id, [(n, 1000)], observations=f"autosave {n}"))


def _report_autosave(session, doc_id, n):
    from docpro_backend.services import report_service

    report_service.update_sections(session, doc_id, report_section_inputs([{"title": "Sección", "content": f"autosave {n}"}]))


def test_bs11_update_quote_does_not_snapshot(session):
    """BS-11: update_quote no crea snapshot (los autosaves no versionan)."""
    quote = make_quote(session)
    before = versions(session, quote.document_id)
    _quote_autosave(session, quote.document_id, quote.client_id, 1)
    assert versions(session, quote.document_id) == before


def test_bs21_update_sections_does_not_snapshot(session):
    """BS-21: update_sections no crea snapshot por autosave."""
    doc_id = make_report(session).document_id
    before = versions(session, doc_id)
    _report_autosave(session, doc_id, 1)
    assert versions(session, doc_id) == before


def test_bv01_create_quote_creates_v1(session):
    """BV-01: crear una cotización → v1."""
    from docpro_backend.services import quote_service

    q = quote_service.create_quote(session, _quote_input(make_client(session).id, [(1, 1000)]))
    assert versions(session, q.document_id) == [1]


def test_bv01_create_report_creates_v1(session):
    """BV-01: crear un informe → v1."""
    from docpro_backend.dtos.reports import ReportInput
    from docpro_backend.services import report_service

    r = report_service.create_report(session, ReportInput(client_id=make_client(session).id, number=""))
    assert versions(session, r.document_id) == [1]


def test_bv02_quote_autosaves_add_no_versions(session):
    """BV-02: varios autosaves de cotización en la misma sesión → 0 versiones nuevas."""
    quote = make_quote(session)
    before = versions(session, quote.document_id)
    for n in range(1, 5):
        _quote_autosave(session, quote.document_id, quote.client_id, n)
    assert versions(session, quote.document_id) == before


def test_bv02_report_autosaves_add_no_versions(session):
    """BV-02: varios autosaves de informe en la misma sesión → 0 versiones nuevas."""
    doc_id = make_report(session).document_id
    before = versions(session, doc_id)
    for n in range(1, 5):
        _report_autosave(session, doc_id, n)
    assert versions(session, doc_id) == before


@pytest.mark.parametrize("kind", ["quote", "report"])
def test_bv04_finalize_adds_one_version(session, kind):
    """BV-04: finalizar → +1 versión, con el estado Finalizado en el snapshot."""
    from docpro_backend.services import quote_service, report_service

    doc_id = (make_quote(session) if kind == "quote" else make_report(session)).document_id
    before = versions(session, doc_id)
    (quote_service.finalize_quote if kind == "quote" else report_service.finalize_report)(session, doc_id)
    after = versions(session, doc_id)
    assert after == before + [before[-1] + 1 if before else 1]
    snap = session.execute(
        text("SELECT snapshot_json FROM document_versions WHERE document_id = :i ORDER BY version_num DESC LIMIT 1"),
        {"i": doc_id},
    ).scalar()
    assert json.loads(snap)["document"]["status"] == "Finalizado"


# ── Complementarios del bloque de versionado ────────────────────────────────

@pytest.mark.parametrize("kind", ["quote", "report"])
def test_bv03_save_exit_version_only_when_content_changed(session, kind):
    """BV-03: ``save_exit_version`` crea una versión solo si el contenido difiere
    de la última; sin cambios no crea nada."""
    from docpro_backend.services import quote_service, report_service

    if kind == "quote":
        doc = make_quote(session)
        svc, change = quote_service, lambda n: _quote_autosave(session, doc.document_id, doc.client_id, n)
    else:
        doc = make_report(session)
        svc, change = report_service, lambda n: _report_autosave(session, doc.document_id, n)
    doc_id = doc.document_id
    svc.save_exit_version(session, doc_id)  # alinear la última versión con el contenido actual
    before = versions(session, doc_id)

    assert svc.save_exit_version(session, doc_id) is False
    assert versions(session, doc_id) == before

    change(1)
    assert svc.save_exit_version(session, doc_id) is True
    assert versions(session, doc_id) == before + [before[-1] + 1]
    assert svc.save_exit_version(session, doc_id) is False


def test_br43_restore_legacy_flat_report_snapshot_keeps_hierarchy(session):
    """BR-43: los snapshots de informe antiguos (``version`` 1: lista plana con
    ``id``/``parent_id``) también se restauran con su jerarquía y con IDs nuevos."""
    from docpro_backend.repositories import DocumentVersionRepository
    from docpro_backend.services import report_service

    doc_id = make_report(session, with_trabajo=False).document_id
    legacy = {
        "version": 1,
        "document": {"id": doc_id, "number": "IT-9999", "status": "Borrador", "client_id": 1},
        "sections": [
            {"id": 900, "parent_id": None, "title": "Raíz", "content": "r", "content_json": None, "position": 1},
            {"id": 901, "parent_id": 900, "title": "Hija", "content": "h", "content_json": None, "position": 1},
            {"id": 902, "parent_id": 901, "title": "Nieta", "content": "n", "content_json": None, "position": 1},
        ],
    }
    v = DocumentVersionRepository(session).save_snapshot(doc_id, json.dumps(legacy)).version_num
    DocumentVersionRepository(session).restore(doc_id, v)
    restored = report_service.get_report(session, doc_id)

    by_title = {s.title: s for s in restored.sections}
    assert by_title["Raíz"].parent_id is None
    assert by_title["Hija"].parent_id == by_title["Raíz"].id
    assert by_title["Nieta"].parent_id == by_title["Hija"].id
    assert not {s.id for s in restored.sections} & {900, 901, 902}


def test_br43_restore_report_restores_issue_date(session):
    """BR-43: restaurar un informe devuelve también su fecha de emisión."""
    from docpro_backend.repositories import DocumentVersionRepository
    from docpro_backend.repositories.reports.reports import ReportRepository
    from docpro_backend.services import report_service

    doc_id = make_report(session).document_id
    report_service._save_snapshot(session, report_service.get_report(session, doc_id))
    snap = versions(session, doc_id)[-1]
    original = report_service.get_report(session, doc_id).issue_date

    ReportRepository(session).set_issue_date(doc_id, "2020-01-01")
    DocumentVersionRepository(session).restore(doc_id, snap)
    assert report_service.get_report(session, doc_id).issue_date == original


def test_br25_update_sections_saves_issue_date(session):
    """BR-25: el autosave de informe (``update_sections(issue_date=…)``) guarda la fecha."""
    from docpro_backend.services import report_service

    doc_id = make_report(session).document_id
    report_service.update_sections(
        session, doc_id, report_section_inputs([{"title": "S", "content": "x"}]), issue_date="2024-03-09"
    )
    assert report_service.get_report(session, doc_id).issue_date == "2024-03-09"
