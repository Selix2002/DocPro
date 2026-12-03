from __future__ import annotations

import logging
import re
from contextlib import nullcontext

_LIGHT: dict[str, str] = {
    # Structure
    "bg":             "#F4F4F5",
    "surface":        "#FFFFFF",
    "surface_alt":    "#FAFAFA",
    "text":           "#111827",
    "text_secondary": "#374151",
    "muted":          "#6B7280",
    "placeholder":    "#D1D5DB",
    "border":         "#E5E7EB",
    "border_soft":    "#F3F4F6",
    # Amber — quotes, primary CTA
    "amber":          "#B45309",
    "amber_dark":     "#92400E",
    "amber_light":    "#FEF3C7",
    "amber_ring":     "rgba(180,83,9,0.10)",
    # Blue — reports
    "blue":           "#1D4ED8",
    "blue_dark":      "#1E3A8A",
    "blue_light":     "#DBEAFE",
    "blue_ring":      "rgba(29,78,216,0.08)",
    # Green — success, connected
    "green":          "#059669",
    "green_light":    "#D1FAE5",
    "green_text":     "#065F46",
    "green_ring":     "rgba(5,150,105,0.08)",
    # Red — danger, destructive
    "red":            "#DC2626",
    "red_light":      "#FEE2E2",
    "red_text":       "#991B1B",
    # Purple — AI / Groq
    "purple":         "#7C3AED",
    "purple_light":   "#F5F3FF",
    "purple_ring":    "rgba(124,58,237,0.08)",
    # Teal — section templates
    "teal":           "#0D9488",
    "teal_light":     "#CCFBF1",
    "teal_ring":      "rgba(13,148,136,0.08)",
}

_DARK: dict[str, str] = {
    "bg":             "#111827",
    "surface":        "#1F2937",
    "surface_alt":    "#18202E",
    "text":           "#F9FAFB",
    "text_secondary": "#E5E7EB",
    "muted":          "#9CA3AF",
    "placeholder":    "#4B5563",
    "border":         "#374151",
    "border_soft":    "#2D3748",
    "amber":          "#D97706",
    "amber_dark":     "#B45309",
    "amber_light":    "#451A03",
    "amber_ring":     "rgba(217,119,6,0.15)",
    "blue":           "#3B82F6",
    "blue_dark":      "#1D4ED8",
    "blue_light":     "#1E3A5F",
    "blue_ring":      "rgba(59,130,246,0.15)",
    "green":          "#10B981",
    "green_light":    "#064E3B",
    "green_text":     "#A7F3D0",
    "green_ring":     "rgba(16,185,129,0.15)",
    "red":            "#EF4444",
    "red_light":      "#450A0A",
    "red_text":       "#FCA5A5",
    "purple":         "#8B5CF6",
    "purple_light":   "#2E1065",
    "purple_ring":    "rgba(139,92,246,0.15)",
    "teal":           "#14B8A6",
    "teal_light":     "#042F2E",
    "teal_ring":      "rgba(20,184,166,0.15)",
}

# Live reference — swap via activate()
current: dict[str, str] = _LIGHT

# Badge colors per semantic color name
ICON_BADGE: dict[str, tuple[str, str]] = {
    "amber":  ("amber_light",  "amber"),
    "blue":   ("blue_light",   "blue"),
    "green":  ("green_light",  "green"),
    "purple": ("purple_light", "purple"),
    "teal":   ("teal_light",   "teal"),
    "gray":   ("border_soft",  "muted"),
}

STATUS_PALETTE: dict[str, tuple[str, str, str]] = {
    # state → (bg_token, text_token, dot_token)
    "ok":   ("green_light", "green_text", "green"),
    "warn": ("amber_light", "amber_dark", "amber"),
    "off":  ("border_soft", "muted",      "placeholder"),
}


_mode: str = "light"
_os_watch_connected = False

