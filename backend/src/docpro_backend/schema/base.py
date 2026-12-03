from sqlalchemy import text
from sqlalchemy.orm import DeclarativeBase

# Default de las columnas de fecha: UTC ISO 8601 con ``Z`` (como ``utc_now()``
# de los repositorios). Un ``server_default="CURRENT_TIMESTAMP"`` (string)
# generaba el literal ``'CURRENT_TIMESTAMP'``; corregido en f7a8b9c0d1e2.
UTC_NOW_DEFAULT = text("(strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))")


class Base(DeclarativeBase):
    pass
