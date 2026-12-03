"""Servicios del backend: contador y prefijos (BS-07, BS-08), creación y estados
de cotizaciones (BS-10, BS-13, BS-15) e informes (BS-20, BS-22, BS-24) y firma
(BS-23)."""
from __future__ import annotations

import base64
import json
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import text

from tests.factories import make_client, make_quote, make_report


def _rows(session, sql, **params):
    return session.execute(text(sql), params).all()


def _setting(session, key):
    from docpro_backend.repositories.config.settings import SettingRepository

    return SettingRepository(session).get_or_none(key)


def _quote_input(client_id, number="", items=((2, "Bomba", 15000), (1, "Válvula", 8990)), **kw):
    from docpro_backend.dtos.quotes import QuoteInput, QuoteItemInput

    return QuoteInput(
        client_id=client_id, number=number, issue_date=kw.pop("issue_date", "2026-11-20"),
        items=[QuoteItemInput(quantity=q, description=d, unit_price=p, position=i)
               for i, (q, d, p) in enumerate(items, start=1)],
        **kw,
    )


# ── BS-07 / BS-08: contador y prefijos ──────────────────────────────────────

def test_bs07_manual_number_above_counter_moves_counter_to_next(session):
    """BS-07: un número manual mayor al contador deja el contador en número + 1
    (el contador es el PRÓXIMO número, regla confirmada)."""
    from docpro_backend.services.quote_service import create_quote

    client = make_client(session)
    create_quote(session, _quote_input(client.id, number="COT-0040"))
    assert _setting(session, "quote_number") == "41"


def test_bs07_manual_number_never_reused_by_next(session):
    """BS-07 (consecuencia observable): tras un número manual alto, el siguiente
    automático es el posterior, no uno que choque."""
    from docpro_backend.services.quote_service import create_quote

    client = make_client(session)
    create_quote(session, _quote_input(client.id, number="COT-0040"))
    auto = create_quote(session, _quote_input(client.id))
    assert auto.number == "COT-0041"


def test_bs08_custom_prefix(session):
    """BS-08: un prefijo personalizado se usa en los números nuevos."""
    from docpro_backend.repositories.config.settings import SettingRepository
    from docpro_backend.services.quote_service import create_quote

    SettingRepository(session).set("quote_prefix", "CT-")
    client = make_client(session)
    assert create_quote(session, _quote_input(client.id)).number == "CT-0001"


def test_bs08_same_prefix_for_quotes_and_reports_does_not_collide(session):
    """BS-08: con el mismo prefijo en cotizaciones e informes, los números no
    colisionan (``documents.number`` es único entre tipos)."""
    from docpro_backend.dtos.reports import ReportInput
    from docpro_backend.repositories.config.settings import SettingRepository
    from docpro_backend.services.quote_service import create_quote
    from docpro_backend.services.report_service import create_report

    settings = SettingRepository(session)
    settings.set("quote_prefix", "DOC-")
    settings.set("report_prefix", "DOC-")
    client = make_client(session)
    q = create_quote(session, _quote_input(client.id))
    r = create_report(session, ReportInput(client_id=client.id, number=""))
    assert q.number != r.number


# ── BS-10 / BS-13 / BS-15: cotizaciones ─────────────────────────────────────

@pytest.mark.parametrize("manual", [False, True], ids=["automatico", "manual"])
def test_bs10_create_quote_number_and_snapshot_v1(session, manual):
    """BS-10: número automático (próximo) frente a manual (se respeta); en ambos
    casos se crea el snapshot v1."""
    from docpro_backend.services.quote_service import create_quote

    client = make_client(session)
    quote = create_quote(session, _quote_input(client.id, number="COT-0500" if manual else ""))
    assert quote.number == ("COT-0500" if manual else "COT-0001")
    versions = _rows(session, "SELECT version_num, snapshot_json FROM document_versions WHERE document_id = :d",
                     d=quote.document_id)
    assert [v[0] for v in versions] == [1]
    assert quote.number in versions[0][1]


