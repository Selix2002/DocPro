import json
import logging
import os
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from docpro_backend.db.profile_context import ProfileContext


log = logging.getLogger(__name__)

_LEGACY_DIR = Path.home() / ".docpro"


def _resolve_dir(explicit: Path | None) -> Path:
    """Prefer explicit path → active profile → legacy ~/.docpro/ (migration only)."""
    if explicit is not None:
        return explicit
    ctx = ProfileContext.get()
    if ctx.is_initialized():
        return ctx.secrets_dir()
    return _LEGACY_DIR


class EncryptionService:
    """Secretos cifrados con Fernet. Una clave corrupta o distinta de la que
    cifró los archivos no rompe la app: los secretos se leen como ausentes
    (``None``) y hay que volver a configurarlos."""

    def __init__(self, secrets_dir: Path | None = None) -> None:
        self._dir = _resolve_dir(secrets_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._key_file = self._dir / "secret.key"
        self._fernet: Fernet | None = None
        if self._key_file.exists():
            try:
                self._fernet = Fernet(self._key_file.read_bytes())
            except (ValueError, TypeError):
                log.error("Clave de cifrado inválida en %s; los secretos no se pueden leer", self._key_file)
        else:
            self._fernet = self._new_key()

    def _new_key(self) -> Fernet:
        key = Fernet.generate_key()
        self._key_file.write_bytes(key)
        try:
            os.chmod(self._key_file, 0o600)  # sin efecto en Windows
        except OSError:
            pass
        return Fernet(key)

    def _writer(self) -> Fernet:
        """Fernet para cifrar: con la clave dañada se aparta (``secret.key.invalid-…``)
        y se genera una nueva."""
        if self._fernet is None:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            self._key_file.replace(self._key_file.with_name(f"secret.key.invalid-{stamp}"))
            self._fernet = self._new_key()
        return self._fernet

    def _decrypt(self, f: Path) -> bytes | None:
        if self._fernet is None or not f.exists():
            return None
        try:
            return self._fernet.decrypt(f.read_bytes())
        except InvalidToken:
            log.error("No se pudo descifrar %s (clave distinta o archivo dañado)", f.name)
            return None

    # ── Groq ──────────────────────────────────────────────────────────

    def load_groq_key(self) -> str | None:
        raw = self._decrypt(self._dir / "groq_key.enc")
        return raw.decode() if raw is not None else None

    def save_groq_key(self, key: str) -> None:
        (self._dir / "groq_key.enc").write_bytes(self._writer().encrypt(key.encode()))

    # ── Gmail ─────────────────────────────────────────────────────────

    def load_gmail_token(self) -> dict | None:
        raw = self._decrypt(self._dir / "gmail_token.enc")
        if raw is None:
            return None
        try:
            return json.loads(raw.decode())
        except ValueError:
            log.error("Token de Gmail ilegible")
            return None

    def save_gmail_token(self, token: dict) -> None:
        (self._dir / "gmail_token.enc").write_bytes(
            self._writer().encrypt(json.dumps(token).encode())
        )

    def clear_gmail_token(self) -> None:
        f = self._dir / "gmail_token.enc"
        if f.exists():
            f.unlink()
