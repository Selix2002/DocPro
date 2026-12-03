"""Transiciones de estado (sección 2): solo Borrador → Finalizado → Enviado →
{Aprobado | Rechazado}. Sin aprobar/rechazar sin enviar, sin reenviar, sin retroceso."""
from __future__ import annotations

import pytest

from tests.factories import make_quote

STATES = ("Borrador", "Finalizado", "Enviado", "Aprobado", "Rechazado")
VALID = {("Borrador", "Finalizado"), ("Finalizado", "Enviado"), ("Enviado", "Aprobado"), ("Enviado", "Rechazado")}


def _matrix():
    for src in STATES:
        for dst in STATES:
            yield pytest.param(src, dst, id=f"{src}->{dst}")


@pytest.mark.parametrize(("src", "dst"), list(_matrix()))
def test_br31_update_status_transition_matrix(session, src, dst):
    """BR-31: matriz 5×5 de DocumentRepository.update_status. Solo B→F, F→E, E→A y
    E→R son válidas; el resto (incluida la diagonal) lanza ``InvalidTransitionError``
    con un mensaje en español y no cambia el estado."""
    from docpro_backend.repositories import DocumentRepository, InvalidTransitionError

    doc_id = make_quote(session, status=src).document_id
    repo = DocumentRepository(session)

    if (src, dst) in VALID:
        assert repo.update_status(doc_id, dst).status == dst
        return

    with pytest.raises(InvalidTransitionError, match=f"No se puede pasar a {dst} un documento en estado {src}"):
        with session.begin_nested():
            repo.update_status(doc_id, dst)
    session.expire_all()
    assert repo.get_by_id(doc_id).status == src


def _service_call(name):
    from docpro_backend.repositories import DocumentRepository
    from docpro_backend.services import quote_service

    return {
        "approve": quote_service.approve_quote,
        "reject": quote_service.reject_quote,
        "finalize": quote_service.finalize_quote,
        "resend": lambda s, d: DocumentRepository(s).update_status(d, "Enviado"),
    }[name]


@pytest.mark.parametrize(
    ("status", "action"),
    [
        ("Borrador", "approve"),
        ("Finalizado", "approve"),
        ("Borrador", "reject"),
        ("Finalizado", "reject"),
        ("Aprobado", "finalize"),
        ("Rechazado", "finalize"),
        ("Enviado", "resend"),
    ],
)
def test_bs14_invalid_service_transitions_raise(session, status, action):
    """BS-14: aprobar/rechazar desde Borrador o Finalizado, finalizar desde Aprobado
    o Rechazado y reenviar desde Enviado lanzan excepción; el estado no cambia."""
    from docpro_backend.repositories import DocumentRepository, InvalidTransitionError

    doc_id = make_quote(session, status=status).document_id
    with pytest.raises(InvalidTransitionError):
        with session.begin_nested():
            _service_call(action)(session, doc_id)
    session.expire_all()
    assert DocumentRepository(session).get_by_id(doc_id).status == status


@pytest.mark.parametrize(
    ("status", "action", "expected"),
    [
        ("Borrador", "finalize", "Finalizado"),
        ("Enviado", "approve", "Aprobado"),
        ("Enviado", "reject", "Rechazado"),
    ],
)
def test_bs14_valid_service_transitions(session, status, action, expected):
    """BS-14 (contraparte): las transiciones válidas de los servicios siguen funcionando."""
    doc_id = make_quote(session, status=status).document_id
    assert _service_call(action)(session, doc_id).status == expected