def test_bs13_valid_path_status_and_timestamps(session):
    """BS-13: Finalizar → Enviar → Aprobar / Rechazar: estado y timestamps correctos
    (``finalized_at`` y ``sent_at`` en UTC del momento de cada paso)."""
    from docpro_backend.repositories.documents.documents import DocumentRepository
    from docpro_backend.services.quote_service import approve_quote, finalize_quote, reject_quote

    santiago = ZoneInfo("America/Santiago")
    utc = lambda dt: dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    t_fin = datetime(2026, 11, 28, 9, 0, 0, tzinfo=santiago)
    t_sent = datetime(2026, 11, 28, 11, 30, 0, tzinfo=santiago)

    results = {}
    for final in ("Aprobado", "Rechazado"):
        quote = make_quote(session)
        with time_machine.travel(t_fin, tick=False):
            rm = finalize_quote(session, quote.document_id)
        assert rm.status == "Finalizado"
        with time_machine.travel(t_sent, tick=False):
            DocumentRepository(session).update_status(quote.document_id, "Enviado")
        rm = (approve_quote if final == "Aprobado" else reject_quote)(session, quote.document_id)
        results[final] = _rows(session, "SELECT status, finalized_at, sent_at FROM documents WHERE id = :d",
                               d=quote.document_id)[0]
        assert rm.status == final
    for final, (status, finalized_at, sent_at) in results.items():
        assert (status, finalized_at, sent_at) == (final, utc(t_fin), utc(t_sent))


def test_bs15_duplicate_quote(session):
    """BS-15: duplicar → número nuevo, Borrador, mismos ítems, observaciones y
    ``show_iva``; ``issue_date`` = hoy."""
    from docpro_backend.services.quote_service import create_quote, duplicate_quote

    client = make_client(session)
    source = create_quote(session, _quote_input(
        client.id, observations="Incluye traslado.", show_iva=False,
        observations_json=[{"title": "Plazo", "content": "10 días", "children": []}],
    ))
    session.execute(text("UPDATE documents SET status = 'Aprobado' WHERE id = :d"), {"d": source.document_id})
    with time_machine.travel(datetime(2026, 12, 24, 12, 0, tzinfo=ZoneInfo("America/Santiago")), tick=False):
        dup = duplicate_quote(session, source.document_id)
        today = date.today().strftime("%Y-%m-%d")

    assert dup.document_id != source.document_id and dup.number != source.number
    assert dup.status == "Borrador" and dup.issue_date == today == "2026-12-24"
    assert [(i.position, i.quantity, i.description, i.unit_price) for i in dup.items] == [
        (i.position, i.quantity, i.description, i.unit_price) for i in source.items
    ]
    assert dup.observations == "Incluye traslado." and dup.show_iva is False
    assert dup.observations_json == source.observations_json
    assert dup.client_id == source.client_id


# ── BS-20 / BS-22 / BS-24: informes ─────────────────────────────────────────

def test_bs20_create_report_ignores_given_number(session):
    """BS-20: ``create_report`` ignora ``data.number`` y usa ``next_number``."""
    from docpro_backend.dtos.reports import ReportInput
    from docpro_backend.services.report_service import create_report

    client = make_client(session)
    report = create_report(session, ReportInput(client_id=client.id, number="IT-9999"))
    assert report.number == "IT-0001"


def _three_level_inputs():
    from docpro_backend.dtos.reports import SectionInput

    return [
        SectionInput(temp_id="t", title="Trabajo efectuado", position=0,
                     content_json=json.dumps({"local": "Sala", "fecha": "2026-11-15"})),
        SectionInput(temp_id="a", title="Raíz A", position=1, content="A"),
        SectionInput(temp_id="a1", parent_temp_id="a", title="A.1", position=1, content="A1"),
        SectionInput(temp_id="a1x", parent_temp_id="a1", title="A.1.x", position=1, content="A1x"),
        SectionInput(temp_id="a2", parent_temp_id="a", title="A.2", position=2, content="A2"),
        SectionInput(temp_id="b", title="Raíz B", position=2, content="B"),
    ]


def _tree(report):
    by_id = {s.id: s for s in report.sections}
    return sorted(
        (s.title, by_id[s.parent_id].title if s.parent_id else None, s.content, s.content_json)
        for s in report.sections
    )


def _report_with_tree(session):
    from docpro_backend.dtos.reports import ReportInput
    from docpro_backend.services.report_service import create_report, update_sections

    client = make_client(session)
    report = create_report(session, ReportInput(client_id=client.id, number=""))
    return update_sections(session, report.document_id, _three_level_inputs())


