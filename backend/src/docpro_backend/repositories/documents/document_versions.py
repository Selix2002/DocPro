import json
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.exc import NoResultFound
from sqlalchemy.orm import Session

from docpro_backend.services.observations import observations_plain_text
from docpro_backend.schema import (
    Document,
    DocumentVersion,
    Quote,
    QuoteItem,
    Report,
    ReportSection,
)

from ..base import BaseRepository
from .documents import InvalidTransitionError


# Versiones que se conservan por documento; al pasar el tope se poda la más
# antigua (incluida la v1). version_num sigue creciendo y nunca se reutiliza.
MAX_VERSIONS = 20


class DocumentVersionRepository(BaseRepository[DocumentVersion]):
    model = DocumentVersion

    def latest_snapshot(self, document_id: int) -> dict | None:
        """Último snapshot del documento ya decodificado (None si no tiene)."""
        raw = (
            self._session.query(DocumentVersion.snapshot_json)
            .filter(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version_num.desc())
            .limit(1)
            .scalar()
        )
        return json.loads(raw) if raw else None

    def save_snapshot(self, document_id: int, snapshot_json: str) -> DocumentVersion:
        max_ver = (
            self._session.query(func.max(DocumentVersion.version_num))
            .filter(DocumentVersion.document_id == document_id)
            .scalar()
        ) or 0
        version = DocumentVersion(
            document_id=document_id,
            version_num=max_ver + 1,
            snapshot_json=snapshot_json,
        )
        self._session.add(version)
        self._session.flush()
        self._prune(document_id)
        return version

    def _prune(self, document_id: int) -> None:
        keep = (
            self._session.query(DocumentVersion.version_num)
            .filter(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version_num.desc())
            .limit(MAX_VERSIONS)
            .subquery()
        )
        self._session.query(DocumentVersion).filter(
            DocumentVersion.document_id == document_id,
            DocumentVersion.version_num.notin_(keep.select()),
        ).delete(synchronize_session=False)
        self._session.flush()

    def list_versions(self, document_id: int) -> list[DocumentVersion]:
        return (
            self._session.query(DocumentVersion)
            .filter(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version_num.desc())
            .all()
        )

    def get_snapshot(self, document_id: int, version_num: int) -> DocumentVersion:
        obj = (
            self._session.query(DocumentVersion)
            .filter(
                DocumentVersion.document_id == document_id,
                DocumentVersion.version_num == version_num,
            )
            .one_or_none()
        )
        if obj is None:
            raise NoResultFound(
                f"DocumentVersion document_id={document_id} version_num={version_num} not found"
            )
        return obj

    def restore(self, document_id: int, version_num: int) -> Document:
        dv = self.get_snapshot(document_id, version_num)
        snap = json.loads(dv.snapshot_json)

        doc = self._session.get(Document, document_id)
        if doc is None:
            raise NoResultFound(f"Document id={document_id} not found")
        # Restaurar solo en Borrador: un documento finalizado o enviado no vuelve atrás.
        if doc.status != "Borrador":
            raise InvalidTransitionError(doc.status, "Borrador", action="restaurar una versión de")

        doc.updated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        if "quote" in snap:
            q_data = snap["quote"]
            quote = self._session.get(Quote, document_id)
            if quote:
                quote.issue_date = q_data["issue_date"]
                obs_json = q_data.get("observations_json")
                if isinstance(obs_json, str):
                    try:
                        obs_tree = json.loads(obs_json)
                    except ValueError:
                        obs_tree = None
                else:
                    obs_tree = obs_json
                    if obs_json is not None:
                        obs_json = json.dumps(obs_json, ensure_ascii=False)
                # Snapshots anteriores a f7a8b9c0d1e2 no traen el texto plano.
                quote.observations = q_data.get("observations") or observations_plain_text(obs_tree)
                quote.observations_json = obs_json
                # Snapshots anteriores a show_iva no lo guardaban: se asume IVA activo.
                quote.show_iva = bool(q_data.get("show_iva", True))
                quote.neto = q_data["neto"]
                quote.iva = q_data["iva"]
                quote.total = q_data["total"]
            self._session.query(QuoteItem).filter(
                QuoteItem.document_id == document_id
            ).delete()
            for item in snap.get("items", []):
                self._session.add(QuoteItem(
                    document_id=document_id,
                    position=item["position"],
                    quantity=item["quantity"],
                    description=item["description"],
                    unit_price=item["unit_price"],
                    subtotal=item["subtotal"],
                ))
        else:
            issue_date = (snap.get("report") or {}).get("issue_date")
            report = self._session.get(Report, document_id)
            if report is not None and issue_date:
                report.issue_date = issue_date
            self._session.query(ReportSection).filter(
                ReportSection.document_id == document_id
            ).delete()
            _insert_sections(self._session, _as_tree(snap.get("sections", [])), document_id)

        self._session.flush()
        return doc


def _as_tree(sections: list[dict]) -> list[dict]:
    """Secciones del snapshot como árbol con ``children``.

    Los snapshots nuevos ya vienen anidados. Los antiguos (``version`` 1) son una
    lista plana con ``id``/``parent_id`` de la BD de ese momento: se rearma el
    árbol con esos IDs (solo para enlazar; nunca se reutilizan al insertar)."""
    if not any("parent_id" in s for s in sections):
        return sections
    nodes = {s["id"]: {**s, "children": []} for s in sections if "id" in s}
    roots = []
    for s in sections:
        node = nodes.get(s.get("id"), {**s, "children": []})
        parent = nodes.get(s.get("parent_id"))
        (parent["children"] if parent is not None else roots).append(node)
    return roots


def _insert_sections(
    session: Session,
    sections: list[dict],
    document_id: int,
    parent_id: int | None = None,
) -> None:
    for s in sorted(sections, key=lambda x: x["position"]):
        section = ReportSection(
            document_id=document_id,
            parent_id=parent_id,
            title=s["title"],
            content=s.get("content"),
            content_json=s.get("content_json"),
            position=s["position"],
        )
        session.add(section)
        session.flush()
        if s.get("children"):
            _insert_sections(session, s["children"], document_id, section.id)