# Fábrica opcional de context manager que envuelve el cambio de paleta en vivo
# (re-estilizar todos los widgets lleva un momento y ocurre en el hilo de la
# interfaz). La ventana principal la usa para mostrar el overlay de carga.
_restyle_wrapper = None


def set_restyle_wrapper(factory) -> None:
    """``factory()`` devuelve un context manager; ``None`` lo quita."""
    global _restyle_wrapper
    _restyle_wrapper = factory


def _restyle_context():
    if _restyle_wrapper is None:
        return nullcontext()
    try:
        return _restyle_wrapper()
    except Exception:  # el indicador nunca debe impedir el cambio de tema
        logging.getLogger(__name__).exception("restyle wrapper failed")
        return nullcontext()


def system_is_dark() -> bool:
    """Esquema de color del SO (Windows 11: claro/oscuro), vía Qt."""
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication

        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:  # sin QGuiApplication o Qt antiguo: claro
        return False


def resolve(mode: str) -> dict[str, str]:
    if mode == "system":
        return _DARK if system_is_dark() else _LIGHT
    return _DARK if mode == "dark" else _LIGHT


def activate(mode: str) -> None:
    """Cambia el tema en vivo: ``light``, ``dark`` o ``system`` (sigue al SO).

    Los widgets que se construyan después leen ``current``; los que ya existen
    se re-estilizan traduciendo los colores del tema anterior al nuevo en su
    hoja de estilos."""
    global current, _mode
    _mode = mode
    if mode == "system":
        _set_scheme_override(None)  # leer el esquema real del SO
        _watch_os_scheme()
    new = resolve(mode)
    old, current = current, new
    if old is new:
        _apply_app_palette(new)
        return
    with _restyle_context():
        _apply_app_palette(new)
        _restyle_live(old, new)


def _watch_os_scheme() -> None:
    """En modo ``system``, un cambio de claro/oscuro en el SO se aplica al momento."""
    global _os_watch_connected
    if _os_watch_connected:
        return
    try:
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.instance() is None:
            return
        QGuiApplication.styleHints().colorSchemeChanged.connect(_on_os_scheme_changed)
        _os_watch_connected = True
    except Exception:
        pass


def _on_os_scheme_changed(*_args) -> None:
    if _mode == "system":
        activate("system")


# ── Re-estilizado ────────────────────────────────────────────────────────────
#
# Muchas hojas de estilo mezclan tokens de ``current`` con colores claros fijos
# (#FFFFFF, #E5E7EB, …). Para que el modo oscuro sea completo, cada hoja se
# "normaliza" a la paleta activa según el ROL del color: fondo, texto o borde.
# El rol evita las colisiones (#E5E7EB es borde en claro pero texto en oscuro).
# Los mapas son idempotentes: sus resultados nunca son claves del mismo rol, así
# que normalizar dos veces no cambia nada (y no hay bucles con StyleChange).
# Un widget con la propiedad ``themeFixed`` (muestras de color, miniaturas de
# tema) no se toca.

