"""Observaciones anidadas de la cotización (v1.0.5): utilidades sin dependencias."""
from __future__ import annotations


def observations_plain_text(tree: list[dict] | None) -> str | None:
    """Texto plano del árbol de observaciones (títulos y contenidos en orden).

    Se guarda en ``quotes.observations`` junto al JSON: es lo que indexa la
    búsqueda FTS (triggers ``fts_quotes_*``)."""
    parts: list[str] = []

    def walk(nodes):
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            for key in ("title", "content"):
                value = (node.get(key) or "").strip()
                if value:
                    parts.append(value)
            walk(node.get("children"))

    walk(tree)
    return "\n".join(parts) or None
