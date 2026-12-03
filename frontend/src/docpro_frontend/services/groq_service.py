from __future__ import annotations

import logging
from dataclasses import dataclass, field

from groq import Groq
from groq import (
    AuthenticationError, APIConnectionError, APIStatusError, APITimeoutError, RateLimitError,
)

from docpro_backend.services import report_import
from docpro_backend.services.report_import import ImportedReport, ReportImportError
from docpro_frontend.services.network import is_online

log = logging.getLogger(__name__)

# Modelos que ofrece Ajustes (en este orden) y orden de respaldo: si el elegido
# falla, se prueban los demás de más capaz a menos, sin avisar al usuario; el
# que responde queda como elegido (``groq_settings.remember_model``).
MODELS = ("llama-3.1-8b-instant", "llama-3.3-70b-versatile", "openai/gpt-oss-120b")
DEFAULT_MODEL = "llama-3.3-70b-versatile"
_FALLBACK_ORDER = ("llama-3.3-70b-versatile", "openai/gpt-oss-120b", "llama-3.1-8b-instant")

_SYSTEM_PROMPT = (
    "Eres un asistente de redacción técnica en español. "
    "Mejora el siguiente texto para que sea claro, formal y profesional, "
    "sin cambiar su significado ni agregar información nueva. "
    "Devuelve únicamente el texto mejorado, sin explicaciones."
)
IMPROVE_TIMEOUT_S = 60
_ABORT = object()
_RETRY = object()


def resolve_model(model: str | None) -> str:
    """Modelo guardado → uno de ``MODELS`` (uno antiguo o desconocido → el por defecto)."""
    return model if model in MODELS else DEFAULT_MODEL


def model_chain(model: str | None) -> list[str]:
    """El modelo elegido primero y luego el resto en orden de respaldo."""
    first = resolve_model(model)
    return [first] + [m for m in _FALLBACK_ORDER if m != first]


def _model_options(model: str) -> dict:
    """gpt-oss razona antes de responder y eso gasta tokens de la respuesta:
    se pide razonamiento bajo para que no la deje vacía o cortada."""
    return {"reasoning_effort": "low"} if model.startswith("openai/gpt-oss") else {}


def _describe(exc: Exception) -> str:
    """Detalle de un error de Groq para el log (código HTTP y mensaje)."""
    if isinstance(exc, APIStatusError):
        info = _error_info(exc)
        message = info.get("message") or str(exc)
        return f"HTTP {exc.status_code}: {message}"
    return f"{type(exc).__name__}: {exc}"


def _call_once(text: str, api_key: str, model: str) -> object:
    try:
        resp = Groq(api_key=api_key, max_retries=0, timeout=IMPROVE_TIMEOUT_S).chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
            temperature=0.3,
            max_tokens=1024,
            **_model_options(model),
        )
        content = resp.choices[0].message.content
        if content and content.strip():
            return content.strip()
        log.warning("Groq %s: respuesta vacía; se prueba otro modelo", model)
        return _RETRY
    except AuthenticationError:
        return _ABORT
    except APITimeoutError as exc:
        log.warning("Groq %s falló (%s); se prueba otro modelo", model, _describe(exc))
        return _RETRY
    except APIConnectionError:
        return _ABORT
    except APIStatusError as exc:
        log.warning("Groq %s falló (%s); se prueba otro modelo", model, _describe(exc))
        return _RETRY
    except Exception:
        log.exception("Groq %s: error inesperado", model)
        return _ABORT


class GroqService:
    def validate(self, api_key: str, model: str) -> tuple[bool, str]:
        """Returns (ok, message). Calls models.list() as a cheap auth check."""
        if not api_key.strip():
            return False, "La API key no puede estar vacía"
        try:
            Groq(api_key=api_key).models.list()
            return True, "API key válida"
        except AuthenticationError:
            return False, "API key inválida"
        except APIConnectionError:
            return False, "Sin conexión a internet"
        except APIStatusError as e:
            return False, f"Error {e.status_code}"
        except Exception as e:
            return False, str(e)

    def improve_text(
        self, text: str, api_key: str, model: str
    ) -> tuple[str | None, str | None]:
        """Returns (improved_text, actual_model_used). Both None on any failure.
        Si un modelo falla (límite de uso, no disponible, timeout, respuesta
        vacía) se prueba el siguiente de ``model_chain``; sin key, sin conexión
        o con key inválida no se insiste."""
        if not api_key or not text.strip():
            return None, None
        if not is_online("api.groq.com"):
            return None, None
        for candidate in model_chain(model):
            result = _call_once(text, api_key, candidate)
            if result is _ABORT:
                return None, None
            if result is not _RETRY:
                return result, candidate  # type: ignore[return-value]
        return None, None

    def structure_report(self, text: str, api_key: str, model: str) -> "StructureResult":
        """Ver ``structure_report`` (módulo). Lanza ``StructureError``."""
        return structure_report(text, api_key, model)


