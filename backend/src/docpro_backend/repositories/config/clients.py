from sqlalchemy import func
from sqlalchemy.exc import NoResultFound
from sqlalchemy.orm import Session

from docpro_backend.schema import Client
from docpro_backend.services.rut import compact_rut, normalize_rut

from ..base import BaseRepository


class ClientRepository(BaseRepository[Client]):
    model = Client

    def get_by_rut(self, rut: str) -> Client:
        """Busca por RUT escrito en cualquier formato (se compara el canónico; si no
        está, se compara sin puntos ni guion por si quedó un dato antiguo sin normalizar)."""
        obj = self._session.query(Client).filter(Client.rut == normalize_rut(rut)).one_or_none()
        if obj is None and (compact := compact_rut(rut)):
            stored = func.replace(func.replace(func.upper(Client.rut), ".", ""), "-", "")
            obj = self._session.query(Client).filter(stored == compact).first()
        if obj is None:
            raise NoResultFound(f"Client rut={rut} not found")
        return obj

    def list_all(self) -> list[Client]:
        return self._session.query(Client).order_by(Client.name).all()

    def create(
        self,
        rut: str,
        name: str,
        address: str | None = None,
        email: str | None = None,
        phone: str | None = None,
    ) -> Client:
        client = Client(rut=normalize_rut(rut), name=name, address=address,
                        email=email, phone=phone)
        self._session.add(client)
        self._session.flush()
        return client

    def update(self, id: int, **kwargs: str | None) -> Client:
        client = self.get_by_id(id)
        if kwargs.get("rut"):
            kwargs["rut"] = normalize_rut(kwargs["rut"])
        for key, value in kwargs.items():
            setattr(client, key, value)
        self._session.flush()
        return client
