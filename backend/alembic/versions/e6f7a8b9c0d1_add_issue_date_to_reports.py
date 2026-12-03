"""add issue_date to reports

La fecha de emisión del informe (bug #13 del plan de tests) no se guardaba: el
PDF usaba ``documents.created_at`` y el editor mostraba la fecha de hoy al
reabrir. Los informes existentes quedan con la fecha de su ``created_at`` (lo
que ya mostraba su PDF), así que nada emitido cambia.

Revision ID: e6f7a8b9c0d1
Revises: d4e5f6a7b8c9
Create Date: 2026-12-02
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e6f7a8b9c0d1"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ADD COLUMN simple: no recrear la tabla (report_sections la referencia con CASCADE).
    op.add_column("reports", sa.Column("issue_date", sa.String(), nullable=True))
    op.execute(
        "UPDATE reports SET issue_date = ("
        "  SELECT substr(d.created_at, 1, 10) FROM documents d WHERE d.id = reports.document_id"
        ") WHERE issue_date IS NULL"
    )


def downgrade() -> None:
    op.drop_column("reports", "issue_date")