# ── Importar informe desde texto libre ───────────────────────────────────────

STRUCTURE_MAX_TOKENS = 8192
STRUCTURE_TEMPERATURE = 0.1
# «Reintentar» en la revisión: algo más de variación para obtener otra lectura
# del mismo texto (con 0,1 saldría casi igual).
STRUCTURE_RETRY_TEMPERATURE = 0.5
STRUCTURE_TIMEOUT_S = 120


class StructureError(Exception):
    """Falla de ``structure_report`` con un mensaje para el usuario.

    ``kind``: ``input`` (texto vacío o largo), ``no_key``, ``offline``, ``auth``,
    ``timeout``, ``rate_limit``, ``too_long`` (respuesta cortada), ``invalid``
    (JSON inválido tras el reintento) o ``unavailable`` (modelo no disponible).
    ``auth`` y ``offline`` cortan la cadena de modelos; el resto pasa al siguiente.
    """

    def __init__(self, kind: str, message: str, retry_after: int | None = None,
                 detail: str = ""):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retry_after = retry_after
        self.detail = detail  # para el log (código HTTP y mensaje de Groq)


@dataclass
class StructureResult:
    model: str
    report: ImportedReport | None = None
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    rate_limit: dict[str, str] = field(default_factory=dict)  # cabeceras x-ratelimit-*
    raw: str = ""

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class _Reply:
    content: str
    finish_reason: str | None
    prompt_tokens: int
    completion_tokens: int
    headers: dict[str, str]


class _InvalidOutput(Exception):
    """La IA respondió, pero el JSON no sirve (``raw`` es lo que generó)."""

    def __init__(self, raw: str, error: str):
        super().__init__(error)
        self.raw = raw
        self.error = error


def _error_info(exc: APIStatusError) -> dict:
    body = exc.body if isinstance(exc.body, dict) else {}
    inner = body.get("error")
    return inner if isinstance(inner, dict) else body


def _retry_after(exc: APIStatusError) -> int | None:
    try:
        return max(1, round(float(exc.response.headers.get("retry-after"))))
    except (TypeError, ValueError):
        return None


def _rate_limit_message(seconds: int | None) -> str:
    base = "Se alcanzó el límite de uso de Groq."
    if seconds is None:
        return base + " Espera un momento e inténtalo de nuevo."
    wait = f"{seconds} s" if seconds < 120 else f"{round(seconds / 60)} min"
    return f"{base} Inténtalo de nuevo en {wait}."


def _structure_call(api_key: str, model: str, messages: list[dict],
                    temperature: float = STRUCTURE_TEMPERATURE) -> _Reply:
    """Una llamada en modo JSON. Sin reintentos del SDK: ante un 429 se pasa
    al siguiente modelo en vez de esperar."""
    client = Groq(api_key=api_key, max_retries=0, timeout=STRUCTURE_TIMEOUT_S)
    try:
        raw = client.chat.completions.with_raw_response.create(
            model=model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=temperature,
            max_tokens=STRUCTURE_MAX_TOKENS,
            **_model_options(model),
        )
    except APIStatusError as exc:
        info = _error_info(exc)
        if exc.status_code == 400 and info.get("code") == "json_validate_failed":
            raise _InvalidOutput(str(info.get("failed_generation") or ""),
                                 "El JSON generado no es válido.") from None
        raise
    resp = raw.parse()
    choice = resp.choices[0]
    usage = getattr(resp, "usage", None)
    return _Reply(
        content=choice.message.content or "",
        finish_reason=getattr(choice, "finish_reason", None),
        prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
        completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
        headers={k: v for k, v in raw.headers.items() if k.lower().startswith("x-ratelimit")},
    )


