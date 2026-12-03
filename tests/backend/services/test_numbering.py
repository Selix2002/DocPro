"""Numeración (sección 2 + supuestos 10.1 y hueco confirmados):

- El contador de Ajustes es el PRÓXIMO número a asignar.
- Si ese número ya existe, se asigna el primer libre ≥ contador.
- Resetear a N renombra con sufijo (-A, -B…) los documentos con número ≥ N;
  solo ``documents.number`` (no snapshots, ni send_log, ni PDFs).
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from tests.factories import make_quote, make_report


def _set(session, key, value):
    from docpro_backend.repositories import SettingRepository

    SettingRepository(session).set(key, str(value))


def _get(session, key):
    from docpro_backend.repositories import SettingRepository

    return SettingRepository(session).get_or_none(key)


def _numbers(session, doc_type="quote"):
    rows = session.execute(
        text("SELECT number FROM documents WHERE type = :t ORDER BY id"), {"t": doc_type}
    )
    return [r[0] for r in rows]


def _quotes(session, *numbers):
    for n in numbers:
        make_quote(session, number=f"COT-{n:04d}")


def _reports(session, count):
    for _ in range(count):
        make_report(session, sections=[], with_trabajo=False)


# ── next_number ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("doc_type", "prefix", "key"), [("quote", "COT-", "quote_number"), ("report", "IT-", "report_number")])
def test_bs01_empty_db_counter_1(session, doc_type, prefix, key):
    """BS-01: BD vacía y contador 1 → COT-0001 / IT-0001; el contador pasa a 2."""
    from docpro_backend.services.number_service import next_number

    _set(session, key, 1)
    assert next_number(session, doc_type) == f"{prefix}0001"
    assert _get(session, key) == "2"


def test_bs02_counter_is_next_number(session):
    """BS-02: el contador es el próximo número: contador 30 → COT-0030."""
    from docpro_backend.services.number_service import next_number

    _set(session, "quote_number", 30)
    assert next_number(session, "quote") == "COT-0030"
    assert _get(session, "quote_number") == "31"


@pytest.mark.parametrize(
    ("existing", "counter", "expected"),
    [
        pytest.param((5,), 5, "COT-0006", id="contador-ocupado"),
        pytest.param((1, 2, 3), 1, "COT-0004", id="varios-ocupados"),
        pytest.param((5, 7), 5, "COT-0006", id="hueco-primer-libre"),
    ],
)
def test_bs03_skips_taken_numbers(session, existing, counter, expected):
    """BS-03: si el número del contador ya existe (sin sufijo), avanza hasta el
    primer libre ≥ contador; nunca IntegrityError."""
    from docpro_backend.services.number_service import next_number

    _quotes(session, *existing)
    _set(session, "quote_number", counter)
    number = next_number(session, "quote")
    assert number == expected
    make_quote(session, number=number)  # no choca con UNIQUE


@pytest.mark.parametrize(
    ("existing", "counter"),
    [
        pytest.param((), None, id="vacia-sin-contador"),
        pytest.param((), 12, id="vacia-contador-12"),
        pytest.param((1, 2, 3), 10, id="contador-mayor-que-existentes"),
        pytest.param((5, 7), 5, id="hueco"),
    ],
)
def test_bs04_preview_matches_next_number(session, existing, counter):
    """BS-04: invariante preview_next_number == lo que asignará next_number; el
    preview no consume el número."""
    from docpro_backend.services.number_service import next_number, preview_next_number

    _quotes(session, *existing)
    if counter is not None:
        _set(session, "quote_number", counter)
    preview = preview_next_number(session, "quote")
    assert preview_next_number(session, "quote") == preview
    assert next_number(session, "quote") == preview


@pytest.mark.parametrize(
    ("suffixed", "counter", "expected"),
    [
        pytest.param(("COT-0030-A",), None, "COT-0001", id="sufijo-ignorado"),
        pytest.param(("COT-0001-A", "COT-0002-A"), 1, "COT-0001", id="tras-reseteo"),
    ],
)
def test_bs05_suffixed_numbers_are_ignored(session, suffixed, counter, expected):
    """BS-05: los números con sufijo (COT-0023-A) no cuentan al calcular el siguiente."""
    from docpro_backend.services.number_service import next_number

    for number in suffixed:
        make_quote(session, number=number)
    if counter is not None:
        _set(session, "quote_number", counter)
    assert next_number(session, "quote") == expected


# ── reset_counter (firma existente: reset_counter(session, doc_type, value)) ─

def test_bs06a_reset_renames_existing_with_suffix(session):
    """BS-06a: con COT-0001..0027, resetear a 1 → los existentes con número ≥ 1
    pasan a -A; el siguiente documento es COT-0001."""
    from docpro_backend.services.number_service import next_number, reset_counter

    _quotes(session, *range(1, 28))
    reset_counter(session, "quote", 1)

    assert _numbers(session) == [f"COT-{n:04d}-A" for n in range(1, 28)]
    assert next_number(session, "quote") == "COT-0001"


def test_bs06a_reset_only_renames_numbers_at_or_above_value(session):
    """BS-06a (supuesto 10.1): solo se renombran los números ≥ al valor del reseteo."""
    from docpro_backend.services.number_service import next_number, reset_counter

    _quotes(session, *range(1, 6))
    reset_counter(session, "quote", 3)

    assert _numbers(session) == ["COT-0001", "COT-0002", "COT-0003-A", "COT-0004-A", "COT-0005-A"]
    assert next_number(session, "quote") == "COT-0003"


def test_bs06b_second_reset_uses_next_free_suffix(session):
    """BS-06b: un segundo reseteo usa el siguiente sufijo libre (-B); nunca choca con UNIQUE."""
    from docpro_backend.services.number_service import next_number, reset_counter

    _quotes(session, 1, 2, 3)
    reset_counter(session, "quote", 1)
    make_quote(session, number=next_number(session, "quote"))  # nueva COT-0001
    reset_counter(session, "quote", 1)
    session.flush()

    assert sorted(_numbers(session)) == ["COT-0001-A", "COT-0001-B", "COT-0002-A", "COT-0003-A"]
    assert next_number(session, "quote") == "COT-0001"


def test_bs06c_reset_only_touches_document_number(session):
    """BS-06c: el reseteo solo cambia documents.number: send_log y snapshots
    (que conservan el número original, supuesto 10.4) no se tocan."""
    from docpro_backend.repositories import SendLogRepository
    from docpro_backend.services.number_service import reset_counter

    quote = make_quote(session, number="COT-0003", status="Finalizado")
    SendLogRepository(session).log_send(quote.document_id, "cliente@ejemplo.cl", "Cotización COT-0003")
    before_versions = session.execute(text("SELECT id, snapshot_json FROM document_versions ORDER BY id")).all()
    before_log = session.execute(text("SELECT id, recipient, subject FROM send_log ORDER BY id")).all()

    reset_counter(session, "quote", 1)
    session.flush()

    assert _numbers(session) == ["COT-0003-A"]
    assert session.execute(text("SELECT id, snapshot_json FROM document_versions ORDER BY id")).all() == before_versions
    assert session.execute(text("SELECT id, recipient, subject FROM send_log ORDER BY id")).all() == before_log
    assert all(json.loads(s)["document"]["number"] == "COT-0003" for _, s in before_versions)


def test_bs06d_reset_is_per_document_type(session):
    """BS-06d: el reseteo de cotizaciones no afecta a los informes (y viceversa)."""
    from docpro_backend.services.number_service import reset_counter

    _quotes(session, 1, 2)
    _reports(session, 2)
    reports_before = _numbers(session, "report")

    reset_counter(session, "quote", 1)
    session.flush()
    assert _numbers(session, "quote") == ["COT-0001-A", "COT-0002-A"]
    assert _numbers(session, "report") == reports_before

    reset_counter(session, "report", 1)
    session.flush()
    assert _numbers(session, "report") == [f"{n}-A" for n in reports_before]
    assert _numbers(session, "quote") == ["COT-0001-A", "COT-0002-A"]


# ── Complementarios ─────────────────────────────────────────────────────────

def test_bs08_shared_prefix_preview_skips_other_type(session):
    """BS-08: con el mismo prefijo, el preview de informes salta los números que ya
    usan las cotizaciones (documents.number es único entre tipos)."""
    from docpro_backend.services.number_service import next_number, preview_next_number

    _set(session, "quote_prefix", "DOC-")
    _set(session, "report_prefix", "DOC-")
    make_quote(session, number="DOC-0001")
    assert preview_next_number(session, "report") == "DOC-0002"
    assert next_number(session, "report") == "DOC-0002"


def test_reset_returns_renamed_pairs_and_ignores_other_prefixes(session):
    """reset_counter devuelve los pares renombrados y no toca números con otro prefijo."""
    from docpro_backend.services.number_service import numbers_to_rename, reset_counter

    make_quote(session, number="COT-0002")
    make_quote(session, number="VIEJO-0005")
    assert numbers_to_rename(session, "quote", 1) == ["COT-0002"]
    assert reset_counter(session, "quote", 1) == [("COT-0002", "COT-0002-A")]
    assert sorted(_numbers(session)) == ["COT-0002-A", "VIEJO-0005"]
    assert _get(session, "quote_number") == "1"


@pytest.mark.parametrize("raw", [None, "", "abc", "0", "-3"])
def test_invalid_or_missing_counter_means_1(session, raw):
    """Un contador ausente, vacío, no numérico o < 1 equivale a 1."""
    from docpro_backend.services.number_service import preview_next_number

    if raw is not None:
        _set(session, "quote_number", raw)
    assert preview_next_number(session, "quote") == "COT-0001"