_BG_TO_DARK = {
    "#FFFFFF": "#1F2937", "#FAFAFA": "#18202E", "#F9FAFB": "#18202E",
    "#F4F4F5": "#111827", "#F3F4F6": "#2D3748", "#E5E7EB": "#374151",
    "#D1D5DB": "#4B5563", "#EBEBEB": "#374151", "#F1F0EE": "#161E2B",
    "#FEF3C7": "#451A03", "#FDE68A": "#78350F", "#FFFBEB": "#2A1A07",
    "#FEE2E2": "#450A0A", "#FECACA": "#7F1D1D", "#FEF2F2": "#2A0E0E",
    "#DBEAFE": "#1E3A5F", "#BFDBFE": "#1E40AF", "#93C5FD": "#1E40AF",
    "#EFF6FF": "#172554", "#F0F4FF": "#1E293B",
    "#D1FAE5": "#064E3B", "#ECFDF5": "#022C22",
    "#F5F3FF": "#2E1065", "#EDE9FE": "#3B0764", "#E9D5FF": "#4C1D95",
    "#CCFBF1": "#042F2E", "#FFFBF7": "#211A14", "#F8FFF9": "#14201A",
}
_FG_TO_DARK = {
    "#000000": "#F9FAFB", "#111111": "#F9FAFB", "#1A1A1A": "#F9FAFB",
    "#111827": "#F9FAFB", "#1F2937": "#F3F4F6", "#374151": "#E5E7EB",
    "#6B7280": "#9CA3AF", "#D1D5DB": "#4B5563",
    "#B45309": "#F59E0B", "#92400E": "#FCD34D",
    "#1D4ED8": "#60A5FA", "#1E40AF": "#93C5FD", "#1E3A8A": "#93C5FD",
    "#DC2626": "#F87171", "#B91C1C": "#FCA5A5", "#991B1B": "#FCA5A5",
    "#059669": "#34D399", "#047857": "#6EE7B7", "#065F46": "#A7F3D0",
    "#7C3AED": "#A78BFA", "#6D28D9": "#C4B5FD",
    "#0D9488": "#2DD4BF", "#0F766E": "#5EEAD4",
}
_BORDER_TO_DARK = {
    "#FFFFFF": "#374151", "#F9FAFB": "#2D3748", "#F3F4F6": "#2D3748",
    "#E5E7EB": "#374151", "#D1D5DB": "#4B5563",
    "#FECACA": "#7F1D1D", "#E9D5FF": "#4C1D95", "#DDD6FE": "#4C1D95",
    "#BFDBFE": "#1E40AF", "#93C5FD": "#1E40AF", "#DBEAFE": "#1E3A5F",
    "#A7F3D0": "#065F46", "#6EE7B7": "#065F46",
    "#FDE68A": "#78350F", "#FCD34D": "#92400E", "#99F6E4": "#115E59",
}

# Vuelta a claro (cambio de tema en vivo): valores del tema oscuro → claro.
_ACCENTS_TO_LIGHT = {
    "#D97706": "#B45309", "#3B82F6": "#1D4ED8", "#10B981": "#059669",
    "#EF4444": "#DC2626", "#8B5CF6": "#7C3AED", "#14B8A6": "#0D9488",
}
_BG_TO_LIGHT = {
    "#111827": "#F4F4F5", "#1F2937": "#FFFFFF", "#18202E": "#FAFAFA",
    "#2D3748": "#F3F4F6", "#374151": "#E5E7EB", "#4B5563": "#D1D5DB",
    "#161E2B": "#F1F0EE", "#451A03": "#FEF3C7", "#78350F": "#FDE68A",
    "#2A1A07": "#FFFBEB", "#450A0A": "#FEE2E2", "#7F1D1D": "#FECACA",
    "#2A0E0E": "#FEF2F2", "#1E3A5F": "#DBEAFE", "#1E40AF": "#BFDBFE",
    "#172554": "#EFF6FF", "#1E293B": "#F0F4FF", "#064E3B": "#D1FAE5",
    "#022C22": "#ECFDF5", "#2E1065": "#F5F3FF", "#3B0764": "#EDE9FE",
    "#4C1D95": "#E9D5FF", "#042F2E": "#CCFBF1", "#211A14": "#FFFBF7",
    "#14201A": "#F8FFF9", **_ACCENTS_TO_LIGHT,
}
_FG_TO_LIGHT = {
    "#F9FAFB": "#111827", "#F3F4F6": "#1F2937", "#E5E7EB": "#374151", "#9CA3AF": "#6B7280",
    "#4B5563": "#D1D5DB", "#F59E0B": "#B45309", "#FCD34D": "#92400E",
    "#60A5FA": "#1D4ED8", "#93C5FD": "#1E40AF", "#F87171": "#DC2626",
    "#FCA5A5": "#991B1B", "#34D399": "#059669", "#6EE7B7": "#047857",
    "#A7F3D0": "#065F46", "#A78BFA": "#7C3AED", "#C4B5FD": "#6D28D9",
    "#2DD4BF": "#0D9488", "#5EEAD4": "#0F766E", **_ACCENTS_TO_LIGHT,
}
_BORDER_TO_LIGHT = {
    "#374151": "#E5E7EB", "#2D3748": "#F3F4F6", "#4B5563": "#D1D5DB",
    "#7F1D1D": "#FECACA", "#4C1D95": "#E9D5FF", "#1E40AF": "#93C5FD",
    "#1E3A5F": "#DBEAFE", "#065F46": "#6EE7B7", "#78350F": "#FDE68A",
    "#92400E": "#FCD34D", "#115E59": "#99F6E4", **_ACCENTS_TO_LIGHT,
}

