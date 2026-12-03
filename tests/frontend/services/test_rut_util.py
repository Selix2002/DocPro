"""Utilidad de RUT (sección 2; formato canónico ``12.345.678-5``, supuesto 10.5).

``docpro_backend.services.rut.normalize_rut(str) -> str`` y
``docpro_backend.services.rut.is_valid_rut(str) -> bool``.
"""
from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.support import rut_util


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("12345678-5", "12.345.678-5"),
        ("123456785", "12.345.678-5"),
        ("12.345.678-5", "12.345.678-5"),
        ("12.345.678-k", "12.345.678-K"),
        (" 10000013-k ", "10.000.013-K"),
        ("7654321-6", "7.654.321-6"),
        ("1-9", "1-9"),
    ],
)
def test_fs70_normalize_to_canonical(raw, canonical):
    """FS-70: normaliza 12345678-5, 123456785, 12.345.678-5 y 12.345.678-k al formato canónico."""
    assert rut_util().normalize_rut(raw) == canonical


@pytest.mark.parametrize(
    ("rut", "valid"),
    [
        ("12.345.678-5", True),
        ("10.000.013-K", True),
        ("10.000.013-k", True),
        ("10.000.004-0", True),
        ("11.111.111-1", True),
        ("76.543.210-3", True),
        ("7.654.321-6", True),
        ("12.345.678-9", False),
        ("11.111.111-2", False),
        ("10.000.013-0", False),
        ("10.000.004-K", False),
        ("12.345.678", False),
        ("abc", False),
        ("", False),
    ],
)
def test_fs71_dv_modulo_11(rut, valid):
    """FS-71: DV módulo 11, incluidos K y 0; tabla de RUT válidos e inválidos."""
    assert rut_util().is_valid_rut(rut) is valid


_DV = st.sampled_from(list("0123456789Kk"))


@st.composite
def _rut_strings(draw):
    body = draw(st.integers(min_value=1, max_value=99_999_999))
    dv = draw(_DV)
    dotted = draw(st.booleans())
    dash = draw(st.booleans())
    body_s = f"{body:,}".replace(",", ".") if dotted else str(body)
    pad = draw(st.sampled_from(["", " "]))
    return f"{pad}{body_s}{'-' if dash else ''}{dv}{pad}"


@given(raw=_rut_strings())
def test_fs72_normalize_is_idempotent(raw):
    """FS-72 (hypothesis): normalizar(normalizar(x)) == normalizar(x)."""
    rut = rut_util()
    once = rut.normalize_rut(raw)
    assert rut.normalize_rut(once) == once


@pytest.mark.parametrize(("raw", "expected"), [("abc", "abc"), ("  SIN RUT ", "SIN RUT"), ("", ""), ("12-", "12-")])
def test_fs70_non_rut_text_is_returned_trimmed(raw, expected):
    """FS-70: un texto que no parece RUT no se inventa: se devuelve sin espacios y sin cambios."""
    assert rut_util().normalize_rut(raw) == expected
