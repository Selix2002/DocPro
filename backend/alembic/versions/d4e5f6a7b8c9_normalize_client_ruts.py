"""normalize client RUTs to canonical format

Regla confirmada (sección 2 del plan de tests): el RUT se guarda en formato
canónico ``12.345.678-5`` (puntos, guion, K mayúscula). Solo cambia el formato:
los RUT con dígito verificador inválido se conservan tal cual (la interfaz los
marca), los que no parecen un RUT no se tocan, y si dos clientes quedaran con el
mismo RUT canónico el segundo se deja sin normalizar (no se fusionan clientes ni
se mueven documentos). El trigger ``fts_clients_au`` reindexa la búsqueda.

La lógica está copiada aquí a propósito: una migración no debe depender de
código de la app que pueda cambiar después.

Revision ID: d4e5f6a7b8c9
Revises: c2d3e4f5a6b7
Create Date: 2026-12-02
"""

from __future__ import annotations

import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c2d3e4f5a6b7"
branch_labels = None
depends_on = None

_LOOSE = re.compile(r"(\d+)-?([\dK])")


def _canonical(raw: str) -> str | None:
    m = _LOOSE.fullmatch(re.sub(r"[\s.]", "", raw or "").upper())
    if not m:
        return None
    return f"{int(m[1]):,}".replace(",", ".") + f"-{m[2]}"


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, rut FROM clients ORDER BY id")).fetchall()
    used = {rut for _, rut in rows}
    for client_id, rut in rows:
        canonical = _canonical(rut)
        if canonical is None or canonical == rut or canonical in used:
            continue
        bind.execute(
            sa.text("UPDATE clients SET rut = :rut WHERE id = :id"),
            {"rut": canonical, "id": client_id},
        )
        used.discard(rut)
        used.add(canonical)


def downgrade() -> None:
    # Solo cambió el formato; el formato original no se guarda.
    pass
