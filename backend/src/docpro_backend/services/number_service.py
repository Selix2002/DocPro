"""Numeración de documentos (regla confirmada, sección 2 del plan de tests).

- El contador guardado en Ajustes (``quote_number`` / ``report_number``) es el
  PRÓXIMO número a asignar. Sin contador → 1.
- Si ese número ya existe, se asigna el primer libre ≥ contador. "Libre" mira
  todos los documentos, de cualquier tipo: ``documents.number`` es único, así que
  dos tipos con el mismo prefijo no pueden repetir número.
- Resetear el contador a N renombra con sufijo (``-A``, ``-B``…) los documentos
  de ese tipo con número ≥ N y el prefijo actual. Solo cambia
  ``documents.number``: snapshots, ``send_log`` y PDFs ya emitidos no se tocan.
"""
import re
from itertools import count, product
from string import ascii_uppercase

from sqlalchemy.orm import Session

from docpro_backend.repositories.config.settings import SettingRepository
from docpro_backend.schema.documents.documents import Document

_COUNTER_KEYS = {
    "quote":  "quote_number",
    "report": "report_number",
}
_PREFIX_KEYS = {
    "quote":  "quote_prefix",
    "report": "report_prefix",
}
_DEFAULT_PREFIXES = {
    "quote":  "COT-",
    "report": "IT-",
}


def get_prefix(session: Session, doc_type: str) -> str:
    return SettingRepository(session).get_or_none(_PREFIX_KEYS[doc_type]) or _DEFAULT_PREFIXES[doc_type]


def get_counter(session: Session, doc_type: str) -> int:
    """El contador guardado (próximo número); ausente o inválido → 1."""
    raw = SettingRepository(session).get_or_none(_COUNTER_KEYS[doc_type])
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return 1


def format_number(prefix: str, n: int) -> str:
    return f"{prefix}{n:04d}"


def _taken_numbers(session: Session) -> set[str]:
    return {num for (num,) in session.query(Document.number).all()}


def _first_free(session: Session, doc_type: str) -> tuple[str, int]:
    prefix = get_prefix(session, doc_type)
    taken = _taken_numbers(session)
    for n in count(get_counter(session, doc_type)):
        number = format_number(prefix, n)
        if number not in taken:
            return number, n
    raise AssertionError("unreachable")


def next_number(session: Session, doc_type: str) -> str:
    """Asigna el próximo número (primer libre ≥ contador) y deja el contador en el siguiente."""
    number, n = _first_free(session, doc_type)
    SettingRepository(session).set(_COUNTER_KEYS[doc_type], str(n + 1))
    return number


def preview_next_number(session: Session, doc_type: str) -> str:
    """Lo que asignará ``next_number``, sin consumirlo."""
    return _first_free(session, doc_type)[0]


def preview_next_value(session: Session, doc_type: str) -> int:
    """Parte numérica de ``preview_next_number`` (lo que Ajustes muestra en el contador)."""
    return _first_free(session, doc_type)[1]


def sync_counter(session: Session, doc_type: str, used_number: str) -> None:
    """Tras usar un número manual N ≥ contador, el contador pasa a N + 1.
    Números con sufijo (``COT-0003-A``) o sin dígitos finales no lo mueven."""
    m = re.search(r"(\d+)$", used_number)
    if not m:
        return
    n = int(m.group(1))
    if n >= get_counter(session, doc_type):
        SettingRepository(session).set(_COUNTER_KEYS[doc_type], str(n + 1))


def _unsuffixed(session: Session, doc_type: str, prefix: str) -> list[tuple[Document, int]]:
    """Documentos del tipo con número ``<prefix><dígitos>`` (sin sufijo), con su valor."""
    rx = re.compile(rf"{re.escape(prefix)}(\d+)")
    docs = session.query(Document).filter(Document.type == doc_type).all()
    return [(d, int(m.group(1))) for d in docs if (m := rx.fullmatch(d.number))]


def numbers_to_rename(session: Session, doc_type: str, value: int, prefix: str | None = None) -> list[str]:
    """Números que ``reset_counter(value)`` renombraría, en orden. ``prefix`` permite
    consultar con un prefijo aún no guardado (por defecto, el de Ajustes)."""
    prefix = get_prefix(session, doc_type) if prefix is None else prefix
    return [d.number for d, n in sorted(_unsuffixed(session, doc_type, prefix), key=lambda x: x[1]) if n >= value]


def max_existing_value(session: Session, doc_type: str) -> int:
    """Mayor número sin sufijo del tipo con el prefijo actual (0 si no hay)."""
    prefix = get_prefix(session, doc_type)
    return max((n for _, n in _unsuffixed(session, doc_type, prefix)), default=0)


def _suffixes():
    for size in count(1):
        for letters in product(ascii_uppercase, repeat=size):
            yield "".join(letters)


def reset_counter(session: Session, doc_type: str, value: int = 1) -> list[tuple[str, str]]:
    """Fija el contador en ``value`` y renombra con sufijo los documentos del tipo
    con número ≥ ``value``. Devuelve los pares ``(viejo, nuevo)`` renombrados."""
    value = max(1, int(value))
    prefix = get_prefix(session, doc_type)
    taken = _taken_numbers(session)
    renamed: list[tuple[str, str]] = []
    for doc, n in sorted(_unsuffixed(session, doc_type, prefix), key=lambda x: x[1]):
        if n < value:
            continue
        new = next(f"{doc.number}-{s}" for s in _suffixes() if f"{doc.number}-{s}" not in taken)
        taken.add(new)
        renamed.append((doc.number, new))
        doc.number = new
    session.flush()
    SettingRepository(session).set(_COUNTER_KEYS[doc_type], str(value))
    return renamed
