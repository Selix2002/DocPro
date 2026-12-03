"""Groq (FS-80 a FS-82), Gmail (FS-83, FS-84) y red / mailto (FS-85)."""
from __future__ import annotations

import base64
import email
import json
from email.header import decode_header, make_header
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


MODEL = "llama-3.3-70b-versatile"


# ── FS-80 ───────────────────────────────────────────────────────────────────

def test_fs80_offline_returns_none_without_calling_api(fake_groq, offline):
    """FS-80: sin conexión → (None, None) y no se llama a la API."""
    from docpro_frontend.services.groq_service import GroqService

    assert GroqService().improve_text("Texto a mejorar", "gsk_x", MODEL) == (None, None)
    assert fake_groq.calls == []


def test_fs80_online_sends_whole_text_with_system_prompt(fake_groq, online):
    """FS-80: online → envía el texto completo como mensaje de usuario y devuelve
    (texto mejorado, modelo usado)."""
    from docpro_frontend.services.groq_service import GroqService

    fake_groq.default_reply = "  Texto mejorado.  "
    text = "Se cambio la bomba.\nSe probo el equipo y funciona."
    assert GroqService().improve_text(text, "gsk_x", MODEL) == ("Texto mejorado.", MODEL)
    (call,) = fake_groq.calls
    assert call["api_key"] == "gsk_x" and call["model"] == MODEL
    assert call["messages"][0]["role"] == "system" and "español" in call["messages"][0]["content"]
    assert call["messages"][1] == {"role": "user", "content": text}


def test_fs80_button_uses_whole_field_text(qtbot, fake_groq, online, sync_pool, db_engine, enc_dir):
    """FS-80: el botón "Mejorar redacción" envía todo el texto del campo, aunque
    haya una selección parcial."""
    from PySide6.QtGui import QTextCursor
    from PySide6.QtWidgets import QTextEdit

    from docpro_frontend.widgets.ai_improve_button import AiImproveButton

    enc_dir.save_groq_key("gsk_x")
    field = QTextEdit()
    qtbot.addWidget(field)
    field.setPlainText("Primera línea del informe.\nSegunda línea con más detalle.")
    cursor = field.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(7, QTextCursor.MoveMode.KeepAnchor)
    field.setTextCursor(cursor)
    button = AiImproveButton(field)
    qtbot.addWidget(button)

    button.click()
    (call,) = fake_groq.calls
    assert call["messages"][1]["content"] == "Primera línea del informe.\nSegunda línea con más detalle."
    assert field.toPlainText().startswith("Primera línea")  # no destructivo: el texto no cambia sin confirmar
    assert button.isEnabled()


# ── FS-81 ───────────────────────────────────────────────────────────────────

def test_fs81_status_error_falls_back_to_next_model(fake_groq, online):
    """FS-81: ``APIStatusError`` (404 modelo no disponible, 429, 5xx) o timeout →
    se prueba el siguiente modelo (70b → gpt-oss-120b → 8b), sin reintentos del SDK."""
    from docpro_frontend.services.groq_service import GroqService

    fake_groq.replies[MODEL] = fake_groq.status_error(404)
    fake_groq.replies["openai/gpt-oss-120b"] = fake_groq.timeout_error()
    fake_groq.replies["llama-3.1-8b-instant"] = "Texto del respaldo."
    assert GroqService().improve_text("x", "gsk_x", MODEL) == ("Texto del respaldo.", "llama-3.1-8b-instant")
    assert [c["model"] for c in fake_groq.calls] == [MODEL, "openai/gpt-oss-120b", "llama-3.1-8b-instant"]
    assert {c["client_kwargs"]["max_retries"] for c in fake_groq.calls} == {0}
    # gpt-oss razona: se pide razonamiento bajo; a los Llama no se les pasa.
    assert fake_groq.calls[1]["kwargs"]["reasoning_effort"] == "low"
    assert "reasoning_effort" not in fake_groq.calls[0]["kwargs"]


def test_fs81_all_models_fail_returns_none(fake_groq, online):
    """FS-81: si los tres modelos fallan → (None, None)."""
    from docpro_frontend.services.groq_service import GroqService

    fake_groq.default_reply = fake_groq.status_error(429)
    assert GroqService().improve_text("x", "gsk_x", MODEL) == (None, None)
    assert len(fake_groq.calls) == 3