_MAPS = {
    True:  {"bg": _BG_TO_DARK, "fg": _FG_TO_DARK, "border": _BORDER_TO_DARK},
    False: {"bg": _BG_TO_LIGHT, "fg": _FG_TO_LIGHT, "border": _BORDER_TO_LIGHT},
}
_NAMED = {"WHITE": "#FFFFFF", "BLACK": "#000000"}

_DECL = re.compile(r"([A-Za-z-]+)(\s*:\s*)([^;{}]+)")
_COLOR = re.compile(r"#[0-9A-Fa-f]{6}(?![0-9A-Fa-f])|#[0-9A-Fa-f]{3}(?![0-9A-Fa-f])|\b(?:white|black)\b", re.I)


def _expand(color: str) -> str:
    color = _NAMED.get(color.upper(), color.upper())
    if len(color) == 4:  # #ABC → #AABBCC
        color = "#" + "".join(c * 2 for c in color[1:])
    return color


def _role(prop: str) -> str | None:
    prop = prop.lower()
    if prop in ("color", "selection-color"):
        return "fg"
    if prop.startswith("background") or prop in ("alternate-background-color", "selection-background-color"):
        return "bg"
    if prop.startswith("border") or prop.startswith("outline") or prop == "gridline-color":
        return "border"
    return None


def _luminance(hex_color: str) -> float:
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _darken(hex_color: str) -> str:
    """Fallback para fondos/bordes claros sin entrada en el mapa: mismo tono,
    luminosidad invertida hacia el rango oscuro."""
    import colorsys

    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, lum, sat = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb(h, 0.10 + (1 - lum) * 0.8, min(sat, 0.6))
    return "#{:02X}{:02X}{:02X}".format(round(r * 255), round(g * 255), round(b * 255))


_cache: dict[tuple[bool, str], str] = {}


def normalize_stylesheet(qss: str, dark: bool) -> str:
    """Lleva cada color de ``qss`` a la paleta oscura (``dark``) o clara, según
    su rol (fondo, texto o borde). Idempotente."""
    key = (dark, qss)
    hit = _cache.get(key)
    if hit is not None:
        return hit
    maps = _MAPS[dark]

    def decl(m: re.Match) -> str:
        role = _role(m.group(1))
        if role is None:
            return m.group(0)
        table = maps[role]

        def color(c: re.Match) -> str:
            value = _expand(c.group(0))
            if value in table:
                return table[value]
            if dark and role != "fg" and _luminance(value) > 0.75:
                return _darken(value)
            if dark and role == "fg" and _luminance(value) < 0.03:
                return "#F9FAFB"
            return c.group(0)

        return m.group(1) + m.group(2) + _COLOR.sub(color, m.group(3))

    out = _DECL.sub(decl, qss)
    if len(_cache) > 4000:
        _cache.clear()
    _cache[key] = out
    return out


def _is_dark() -> bool:
    return current is _DARK