def structure_report(text: str, api_key: str, model: str,
                     temperature: float = STRUCTURE_TEMPERATURE) -> StructureResult:
    """Texto libre → ``StructureResult`` con el informe interpretado y normalizado.

    Modo JSON (``json_object``: los modelos Llama no admiten JSON Schema
    estricto) + validación en Python. Si el JSON no sirve, un reintento con el
    error. Si un modelo falla (límite de uso, no disponible, timeout, JSON
    inválido o respuesta cortada), se prueba el siguiente de ``model_chain`` sin
    avisar; ``result.model`` dice cuál respondió. Lanza ``StructureError`` si
    fallan todos o si el problema no es del modelo (key, conexión, texto).
    Nunca devuelve un JSON cortado.
    """
    try:
        text = report_import.validate_input(text)
    except ReportImportError as exc:
        raise StructureError("input", str(exc)) from None
    if not (api_key or "").strip():
        raise StructureError("no_key", "No hay una API key de Groq guardada. "
                                       "Ve a Configuración → IA · Groq para añadirla.")
    if not is_online("api.groq.com"):
        raise StructureError("offline", "Sin conexión a internet.")

    errors: list[StructureError] = []
    for candidate in model_chain(model):
        try:
            return _structure_with(candidate, text, api_key, temperature)
        except StructureError as exc:
            if exc.kind in ("auth", "offline"):
                raise
            log.warning("Groq %s falló al importar (%s: %s); se prueba otro modelo",
                        candidate, exc.kind, exc.detail or exc.message)
            errors.append(exc)
    raise _final_error(errors)


def _final_error(errors: list[StructureError]) -> StructureError:
    """Error a mostrar cuando fallaron todos los modelos: si alguno llegó al
    límite de uso, cuánto esperar (lo más útil); si no, el del modelo elegido."""
    limited = [e for e in errors if e.kind == "rate_limit"]
    if limited:
        waits = [e.retry_after for e in limited if e.retry_after]
        seconds = min(waits) if waits else None
        return StructureError("rate_limit", _rate_limit_message(seconds), seconds)
    first = errors[0]
    if first.kind == "unavailable":
        code = first.detail.split(":")[0] if first.detail else ""
        suffix = f" ({code})" if code else ""
        return StructureError("unavailable",
                              f"Ningún modelo de Groq respondió. Inténtalo más tarde{suffix}.",
                              detail=first.detail)
    return first


def _structure_with(model: str, text: str, api_key: str,
                    temperature: float = STRUCTURE_TEMPERATURE) -> StructureResult:
    """Un modelo: llamada + un reintento si el JSON no sirve. Traduce los
    errores del SDK a ``StructureError``."""
    result = StructureResult(model=model)
    messages = report_import.build_messages(text)
    try:
        for attempt in range(2):
            result.calls += 1
            try:
                reply = _structure_call(api_key, model, messages, temperature)
            except _InvalidOutput as bad:
                raw, error = bad.raw, bad.error
            else:
                result.prompt_tokens += reply.prompt_tokens
                result.completion_tokens += reply.completion_tokens
                result.rate_limit = reply.headers or result.rate_limit
                result.raw = raw = reply.content
                if reply.finish_reason == "length":
                    raise StructureError(
                        "too_long",
                        "El texto es demasiado largo para procesarlo de una vez "
                        "(la respuesta se cortó). Divídelo e impórtalo por partes.",
                    )
                try:
                    result.report = report_import.process_response(raw, text)
                    return result
                except ReportImportError as exc:
                    error = str(exc)
            if attempt == 0:
                messages = report_import.build_retry_messages(text, raw, error)
        raise StructureError("invalid", f"La IA no devolvió un resultado válido: {error}")
    except AuthenticationError:
        raise StructureError("auth", "La API key de Groq no es válida.") from None
    except RateLimitError as exc:
        seconds = _retry_after(exc)
        raise StructureError("rate_limit", _rate_limit_message(seconds), seconds,
                             detail=_describe(exc)) from None
    except APITimeoutError as exc:
        raise StructureError("timeout", "Groq tardó demasiado en responder. Inténtalo de nuevo.",
                             detail=_describe(exc)) from None
    except APIConnectionError:
        raise StructureError("offline", "Sin conexión con Groq.") from None
    except APIStatusError as exc:
        raise StructureError("unavailable", "Groq no está disponible en este momento.",
                             detail=_describe(exc)) from None
