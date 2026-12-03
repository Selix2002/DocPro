"""zero iva on quotes with show_iva off

Regla confirmada (sección 2 del plan de tests): con el IVA desactivado no se
guarda IVA; ``iva = 0`` y ``total = neto``. Hasta v1.0.6 se guardaba el 19 %
igualmente. El PDF ya mostraba IVA 0 y TOTAL = Neto, así que esto solo alinea la
BD con lo que se emitió. Las cotizaciones con IVA activo no se tocan.

Revision ID: c2d3e4f5a6b7
Revises: b1c2d3e4f5a6
Create Date: 2026-12-02
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "c2d3e4f5a6b7"
down_revision: Union[str, Sequence[str], None] = "b1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE quotes SET iva = 0, total = neto "
        "WHERE show_iva = 0 AND (iva != 0 OR total != neto)"
    )


def downgrade() -> None:
    # Migración de datos sin vuelta atrás: el IVA descartado no se reconstruye.
    pass