def _restyle(widget, live: bool = False) -> None:
    """Normaliza la hoja de ``widget`` a la paleta activa. En un cambio en vivo
    a oscuro (``live``) se guarda la hoja clara original, y al volver a claro se
    restaura tal cual (sin la pérdida de ida y vuelta de los mapas)."""
    if widget.property("themeFixed"):
        return
    qss = widget.styleSheet()
    if not qss:
        return
    dark = _is_dark()
    src = widget.property("themeLightSrc")
    if not dark and src and qss == widget.property("themeDarkOut"):
        new = src
    else:
        new = normalize_stylesheet(qss, dark)
    if dark and live and new != qss:
        widget.setProperty("themeLightSrc", qss)
        widget.setProperty("themeDarkOut", new)
    elif src and qss != widget.property("themeDarkOut"):
        # el widget reasignó su hoja: lo guardado ya no aplica
        widget.setProperty("themeLightSrc", None)
    if new != qss:
        widget.setStyleSheet(new)


_filter = None


def _install_filter(app) -> None:
    """Mientras el modo oscuro está activo, toda hoja de estilos que se asigne
    después (widgets nuevos, estados que se re-estilizan) se normaliza al vuelo."""
    global _filter
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget

    class _ThemeFilter(QObject):
        def eventFilter(self, obj, event):  # noqa: N802 (API de Qt)
            if event.type() == QEvent.Type.StyleChange and isinstance(obj, QWidget):
                _restyle(obj)
            return False

    if _is_dark() and _filter is None:
        _filter = _ThemeFilter(app)
        app.installEventFilter(_filter)
    elif not _is_dark() and _filter is not None:
        app.removeEventFilter(_filter)
        _filter.deleteLater()
        _filter = None


def _palette(t: dict[str, str]):
    from PySide6.QtGui import QColor, QPalette

    pal = QPalette()
    R = QPalette.ColorRole
    for role, token in (
        (R.Window, "bg"), (R.Base, "surface"), (R.AlternateBase, "surface_alt"),
        (R.Button, "surface"), (R.ToolTipBase, "surface"),
        (R.WindowText, "text"), (R.Text, "text"), (R.ButtonText, "text"),
        (R.ToolTipText, "text"), (R.BrightText, "text"),
        (R.PlaceholderText, "muted"), (R.Mid, "border"), (R.Midlight, "border_soft"),
        (R.Dark, "border"), (R.Light, "surface"), (R.Highlight, "amber"),
    ):
        pal.setColor(role, QColor(t[token]))
    pal.setColor(R.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(R.Link, QColor(t["blue"]))
    for role, token in ((R.WindowText, "placeholder"), (R.Text, "placeholder"), (R.ButtonText, "placeholder")):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(t[token]))
    return pal


def _set_scheme_override(dark: bool | None) -> None:
    """Fuerza claro/oscuro en lo nativo (barras de título, diálogos del sistema;
    Qt ≥ 6.8). ``None`` quita el forzado y vuelve a seguir al SO."""
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.instance() is None:
            return
        scheme = (Qt.ColorScheme.Unknown if dark is None
                  else Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
        QGuiApplication.styleHints().setColorScheme(scheme)
    except Exception:
        pass


def _apply_app_palette(t: dict[str, str]) -> None:
    """Paleta de Qt acorde al tema: los controles y diálogos sin hoja de estilos
    propia no heredan el modo del SO (p. ej. botones oscuros en tema claro)."""
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return
    app = QApplication.instance()
    if app is None:
        return
    if _mode != "system":
        _set_scheme_override(t is _DARK)
    app.setPalette(_palette(t))


def _restyle_live(old: dict[str, str], new: dict[str, str]) -> None:
    """Aplica la paleta ``new`` a la app ya construida: paleta de Qt (diálogos y
    controles sin hoja propia), hoja global y la de cada widget."""
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return
    app = QApplication.instance()
    if app is None:
        return
    dark = new is _DARK
    if app.styleSheet():
        app.setStyleSheet(normalize_stylesheet(app.styleSheet(), dark))
    _install_filter(app)
    for widget in QApplication.allWidgets():
        _restyle(widget, live=True)