@pytest.mark.parametrize("error", ["auth_error", "connection_error"])
def test_fs81_auth_or_connection_error_aborts(fake_groq, online, error):
    """FS-81: ``AuthenticationError`` (o error de conexión) → aborta sin probar otro modelo."""
    from docpro_frontend.services.groq_service import GroqService

    fake_groq.replies[MODEL] = getattr(fake_groq, error)()
    assert GroqService().improve_text("x", "gsk_x", MODEL) == (None, None)
    assert [c["model"] for c in fake_groq.calls] == [MODEL]


# ── FS-82 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("key", "error", "expected"),
    [
        ("   ", None, (False, "La API key no puede estar vacía")),
        ("gsk_mala", "auth_error", (False, "API key inválida")),
        ("gsk_x", "connection_error", (False, "Sin conexión a internet")),
        ("gsk_buena", None, (True, "API key válida")),
    ],
    ids=["vacia", "invalida", "sin-conexion", "valida"],
)
def test_fs82_validate(fake_groq, key, error, expected):
    """FS-82: validación de la API key: vacía, inválida, sin conexión y válida."""
    from docpro_frontend.services.groq_service import GroqService

    if error:
        fake_groq.models_error = getattr(fake_groq, error)()
    assert GroqService().validate(key, MODEL) == expected
    assert fake_groq.models_list_calls == (0 if not key.strip() else 1)


# ── FS-83 ───────────────────────────────────────────────────────────────────

class FakeCreds:
    def __init__(self, *, valid, expired=False, refresh_token="r", refresh_error=None):
        self.valid = valid
        self.expired = expired
        self.refresh_token = refresh_token
        self._refresh_error = refresh_error
        self.refreshed = False

    def refresh(self, request):
        if self._refresh_error:
            raise self._refresh_error
        self.refreshed = True
        self.valid, self.expired = True, False

    def to_json(self):
        return json.dumps({"token": "nuevo", "refresh_token": self.refresh_token})


@pytest.fixture
def gmail(isolated_env, monkeypatch):
    """``GmailService`` real sobre el ~/.docpro aislado, con ``Credentials`` simulado."""
    from google.oauth2.credentials import Credentials

    from docpro_frontend.services.gmail_service import GmailService

    holder = SimpleNamespace(creds=None)
    monkeypatch.setattr(Credentials, "from_authorized_user_info", classmethod(lambda cls, info: holder.creds))
    svc = GmailService()
    return SimpleNamespace(svc=svc, enc=svc._enc, holder=holder)


def test_fs83_no_token_returns_none(gmail):
    """FS-83: sin token guardado → None."""
    assert gmail.svc.get_credentials() is None
    assert gmail.svc.is_connected() is False


def test_fs83_valid_token_returns_credentials(gmail):
    """FS-83: token válido → credenciales, sin refrescar."""
    gmail.enc.save_gmail_token({"token": "t", "email": "yo@gmail.com"})
    gmail.holder.creds = FakeCreds(valid=True)
    assert gmail.svc.get_credentials() is gmail.holder.creds
    assert gmail.holder.creds.refreshed is False
    assert gmail.svc.is_connected() is True


def test_fs83_expired_token_refreshes_and_keeps_email(gmail):
    """FS-83: token expirado con refresh correcto → se guarda el token nuevo con el email."""
    gmail.enc.save_gmail_token({"token": "viejo", "refresh_token": "r", "email": "yo@gmail.com"})
    gmail.holder.creds = FakeCreds(valid=False, expired=True)
    assert gmail.svc.get_credentials() is gmail.holder.creds
    assert gmail.holder.creds.refreshed is True
    assert gmail.enc.load_gmail_token() == {"token": "nuevo", "refresh_token": "r", "email": "yo@gmail.com"}


def test_fs83_refresh_error_clears_token(gmail):
    """FS-83: ``RefreshError`` → None y se borra el token (queda desconectado)."""
    from google.auth.exceptions import RefreshError

    gmail.enc.save_gmail_token({"token": "viejo", "refresh_token": "r", "email": "yo@gmail.com"})
    gmail.holder.creds = FakeCreds(valid=False, expired=True, refresh_error=RefreshError("revoked"))
    assert gmail.svc.get_credentials() is None
    assert gmail.enc.load_gmail_token() is None
    assert gmail.svc.is_connected() is False


