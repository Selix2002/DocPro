"""Importar informe: llamada a Groq (``groq_service.structure_report``) con
Groq simulado. IDs IM-11 a IM-16, catálogo en ``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

MODEL = "llama-3.3-70b-versatile"
FALLBACK = "openai/gpt-oss-120b"
LAST = "llama-3.1-8b-instant"
CHAIN = [MODEL, FALLBACK, LAST]
DATA = Path(__file__).resolve().parents[2] / "data" / "report_import"
SOURCE = (DATA / "ejemplo.md").read_text(encoding="utf-8")
EXPECTED = (DATA / "ejemplo_esperado.json").read_text(encoding="utf-8")


def _structure(text=SOURCE, key="gsk_x", model=MODEL):
    from docpro_frontend.services.groq_service import GroqService

    return GroqService().structure_report(text, key, model)


def _error(**kw):
    from docpro_frontend.services.groq_service import StructureError

    with pytest.raises(StructureError) as exc:
        _structure(**kw)
    return exc.value


def test_im11_success_json_mode_and_result(fake_groq, online):
    """IM-11: una llamada en modo JSON (temperatura 0,1, 8192 tokens, sin
    reintentos del SDK) con el prompt del importador; devuelve el informe
    normalizado, el modelo, los tokens y las cabeceras de límite de uso."""
    from docpro_backend.services.report_import import SYSTEM_PROMPT

    fake_groq.default_reply = fake_groq.Reply(EXPECTED, prompt_tokens=3000, completion_tokens=2500)
    result = _structure()

    assert result.model == MODEL and result.calls == 1
    assert result.total_tokens == 5500
    assert result.rate_limit == {"x-ratelimit-limit-tokens": "12000"}
    assert result.report.sections[-1]["title"] == "Alcance del informe"
    assert result.report.all_warnings() == []
    (call,) = fake_groq.calls
    assert call["kwargs"] == {"response_format": {"type": "json_object"},
                              "temperature": 0.1, "max_tokens": 8192}
    assert call["client_kwargs"]["max_retries"] == 0
    assert call["messages"] == [{"role": "system", "content": SYSTEM_PROMPT},
                                {"role": "user", "content": SOURCE.strip()}]


@pytest.mark.parametrize("text, key, online_state, kind", [
    ("   ", "gsk_x", True, "input"),
    ("x" * 30_001, "gsk_x", True, "input"),
    ("texto", "", True, "no_key"),
    ("texto", "gsk_x", False, "offline"),
])
def test_im12_preconditions_fail_without_calling_api(fake_groq, monkeypatch, text, key,
                                                     online_state, kind):
    """IM-12: texto vacío o largo, sin key o sin conexión → error específico y
    ninguna llamada."""
    from tests.conftest import _patch_online

    _patch_online(monkeypatch, online_state)
    assert _error(text=text, key=key).kind == kind
    assert fake_groq.calls == []


def test_im13_invalid_json_retries_once_with_the_error(fake_groq, online):
    """IM-13: JSON inválido → un reintento que devuelve a la IA su respuesta y
    el error; si el segundo sirve, se usa."""
    fake_groq.replies[MODEL] = ["no es json", EXPECTED]
    result = _structure()

    assert result.calls == 2 and result.model == MODEL
    retry = fake_groq.calls[1]["messages"]
    assert [m["role"] for m in retry] == ["system", "user", "assistant", "user"]
    assert retry[2]["content"] == "no es json"
    assert "No es JSON válido" in retry[3]["content"]


def test_im13b_invalid_twice_falls_back_to_next_model(fake_groq, online):
    """IM-13: dos respuestas fuera del esquema del mismo modelo → se prueba el
    siguiente (sin avisar); si todos fallan → ``invalid``."""
    fake_groq.replies[MODEL] = ['{"secciones": {}}']
    fake_groq.replies[FALLBACK] = EXPECTED
    result = _structure()
    assert result.model == FALLBACK
    assert [c["model"] for c in fake_groq.calls] == [MODEL, MODEL, FALLBACK]

    fake_groq.calls.clear()
    fake_groq.default_reply = '{"secciones": {}}'
    fake_groq.replies.clear()
    err = _error()
    assert err.kind == "invalid" and '"secciones"' in err.message
    assert [c["model"] for c in fake_groq.calls] == [MODEL, MODEL, FALLBACK, FALLBACK, LAST, LAST]


def test_im13c_json_validate_failed_counts_as_invalid_output(fake_groq, online):
    """IM-13: el 400 ``json_validate_failed`` de Groq se trata como respuesta
    inválida: se reintenta con lo generado."""
    fake_groq.replies[MODEL] = [fake_groq.json_validate_error('{"secciones": ['), EXPECTED]
    result = _structure()
    assert result.calls == 2
    assert fake_groq.calls[1]["messages"][2]["content"] == '{"secciones": ['


def test_im14_truncated_response_is_never_applied(fake_groq, online):
    """IM-14: ``finish_reason == "length"`` nunca se aplica: se prueba otro
    modelo; si a todos se les corta → ``too_long``."""
    fake_groq.default_reply = fake_groq.Reply(EXPECTED[:200], finish_reason="length")
    err = _error()
    assert err.kind == "too_long" and "demasiado largo" in err.message
    assert [c["model"] for c in fake_groq.calls] == CHAIN

    fake_groq.calls.clear()
    fake_groq.replies[LAST] = EXPECTED
    assert _structure().model == LAST


@pytest.mark.parametrize("retry_after, fragment, seconds", [
    ("42", "42 s", 42), ("600", "10 min", 600), (None, "Espera un momento", None),
])
def test_im15_rate_limit_falls_back_then_reports_wait(fake_groq, online, retry_after,
                                                      fragment, seconds):
    """IM-15: 429 → se prueba el siguiente modelo sin esperar; si todos están
    limitados → mensaje con la espera más corta (``retry-after``)."""
    fake_groq.default_reply = fake_groq.rate_limit_error(retry_after)
    fake_groq.replies[LAST] = fake_groq.rate_limit_error(
        str(int(retry_after) * 2) if retry_after else None)
    err = _error()
    assert err.kind == "rate_limit" and fragment in err.message
    assert err.retry_after == seconds
    assert [c["model"] for c in fake_groq.calls] == CHAIN

    fake_groq.calls.clear()
    fake_groq.replies[FALLBACK] = EXPECTED
    assert _structure().model == FALLBACK


@pytest.mark.parametrize("error, kind", [("auth_error", "auth"), ("connection_error", "offline")])
def test_im16_auth_or_connection_abort(fake_groq, online, error, kind):
    """IM-16: key inválida o sin conexión → error específico sin probar otro
    modelo (ninguno funcionaría)."""
    fake_groq.default_reply = getattr(fake_groq, error)()
    assert _error().kind == kind
    assert len(fake_groq.calls) == 1


def test_im16b_unavailable_model_falls_back(fake_groq, online, caplog):
    """IM-16: 404 (modelo no disponible), 5xx o timeout → siguiente modelo; el
    log registra el detalle de Groq. Si todos fallan → ``unavailable`` con el
    código del modelo elegido. gpt-oss recibe ``reasoning_effort="low"``."""
    import logging

    fake_groq.replies[MODEL] = fake_groq.status_error(404)
    fake_groq.replies[FALLBACK] = fake_groq.timeout_error()
    fake_groq.replies[LAST] = EXPECTED
    with caplog.at_level(logging.WARNING, logger="docpro_frontend.services.groq_service"):
        assert _structure().model == LAST
    assert [c["model"] for c in fake_groq.calls] == CHAIN
    assert fake_groq.calls[1]["kwargs"]["reasoning_effort"] == "low"
    assert "reasoning_effort" not in fake_groq.calls[2]["kwargs"]
    assert "HTTP 404" in caplog.text and "llama-3.3-70b-versatile" in caplog.text

    fake_groq.calls.clear()
    fake_groq.replies[LAST] = fake_groq.status_error(503)
    err = _error()
    assert err.kind == "unavailable" and "Ningún modelo" in err.message and "HTTP 404" in err.message


def test_im16e_chain_starts_from_selected_model(fake_groq, online):
    """IM-16: la cadena parte del modelo elegido; uno antiguo o desconocido
    (``groq/compound-mini``) se reemplaza por el por defecto."""
    from docpro_frontend.services.groq_service import model_chain

    assert model_chain(LAST) == [LAST, MODEL, FALLBACK]
    assert model_chain(FALLBACK) == [FALLBACK, MODEL, LAST]
    assert model_chain("groq/compound-mini") == CHAIN
    fake_groq.default_reply = EXPECTED
    assert _structure(model="groq/compound-mini").model == MODEL


def test_im16c_improve_text_unaffected(fake_groq, online):
    """IM-16: «Mejorar redacción» sigue igual con el fake extendido."""
    from docpro_frontend.services.groq_service import GroqService

    fake_groq.default_reply = "Mejorado."
    assert GroqService().improve_text("x", "gsk_x", MODEL) == ("Mejorado.", MODEL)
    assert "response_format" not in fake_groq.calls[0]["kwargs"]


def test_im16d_empty_reply_is_invalid(fake_groq, online):
    """IM-16: respuesta vacía → reintento, luego los otros modelos y ``invalid``."""
    fake_groq.default_reply = ""
    assert _error().kind == "invalid"