def test_bs22_duplicate_report_keeps_two_levels_and_content_json(session):
    """BS-22: duplicar un informe del editor (2 niveles + "Trabajo efectuado")
    conserva secciones, subsecciones y ``content_json``."""
    from docpro_backend.services.report_service import duplicate_report

    source = make_report(session)
    dup = duplicate_report(session, source.document_id)
    assert dup.document_id != source.document_id and dup.status == "Borrador"
    assert _tree(dup) == _tree(source)


def test_bs22_duplicate_report_keeps_three_levels(session):
    """BS-22: duplicar conserva una jerarquía de 3 niveles completa."""
    from docpro_backend.services.report_service import duplicate_report

    source = _report_with_tree(session)
    dup = duplicate_report(session, source.document_id)
    assert _tree(dup) == _tree(source)


def test_bs22_duplicate_report_keeps_issue_date(session):
    """BS-22: el duplicado conserva la fecha de emisión del original."""
    from docpro_backend.services.report_service import duplicate_report

    source = make_report(session)
    dup = duplicate_report(session, source.document_id)
    assert dup.issue_date == source.issue_date


def test_bs24_finalize_report_status_timestamp_and_snapshot(session):
    """BS-24: ``finalize_report`` → Finalizado, ``finalized_at`` en UTC y snapshot
    con el estado Finalizado."""
    from docpro_backend.services.report_service import finalize_report

    report = make_report(session)
    when = datetime(2026, 11, 29, 18, 45, 0, tzinfo=ZoneInfo("America/Santiago"))
    with time_machine.travel(when, tick=False):
        rm = finalize_report(session, report.document_id)
    assert rm.status == "Finalizado"
    finalized_at = _rows(session, "SELECT finalized_at FROM documents WHERE id = :d", d=report.document_id)[0][0]
    assert finalized_at == when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    last = _rows(session, "SELECT snapshot_json FROM document_versions WHERE document_id = :d "
                          "ORDER BY version_num DESC LIMIT 1", d=report.document_id)[0][0]
    assert '"status": "Finalizado"' in last


# ── BS-23: firma ────────────────────────────────────────────────────────────

def test_bs23_firma_setting_wins_over_company_name(session):
    """BS-23: ``firma.nombre`` tiene prioridad; sin él se usa el nombre de la empresa."""
    from docpro_backend.repositories.config.company_profile import CompanyProfileRepository
    from docpro_backend.repositories.config.settings import SettingRepository
    from docpro_backend.services.report_service import get_firma

    CompanyProfileRepository(session).save(name="Servicios Ñandú SpA")
    assert get_firma(session)[:2] == ("Servicios Ñandú SpA", None)
    settings = SettingRepository(session)
    settings.set("firma.nombre", "María Pérez")
    settings.set("firma.cargo", "Jefa de Mantención")
    assert get_firma(session)[:2] == ("María Pérez", "Jefa de Mantención")


def test_bs23_missing_image_is_none(session):
    """BS-23: una imagen de firma que no existe → ``None``."""
    from docpro_backend.repositories.config.settings import SettingRepository
    from docpro_backend.services.report_service import get_firma

    SettingRepository(session).set("firma.imagen", "no_existe.png")
    assert get_firma(session)[2] is None


@pytest.mark.parametrize(("name", "mime"), [("firma.jpg", "image/jpeg"), ("firma.jpeg", "image/jpeg"),
                                             ("firma.png", "image/png")])
def test_bs23_image_data_url_mime(session, isolated_env, name, mime):
    """BS-23: la imagen (en ``<perfil>/assets``) se devuelve como data URL con el MIME
    correcto (``.jpg`` → ``image/jpeg``)."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_backend.repositories.config.settings import SettingRepository
    from docpro_backend.services.report_service import get_firma

    assets = ProfileContext.get().assets_dir()
    assets.mkdir(parents=True, exist_ok=True)
    assert assets.is_relative_to(isolated_env.profile_dir)
    (assets / name).write_bytes(b"\x89fake-bytes")
    SettingRepository(session).set("firma.imagen", name)
    url = get_firma(session)[2]
    assert url == f"data:{mime};base64," + base64.b64encode(b"\x89fake-bytes").decode()
