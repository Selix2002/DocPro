"""RUT en el repositorio de clientes (sección 2: normalizar a formato canónico
``12.345.678-5``, supuesto 10.5) y persistencia de la fecha de emisión del informe."""
from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy import text

from tests.factories import make_client


@pytest.mark.parametrize("query", ["12.345.678-5", "12345678-5", "123456785", " 12.345.678-5 "])
def test_br05_get_by_rut_any_format(session, query):
    """BR-05: get_by_rut encuentra al cliente con cualquier formato del mismo RUT."""
    from docpro_backend.repositories import ClientRepository

    created = make_client(session, rut="12345678-5")
    assert ClientRepository(session).get_by_rut(query).id == created.id
    assert ClientRepository(session).get_by_rut(query).rut == "12.345.678-5"


@pytest.mark.parametrize(
    "second",
    [
        pytest.param("123456785"),
        pytest.param("12345678-5"),
        pytest.param("12.345.678-5", id="mismo-formato"),
    ],
)
def test_br06_same_rut_in_two_formats_is_one_client(session, second):
    """BR-06: dos formatos del mismo RUT no crean dos clientes (UNIQUE sobre el valor canónico)."""
    from docpro_backend.repositories import ClientRepository

    make_client(session, rut="12.345.678-5")
    try:
        with session.begin_nested():
            ClientRepository(session).create(rut=second, name="Duplicado")
    except (IntegrityError, ValueError):
        pass
    assert session.execute(text("SELECT COUNT(*) FROM clients")).scalar() == 1


def test_br25_report_issue_date_is_saved_and_loaded(session):
    """BR-25: la fecha de emisión del informe se guarda y se recupera.

    Interfaz mínima supuesta: ``ReportInput(issue_date=…)`` y
    ``ReportReadModel.issue_date``."""
    from docpro_backend.dtos.reports import ReportInput
    from docpro_backend.services import report_service

    client = make_client(session)
    created = report_service.create_report(
        session, ReportInput(client_id=client.id, number="", issue_date="2025-06-15")
    )
    assert report_service.get_report(session, created.document_id).issue_date == "2025-06-15"


def test_br05_get_by_rut_finds_legacy_unnormalized_row(session):
    """BR-05: un RUT antiguo guardado sin formato (p. ej. uno que la migración no
    pudo normalizar) también se encuentra con cualquier formato."""
    from docpro_backend.repositories import ClientRepository

    session.execute(text("INSERT INTO clients (rut, name) VALUES ('76543210-3', 'Legado')"))
    assert ClientRepository(session).get_by_rut("76.543.210-3").name == "Legado"


def test_br05_update_normalizes_rut(session):
    """BR-05: ClientRepository.update guarda el RUT en formato canónico."""
    from docpro_backend.repositories import ClientRepository

    client = make_client(session, rut="12.345.678-5")
    ClientRepository(session).update(client.id, rut="76543210-3")
    assert ClientRepository(session).get_by_id(client.id).rut == "76.543.210-3"
