"""RUT chileno: formato canónico y dígito verificador (regla confirmada, sección 2
del plan de tests).

- Formato canónico: ``12.345.678-5`` (puntos de miles, guion, ``K`` mayúscula).
- ``normalize_rut`` acepta ``12345678-5``, ``123456785``, ``12.345.678-k`` o con
  espacios; si el texto no parece un RUT lo devuelve sin espacios y sin cambios.
- ``is_valid_rut`` exige un formato reconocible y el DV correcto (módulo 11).
  Los RUT nuevos con DV inválido se bloquean; los de clientes ya existentes se
  aceptan con aviso (eso lo decide la interfaz).
"""
from __future__ import annotations

import re

# Cuerpo con puntos bien agrupados o sin puntos; guion opcional antes del DV.
_STRICT = re.compile(r"(?P<body>\d{1,3}(?:\.\d{3})+|\d+)-?(?P<dv>[\dkK])")
_LOOSE = re.compile(r"(?P<body>\d+)-?(?P<dv>[\dK])")


def compute_dv(body: int | str) -> str:
    """Dígito verificador (módulo 11) del cuerpo numérico: ``'0'``–``'9'`` o ``'K'``."""
    total, factor = 0, 2
    for digit in reversed(str(int(body))):
        total += int(digit) * factor
        factor = 2 if factor == 7 else factor + 1
    dv = 11 - total % 11
    return {11: "0", 10: "K"}.get(dv, str(dv))


def _split(raw: str) -> tuple[int, str] | None:
    compact = re.sub(r"[\s.]", "", raw or "").upper()
    m = _LOOSE.fullmatch(compact)
    if not m:
        return None
    return int(m["body"]), m["dv"]


def normalize_rut(raw: str) -> str:
    """``'12345678-5'`` / ``'123456785'`` / ``'12.345.678-k'`` → ``'12.345.678-5'`` / ``'…-K'``."""
    parts = _split(raw)
    if parts is None:
        return (raw or "").strip()
    body, dv = parts
    return f"{body:,}".replace(",", ".") + f"-{dv}"


def is_valid_rut(raw: str) -> bool:
    """True si ``raw`` tiene formato de RUT y su DV es correcto."""
    text = (raw or "").strip()
    if not _STRICT.fullmatch(text):
        return False
    body, dv = _split(text)
    return body > 0 and compute_dv(body) == dv


def compact_rut(raw: str) -> str:
    """Solo dígitos y K (para buscar un RUT escrito en cualquier formato)."""
    return re.sub(r"[^0-9K]", "", (raw or "").upper())
