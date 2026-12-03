"""Modelo de Groq elegido en Ajustes (setting ``groq_model``).

``load_model`` lo lee (uno antiguo o desconocido → el por defecto) y
``remember_model`` guarda el que respondió cuando hubo respaldo, para que la
próxima petición lo use directamente y Ajustes lo muestre. Se llaman desde
workers (abren su propia sesión).
"""
from __future__ import annotations

import logging

from docpro_frontend.services.groq_service import MODELS, resolve_model

SETTING_KEY = "groq_model"


def load_model() -> str:
    from docpro_backend.db.session import SessionLocal
    from docpro_backend.repositories.config.settings import SettingRepository

    session = SessionLocal()
    try:
        return resolve_model(SettingRepository(session).get_or_none(SETTING_KEY))
    finally:
        session.close()


def remember_model(model: str | None) -> bool:
    """Guarda ``model`` como elegido si es de la lista y difiere del guardado.
    Devuelve True si cambió."""
    if model not in MODELS:
        return False
    from docpro_backend.db.session import SessionLocal
    from docpro_backend.repositories.config.settings import SettingRepository

    session = SessionLocal()
    try:
        repo = SettingRepository(session)
        if repo.get_or_none(SETTING_KEY) == model:
            return False
        repo.set(SETTING_KEY, model)
        session.commit()
        return True
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def remember_model_quietly(model: str | None) -> None:
    """``remember_model`` sin propagar errores: guardar el modelo que respondió
    no debe hacer fallar la petición del usuario."""
    try:
        remember_model(model)
    except Exception:
        logging.getLogger(__name__).exception("No se pudo guardar el modelo de Groq %s", model)
