import json

from sqlalchemy.orm import Session

from docpro_backend.dtos import QuoteInput, QuoteItemInput, QuoteReadModel
from docpro_backend.repositories.config.company_profile import CompanyProfileRepository
from docpro_backend.repositories.documents.document_versions import DocumentVersionRepository
from docpro_backend.repositories.quotes.quotes import QuoteRepository
from docpro_backend.services.number_service import next_number, sync_counter
from docpro_backend.services.observations import observations_plain_text


def _observations(data: QuoteInput) -> tuple[str | None, str | None]:
    """(observations, observations_json) a guardar. El editor solo envía el
    árbol: entonces el texto plano se deriva de él (si no, la búsqueda pierde las
    observaciones). Un texto plano recibido explícitamente se respeta."""
    if data.observations_json:
        plain = data.observations or observations_plain_text(data.observations_json)
        return plain, json.dumps(data.observations_json, ensure_ascii=False)
    return data.observations, None


def create_quote(session: Session, data: QuoteInput) -> QuoteReadModel:
    if data.number and data.number.strip():
        number = data.number.strip()
        sync_counter(session, "quote", number)
    else:
        number = next_number(session, "quote")
    repo = QuoteRepository(session)
    observations, obs_json_str = _observations(data)
    doc, quote = repo.create(
        client_id=data.client_id,
        number=number,
        issue_date=data.issue_date,
        observations=observations,
        observations_json=obs_json_str,
        show_iva=data.show_iva,
        items=[
            {
                "quantity": i.quantity,
                "description": i.description,
                "unit_price": i.unit_price,
                "position": idx + 1,
            }
            for idx, i in enumerate(data.items)
        ],
    )
    doc, quote, items, client = repo.get_full(doc.id)
    result = QuoteReadModel.from_query(doc, quote, items, client)
    _save_snapshot(session, result)
    return result


def update_quote(session: Session, document_id: int, data: QuoteInput) -> QuoteReadModel:
    repo = QuoteRepository(session)
    observations, obs_json_str = _observations(data)
    repo.update(
        document_id=document_id,
        issue_date=data.issue_date,
        observations=observations,
        observations_json=obs_json_str,
        show_iva=data.show_iva,
        items=[
            {
                "quantity": i.quantity,
                "description": i.description,
                "unit_price": i.unit_price,
                "position": idx + 1,
            }
            for idx, i in enumerate(data.items)
        ],
    )
    doc, quote, items, client = repo.get_full(document_id)
    return QuoteReadModel.from_query(doc, quote, items, client)


def finalize_quote(session: Session, document_id: int) -> QuoteReadModel:
    from docpro_backend.repositories.documents.documents import DocumentRepository
    DocumentRepository(session).update_status(document_id, "Finalizado")
    repo = QuoteRepository(session)
    doc, quote, items, client = repo.get_full(document_id)
    result = QuoteReadModel.from_query(doc, quote, items, client)
    _save_snapshot(session, result)
    return result


def approve_quote(session: Session, document_id: int) -> QuoteReadModel:
    from docpro_backend.repositories.documents.documents import DocumentRepository
    DocumentRepository(session).update_status(document_id, "Aprobado")
    repo = QuoteRepository(session)
    doc, quote, items, client = repo.get_full(document_id)
    return QuoteReadModel.from_query(doc, quote, items, client)


def reject_quote(session: Session, document_id: int) -> QuoteReadModel:
    from docpro_backend.repositories.documents.documents import DocumentRepository
    DocumentRepository(session).update_status(document_id, "Rechazado")
    repo = QuoteRepository(session)
    doc, quote, items, client = repo.get_full(document_id)
    return QuoteReadModel.from_query(doc, quote, items, client)


def duplicate_quote(session: Session, source_doc_id: int) -> QuoteReadModel:
    from datetime import date
    source = get_quote(session, source_doc_id)
    data = QuoteInput(
        client_id=source.client_id,
        number="",
        issue_date=date.today().strftime("%Y-%m-%d"),
        observations=source.observations,
        observations_json=source.observations_json,
        show_iva=source.show_iva,
        items=[
            QuoteItemInput(
                quantity=i.quantity,
                description=i.description,
                unit_price=i.unit_price,
                position=i.position,
            )
            for i in source.items
        ],
    )
    return create_quote(session, data)


def get_quote(session: Session, document_id: int) -> QuoteReadModel:
    repo = QuoteRepository(session)
    doc, quote, items, client = repo.get_full(document_id)
    return QuoteReadModel.from_query(doc, quote, items, client)


def get_company(session: Session):
    from docpro_backend.dtos.config import CompanyProfileReadModel
    profile = CompanyProfileRepository(session).get()
    return CompanyProfileReadModel.from_orm(profile) if profile else None


def save_exit_version(session: Session, document_id: int) -> bool:
    """Al terminar una sesión de edición: nueva versión solo si el contenido
    cambió desde la última. Devuelve True si se creó."""
    return _save_snapshot(session, get_quote(session, document_id), only_if_changed=True)


def _save_snapshot(session: Session, quote: QuoteReadModel, only_if_changed: bool = False) -> bool:
    snapshot = {
        "version": 1,
        "document": {
            "id": quote.document_id,
            "number": quote.number,
            "status": quote.status,
            "client_id": quote.client_id,
        },
        "quote": {
            "issue_date": quote.issue_date,
            "observations": quote.observations,
            "observations_json": quote.observations_json,
            "show_iva": quote.show_iva,
            "neto": quote.neto,
            "iva": quote.iva,
            "total": quote.total,
        },
        "items": [
            {
                "position": i.position,
                "quantity": i.quantity,
                "description": i.description,
                "unit_price": i.unit_price,
                "subtotal": i.subtotal,
            }
            for i in quote.items
        ],
    }
    repo = DocumentVersionRepository(session)
    if only_if_changed and repo.latest_snapshot(quote.document_id) == json.loads(json.dumps(snapshot)):
        return False
    repo.save_snapshot(
        document_id=quote.document_id,
        snapshot_json=json.dumps(snapshot, ensure_ascii=False),
    )
    return True