# ── FS-84 ───────────────────────────────────────────────────────────────────

def _send_and_parse(gmail, tmp_path, monkeypatch, pdf_name):
    import googleapiclient.discovery

    service = MagicMock()
    monkeypatch.setattr(googleapiclient.discovery, "build", lambda *a, **kw: service)
    pdf = tmp_path / pdf_name
    pdf.write_bytes(b"%PDF-1.4 fake")
    extra = tmp_path / "planos.png"
    extra.write_bytes(b"\x89PNG fake")
    subject = "Cotización COT-0023 - Comercial Ñandú"

    gmail.svc.send(object(), "compras@cliente.cl", subject, "Adjunto la cotización.", pdf, [extra])

    send = service.users.return_value.messages.return_value.send
    send.return_value.execute.assert_called_once()
    assert send.call_args.kwargs["userId"] == "me"
    raw = base64.urlsafe_b64decode(send.call_args.kwargs["body"]["raw"])
    return email.message_from_bytes(raw), subject, pdf, extra


def test_fs84_send_builds_correct_mime(gmail, tmp_path, monkeypatch):
    """FS-84: MIME correcto: To, Subject con tildes en RFC 2047 (regresión del bug
    #30, descartado), cuerpo UTF-8, PDF y adjuntos extra con su filename."""
    msg, subject, pdf, extra = _send_and_parse(gmail, tmp_path, monkeypatch, "COT-0023_Cliente.pdf")
    assert msg["To"] == "compras@cliente.cl"
    assert msg["Subject"].startswith("=?utf-8?")  # codificado RFC 2047, no bytes crudos
    assert str(make_header(decode_header(msg["Subject"]))) == subject

    parts = msg.get_payload()
    assert parts[0].get_content_type() == "text/plain"
    assert parts[0].get_payload(decode=True).decode("utf-8") == "Adjunto la cotización."
    attachments = [(p.get_content_type(), p.get_filename(), p.get_payload(decode=True)) for p in parts[1:]]
    assert attachments == [
        ("application/pdf", pdf.name, b"%PDF-1.4 fake"),
        ("image/png", "planos.png", b"\x89PNG fake"),
    ]


def test_fs84_non_ascii_pdf_filename_survives(gmail, tmp_path, monkeypatch):
    """FS-84: el PDF se llama como el cliente (``COT-0023_Comercial_Ñandú.pdf``); el
    adjunto debe llegar con ese nombre (RFC 2231), no sin nombre."""
    msg, _, pdf, _ = _send_and_parse(gmail, tmp_path, monkeypatch, "COT-0023_Comercial_Ñandú.pdf")
    assert msg.get_payload()[1].get_filename() == pdf.name


# ── FS-85 ───────────────────────────────────────────────────────────────────

def test_fs85_build_mailto_encodes_subject():
    """FS-85: ``build_mailto`` codifica el asunto (tildes y espacios)."""
    from docpro_frontend.services.gmail_service import GmailService

    url = GmailService.build_mailto(None, "compras@cliente.cl", "Cotización COT-0001 - Ñandú & Cía")
    assert url == "mailto:compras@cliente.cl?subject=Cotizaci%C3%B3n%20COT-0001%20-%20%C3%91and%C3%BA%20%26%20C%C3%ADa"


@pytest.mark.parametrize("reachable", [True, False])
def test_fs85_is_online(monkeypatch, reachable):
    """FS-85: ``is_online`` devuelve True si conecta y False ante ``OSError``."""
    import socket

    from docpro_frontend.services import network

    def fake_connect(addr, timeout=None):
        assert addr == ("gmail.googleapis.com", 443) and timeout == 2
        if not reachable:
            raise OSError("unreachable")
        return MagicMock()

    monkeypatch.setattr(socket, "create_connection", fake_connect)
    assert network.is_online() is reachable


def test_fs85_is_online_closes_socket(monkeypatch):
    """FS-85: el socket abierto para comprobar la conexión se cierra."""
    import socket

    from docpro_frontend.services import network

    sock = MagicMock()
    sock.__enter__.return_value = sock
    monkeypatch.setattr(socket, "create_connection", lambda *a, **kw: sock)
    assert network.is_online() is True
    assert sock.close.called or sock.__exit__.called
