"""Fixtures compartidas del plan de testing de DocPro (sección 3.4 del plan).

Orden importante: este módulo fija el entorno (Qt offscreen, HOME, APPDATA,
DOCPRO_DATA_DIR, DOCPRO_DB_PATH) ANTES de importar Qt o cualquier módulo de DocPro. Así, aunque
un módulo calcule rutas al importarse durante la recolección, nunca apunta a la
BD real ni a ``~/.docpro`` real.
"""
from __future__ import annotations

import atexit
import hashlib
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

# ── Rutas protegidas: se calculan ANTES de modificar el entorno ──────────────

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
ALEMBIC_SCRIPTS = BACKEND_DIR / "alembic"

REAL_HOME = Path.home()
REAL_DOCPRO_DIR = REAL_HOME / ".docpro"


def _guarded_paths() -> list[Path]:
    paths = [
        REPO_ROOT / "docpro.db",
        REPO_ROOT / "docpro-backup-20261201.db",
        BACKEND_DIR / "docpro.db",
        REAL_DOCPRO_DIR,
        # Desde v1.0.3: raíz de perfiles en desarrollo (profiles.json + profiles/<slug>/)
        REPO_ROOT / ".docpro",
    ]
    # BD de la app instalada en Windows (%APPDATA%\DocPro)
    if os.environ.get("APPDATA"):
        paths.append(Path(os.environ["APPDATA"]) / "DocPro")
    # Solo para verificar el guard a mano: rutas extra a vigilar.
    extra = os.environ.get("DOCPRO_TEST_GUARD_EXTRA", "")
    paths += [Path(p) for p in extra.split(os.pathsep) if p]
    return paths


GUARDED_PATHS = _guarded_paths()

# ── Entorno de sesión: nada de lo que se importe verá el HOME real ───────────

os.environ["QT_QPA_PLATFORM"] = "offscreen"

_SESSION_DIR = Path(tempfile.mkdtemp(prefix="docpro-tests-"))
atexit.register(shutil.rmtree, _SESSION_DIR, ignore_errors=True)

for _var, _sub in (
    ("HOME", "home"),
    ("USERPROFILE", "home"),
    ("APPDATA", "appdata"),
    ("LOCALAPPDATA", "localappdata"),
):
    (_SESSION_DIR / _sub).mkdir(exist_ok=True)
    os.environ[_var] = str(_SESSION_DIR / _sub)
os.environ["DOCPRO_DB_PATH"] = str(_SESSION_DIR / "import-time" / "docpro.db")
os.environ["DOCPRO_DATA_DIR"] = str(_SESSION_DIR / "import-time" / "data")


# ═════════════════════════════════════════════════════════════════════════════
#  guard_real_db
# ═════════════════════════════════════════════════════════════════════════════

def _file_state(path: Path) -> tuple:
    st = path.stat()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return (st.st_size, st.st_mtime_ns, digest)


def snapshot_paths(paths: list[Path]) -> dict[str, tuple | None]:
    """Hash + mtime de cada archivo; para directorios, de todo su contenido.

    También registra los archivos auxiliares de SQLite (-journal, -wal, -shm),
    que aparecen cuando alguien abre la BD para escribir.
    """
    state: dict[str, tuple | None] = {}
    for root in paths:
        if root.is_dir():
            state[str(root)] = ("dir",)
            for p in sorted(root.rglob("*")):
                if p.is_file():
                    state[str(p)] = _file_state(p)
            continue
        candidates = [root] + [
            root.with_name(root.name + suffix) for suffix in ("-journal", "-wal", "-shm")
        ]
        for p in candidates:
            state[str(p)] = _file_state(p) if p.is_file() else None
    return state


def diff_snapshots(before: dict, after: dict) -> list[str]:
    changed = []
    for key in sorted(set(before) | set(after)):
        if before.get(key) != after.get(key):
            changed.append(key)
    return changed


@pytest.fixture(scope="session", autouse=True)
def guard_real_db():
    """Falla la sesión si cambió la BD real, sus respaldos o ``~/.docpro`` real."""
    before = snapshot_paths(GUARDED_PATHS)
    yield GUARDED_PATHS
    after = snapshot_paths(GUARDED_PATHS)
    changed = diff_snapshots(before, after)
    if changed:
        pytest.fail(
            "guard_real_db: los tests modificaron archivos reales protegidos:\n  "
            + "\n  ".join(changed),
            pytrace=False,
        )


# ═════════════════════════════════════════════════════════════════════════════
#  Entorno aislado por test
# ═════════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class IsolatedEnv:
    root: Path
    home: Path
    appdata: Path
    localappdata: Path
    tmp: Path
    data_dir: Path
    profile_dir: Path
    db_path: Path

    @property
    def docpro_dir(self) -> Path:
        """Directorio de secretos del perfil activo (``secret.key``, ``*.enc``)."""
        return self.profile_dir

    @property
    def legacy_docpro_dir(self) -> Path:
        """Equivalente aislado del ``~/.docpro`` anterior a los perfiles."""
        return self.home / ".docpro"


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch) -> IsolatedEnv:
    """HOME, APPDATA, temp y datos de DocPro en ``tmp_path``, con un perfil
    "Pruebas" activo en un ``ProfileContext`` nuevo (nunca el real)."""
    from docpro_backend.db.profile_context import ProfileContext
    from docpro_backend.db.profile_registry import ProfileRegistry

    root = tmp_path / "env"
    home, appdata, localappdata, tmp = root / "home", root / "appdata", root / "localappdata", root / "tmp"
    data_dir = root / "data"
    for d in (home, appdata, localappdata, tmp, data_dir):
        d.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setenv("LOCALAPPDATA", str(localappdata))
    monkeypatch.setenv("DOCPRO_DATA_DIR", str(data_dir))
    monkeypatch.setenv("DOCPRO_DB_PATH", str(root / "legacy" / "docpro.db"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp))

    # Perfil activo propio del test.
    registry = ProfileRegistry(data_dir)
    entry = registry.create_profile("Pruebas", set_active=True)
    monkeypatch.setattr(ProfileContext, "_instance", None)
    ctx = ProfileContext.get()
    ctx.initialize(registry, entry["slug"], entry["name"])

    # Engine perezoso: que nadie reutilice uno construido en otro test.
    engine_mod = _engine_module()
    monkeypatch.setattr(engine_mod, "_engine", None)

    env = IsolatedEnv(
        root=root, home=home, appdata=appdata, localappdata=localappdata, tmp=tmp,
        data_dir=data_dir, profile_dir=ctx.profile_dir(), db_path=ctx.db_path(),
    )
    try:
        yield env
    finally:
        _wait_qt_pool()
        current = engine_mod._engine
        if current is not None:
            current.dispose()  # obligatorio en Windows antes de borrar tmp_path


@pytest.fixture(autouse=True)
def open_url_spy(monkeypatch) -> Mock:
    """Sección 3.6: ``QDesktopServices.openUrl`` siempre simulado (en Windows
    abriría el cliente de correo real)."""
    from PySide6.QtGui import QDesktopServices

    spy = Mock(name="QDesktopServices.openUrl", return_value=True)
    monkeypatch.setattr(QDesktopServices, "openUrl", spy)
    return spy


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """El monitor de conectividad (botones de IA) no abre sockets reales; las
    fixtures ``online``/``offline`` lo reactivan con la red simulada."""
    monkeypatch.setenv("DOCPRO_CONNECTIVITY_CHECKS", "0")


@pytest.fixture(autouse=True)
def reset_globals():
    """Restaura ``theme.current``, vacía ``worker._active`` y descarta el monitor
    de conectividad tras cada test."""
    theme = sys.modules.get("docpro_frontend.theme")
    saved_theme = theme.current if theme is not None else None
    yield
    theme = sys.modules.get("docpro_frontend.theme")
    if theme is not None:
        theme.current = saved_theme if saved_theme is not None else theme._LIGHT
        theme._mode = "light"
        theme._restyle_wrapper = None  # lo instala build_window (overlay de la ventana)
        if theme._filter is not None:  # filtro del modo oscuro (normaliza hojas)
            from PySide6.QtWidgets import QApplication

            if QApplication.instance() is not None:
                QApplication.instance().removeEventFilter(theme._filter)
            theme._filter = None
    worker = sys.modules.get("docpro_frontend.services.worker")
    if worker is not None:
        worker._active.clear()
    connectivity = sys.modules.get("docpro_frontend.services.connectivity")
    if connectivity is not None:
        connectivity._monitor = None
    if "PySide6.QtWidgets" in sys.modules:
        # Ejecuta los deleteLater pendientes (qtbot.addWidget): processEvents no
        # los procesa y los widgets de tests anteriores se acumulan (activar un
        # tema recorre QApplication.allWidgets()).
        from PySide6.QtCore import QCoreApplication, QEvent

        if QCoreApplication.instance() is not None:
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ═════════════════════════════════════════════════════════════════════════════
#  Base de datos
# ═════════════════════════════════════════════════════════════════════════════

def make_sqlite_engine(db_path: Path):
    """Engine igual al de producción: ``check_same_thread=False`` + FK ON."""
    from sqlalchemy import create_engine, event

    eng = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(eng, "connect")
    def _fk_on(conn, _record):
        conn.execute("PRAGMA foreign_keys = ON")

    return eng


@contextmanager
def _preserve_logging() -> Iterator[None]:
    """``alembic/env.py`` llama a ``fileConfig``, que deshabilita loggers y
    reemplaza los handlers raíz (incluidos los de captura de pytest)."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    disabled = {
        name: lg.disabled
        for name, lg in logging.Logger.manager.loggerDict.items()
        if isinstance(lg, logging.Logger)
    }
    try:
        yield
    finally:
        root.handlers[:] = handlers
        root.setLevel(level)
        for name, lg in logging.Logger.manager.loggerDict.items():
            if isinstance(lg, logging.Logger):
                lg.disabled = disabled.get(name, False)


def _engine_module():
    """El módulo ``docpro_backend.db.engine``. No sirve ``import … as``: el
    paquete ``docpro_backend.db`` re-exporta ``engine`` y tapa el submódulo."""
    import importlib

    return importlib.import_module("docpro_backend.db.engine")


def run_alembic(db_path: Path, command_name: str, revision: str) -> None:
    """Ejecuta ``alembic <command> <revision>`` contra ``db_path``.

    ``env.py`` importa ``engine`` de ``docpro_backend.db.engine`` en cada
    ejecución (``get_engine()``, perezoso desde v1.0.3) e ignora
    ``sqlalchemy.url``; por eso se sustituye ``_engine`` por uno temporal.
    """
    from alembic import command
    from alembic.config import Config

    engine_mod = _engine_module()

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_SCRIPTS))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")

    eng = make_sqlite_engine(db_path)
    original = engine_mod._engine
    engine_mod._engine = eng
    try:
        with _preserve_logging():
            getattr(command, command_name)(cfg, revision)
    finally:
        engine_mod._engine = original
        eng.dispose()


def alembic_head() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_SCRIPTS))
    return ScriptDirectory.from_config(cfg).get_current_head()


def current_revision(db_path: Path) -> str | None:
    con = sqlite3.connect(db_path)
    try:
        row = con.execute("SELECT version_num FROM alembic_version").fetchone()
        return row[0] if row else None
    except sqlite3.OperationalError:
        return None
    finally:
        con.close()


@pytest.fixture(scope="session")
def migrated_db_template(tmp_path_factory) -> Path:
    """BD migrada a head una sola vez por sesión; ``db_engine`` la copia."""
    path = tmp_path_factory.mktemp("migrated") / "template.db"
    run_alembic(path, "upgrade", "head")
    return path


def _wait_qt_pool() -> None:
    if "PySide6.QtCore" in sys.modules:
        from PySide6.QtCore import QThreadPool

        QThreadPool.globalInstance().waitForDone(10_000)


@pytest.fixture
def db_engine(migrated_db_template, isolated_env, monkeypatch):
    """BD temporal migrada en la ruta del perfil activo (``isolated_env.db_path``);
    ``get_engine()`` y ``SessionLocal()`` la usan."""
    from sqlalchemy.engine import Engine

    engine_mod = _engine_module()
    shutil.copyfile(migrated_db_template, isolated_env.db_path)
    eng = make_sqlite_engine(isolated_env.db_path)
    monkeypatch.setattr(engine_mod, "_engine", eng)

    # Módulos que importaron ``engine`` por nombre (resuelto al importarse).
    for name, mod in list(sys.modules.items()):
        if name.startswith("docpro_") and isinstance(mod.__dict__.get("engine"), Engine):
            monkeypatch.setattr(mod, "engine", eng)
    try:
        yield eng
    finally:
        _wait_qt_pool()
        eng.dispose()  # obligatorio en Windows: libera el archivo antes de borrar tmp_path


@pytest.fixture
def session(db_engine):
    from docpro_backend.db.session import SessionLocal

    s = SessionLocal()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


class AlembicDB:
    """Factory de ``db_at_revision``: ``db_at_revision("c9e1f04a7b2d")`` crea una
    BD migrada solo hasta esa revisión. Incluye helpers para seguir migrando."""

    def __init__(self, base: Path) -> None:
        self._base = base
        self._n = 0

    def __call__(self, revision: str) -> Path:
        self._n += 1
        path = self._base / f"rev_{self._n}_{revision}.db"
        run_alembic(path, "upgrade", revision)
        return path

    def upgrade(self, db_path: Path, revision: str = "head") -> None:
        run_alembic(db_path, "upgrade", revision)

    def downgrade(self, db_path: Path, revision: str) -> None:
        run_alembic(db_path, "downgrade", revision)

    @staticmethod
    def current(db_path: Path) -> str | None:
        return current_revision(db_path)

    @staticmethod
    def head() -> str:
        return alembic_head()


@pytest.fixture
def db_at_revision(tmp_path) -> AlembicDB:
    base = tmp_path / "revisions"
    base.mkdir()
    return AlembicDB(base)


# ═════════════════════════════════════════════════════════════════════════════
#  Cifrado
# ═════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def enc_dir(isolated_env):
    """``EncryptionService`` sobre el directorio de secretos del perfil aislado,
    el mismo que usan los servicios que llaman a ``EncryptionService()``."""
    from docpro_frontend.services.encryption_service import EncryptionService

    return EncryptionService(secrets_dir=isolated_env.docpro_dir)


# ═════════════════════════════════════════════════════════════════════════════
#  Threads: pool síncrono
# ═════════════════════════════════════════════════════════════════════════════

# Módulos que hacen ``from PySide6.QtCore import QThreadPool``.
_POOL_MODULES = (
    "docpro_frontend.dashboard_widget",
    "docpro_frontend.quote.views.quote_form",
    "docpro_frontend.report.views.import_dialog",
    "docpro_frontend.report.views.meta_row",
    "docpro_frontend.services.clients_service",
    "docpro_frontend.services.dashboard_service",
    "docpro_frontend.services.history_service",
    "docpro_frontend.services.quote_service",
    "docpro_frontend.services.report_service",
    "docpro_frontend.services.search_service",
    "docpro_frontend.services.busy",
    "docpro_frontend.services.warmup",
    "docpro_frontend.services.settings_service",
    "docpro_frontend.widgets.ai_improve_button",
)


class SyncThreadPool:
    """Sustituto de ``QThreadPool``: ``start(w)`` ejecuta ``w.run()`` en el acto."""

    def __init__(self) -> None:
        self.started: list = []

    # API de instancia usada por la app
    def start(self, runnable, priority: int = 0) -> None:
        self.started.append(runnable)
        runnable.run()

    def tryStart(self, runnable) -> bool:
        self.start(runnable)
        return True

    def waitForDone(self, msecs: int = -1) -> bool:
        return True

    def activeThreadCount(self) -> int:
        return 0

    def maxThreadCount(self) -> int:
        return 1

    def setMaxThreadCount(self, n: int) -> None:
        pass

    def clear(self) -> None:
        pass

    # API de clase: QThreadPool.globalInstance()
    def globalInstance(self) -> "SyncThreadPool":
        return self


@pytest.fixture
def sync_pool(qapp, monkeypatch) -> SyncThreadPool:
    import importlib

    from PySide6.QtCore import QThreadPool

    pool = SyncThreadPool()
    for name in _POOL_MODULES:
        importlib.import_module(name)
    for name, mod in list(sys.modules.items()):
        if name.startswith("docpro_frontend") and getattr(mod, "QThreadPool", None) is QThreadPool:
            monkeypatch.setattr(mod, "QThreadPool", pool)
    return pool


# ═════════════════════════════════════════════════════════════════════════════
#  Diálogos
# ═════════════════════════════════════════════════════════════════════════════

@dataclass
class DialogRecord:
    kind: str
    title: str
    text: str
    buttons: list[str] = field(default_factory=list)
    answer: object = None


def _clean(text: str) -> str:
    return text.replace("&", "").strip()


class _Choice:
    """Respuesta por rol, para diálogos cuyo texto de botón aún no existe."""

    def __init__(self, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:
        return self.name


ACCEPT = _Choice("ACCEPT")  # botón de confirmación (Accept/Yes/Apply/Destructive; Yes/Ok/Save)
REJECT = _Choice("REJECT")  # botón de cancelación (Reject/No; Cancel/No/Close)


class DialogAnswerer:
    """Respuestas encoladas para diálogos modales.

    - ``answer("Finalizar", "Cancelar")``: botones a pulsar, en orden, en los
      ``QMessageBox`` (instancia + ``exec``) y en los estáticos con varias opciones
      (``warning(..., Yes | Cancel)`` → ``answer("Yes")``).
    - ``answer_file(path)``: siguiente ``QFileDialog.get*``; sin respuesta = Cancelar.
    - ``answer_input("COT-0099")``: siguiente ``QInputDialog.getText``; sin respuesta = Cancelar.
    - ``handle(DialogClass, fn)``: ``fn(dlg)`` decide el resultado de ``dlg.exec()``
      para diálogos propios (compositor de correo, nuevo cliente…). También
      intercepta ``dlg.show()`` de esas clases (diálogos no modales, como el
      compositor desde v1.0.5): ejecuta ``fn(dlg)`` y cierra con ``dlg.done(resultado)``.

    Los ``QMessageBox`` estáticos con un solo botón (OK) se aceptan sin consumir
    respuestas. Un diálogo con opciones sin respuesta encolada, o un ``QDialog``
    sin handler, hace fallar el test (en lugar de colgarlo).
    """

    ACCEPT = ACCEPT
    REJECT = REJECT

    def __init__(self) -> None:
        self._answers: deque = deque()
        self._files: deque = deque()
        self._inputs: deque = deque()
        self._handlers: list[tuple[type, object]] = []
        self._clicked: dict[int, object] = {}
        self.records: list[DialogRecord] = []

    # ── API para los tests ──
    def answer(self, *buttons) -> "DialogAnswerer":
        self._answers.extend(buttons)
        return self

    def answer_file(self, *paths) -> "DialogAnswerer":
        """Una respuesta por diálogo; para ``getOpenFileNames`` se puede pasar una lista."""
        self._files.extend(
            [str(x) for x in p] if isinstance(p, (list, tuple)) else (str(p) if p is not None else "")
            for p in paths
        )
        return self

    def answer_input(self, text: str, ok: bool = True) -> "DialogAnswerer":
        self._inputs.append((text, ok))
        return self

    def handle(self, dialog_cls: type, fn) -> "DialogAnswerer":
        self._handlers.append((dialog_cls, fn))
        return self

    @property
    def pending(self) -> list:
        return list(self._answers) + list(self._files) + list(self._inputs)

    def titles(self) -> list[str]:
        return [r.title for r in self.records]

    def of_kind(self, kind: str) -> list[DialogRecord]:
        return [r for r in self.records if r.kind == kind]

    # ── Implementaciones parcheadas ──
    def _pop_answer(self, record: DialogRecord):
        if not self._answers:
            raise AssertionError(
                f"Diálogo inesperado sin respuesta encolada: {record.title!r} "
                f"{record.text!r} botones={record.buttons}"
            )
        return self._answers.popleft()

    def _msgbox_exec(self, dlg) -> int:
        from PySide6.QtWidgets import QMessageBox

        buttons = dlg.buttons()
        rec = DialogRecord("exec", dlg.windowTitle(), dlg.text(), [_clean(b.text()) for b in buttons])
        self.records.append(rec)
        if not buttons:
            rec.answer = "OK"
            return int(QMessageBox.StandardButton.Ok.value)
        wanted = self._pop_answer(rec)
        rec.answer = wanted
        if isinstance(wanted, _Choice):
            wanted = self._button_for_choice(dlg, buttons, wanted, rec)
        for b in buttons:
            if b is wanted or _clean(b.text()) == _clean(str(wanted)):
                self._clicked[id(dlg)] = b
                std = dlg.standardButton(b)
                if std != QMessageBox.StandardButton.NoButton:
                    return int(std.value)
                return buttons.index(b)
        raise AssertionError(
            f"El diálogo {rec.title!r} no tiene el botón {wanted!r}; botones={rec.buttons}"
        )

    @staticmethod
    def _button_for_choice(dlg, buttons, choice: "_Choice", rec: DialogRecord):
        from PySide6.QtWidgets import QMessageBox

        R = QMessageBox.ButtonRole
        roles = (
            (R.AcceptRole, R.YesRole, R.ApplyRole, R.DestructiveRole)
            if choice is ACCEPT
            else (R.RejectRole, R.NoRole)
        )
        for role in roles:
            for b in buttons:
                if dlg.buttonRole(b) == role:
                    return b
        raise AssertionError(f"{rec.title!r}: ningún botón con rol {choice}; botones={rec.buttons}")

    def _clicked_button(self, dlg):
        return self._clicked.get(id(dlg))

    def _static(self, kind: str):
        from PySide6.QtWidgets import QMessageBox

        SB = QMessageBox.StandardButton

        def fake(parent, title, text, buttons=SB.Ok, defaultButton=SB.NoButton):
            options = [m for m in SB if m.value and (buttons & m) == m]
            rec = DialogRecord(kind, title, text, [m.name for m in options])
            self.records.append(rec)
            if len(options) <= 1:
                rec.answer = options[0] if options else SB.Ok
                return rec.answer
            wanted = self._pop_answer(rec)
            rec.answer = wanted
            if isinstance(wanted, SB):
                return wanted
            if isinstance(wanted, _Choice):
                prefs = ("Yes", "Ok", "Save", "Apply") if wanted is ACCEPT else ("Cancel", "No", "Close", "Abort")
                for name in prefs:
                    for m in options:
                        if m.name == name:
                            return m
                raise AssertionError(f"{title!r}: ningún botón para {wanted}; botones={rec.buttons}")
            for m in options:
                if m.name.lower() == str(wanted).lower():
                    return m
            raise AssertionError(f"{title!r}: el botón {wanted!r} no está en {rec.buttons}")

        return fake

    def _file(self, kind: str, multiple: bool = False):
        def fake(*args, **kwargs):
            title = args[1] if len(args) > 1 else kwargs.get("caption", "")
            rec = DialogRecord(kind, title, "")
            self.records.append(rec)
            path = self._files.popleft() if self._files else ""
            rec.answer = path
            if kind == "dir":
                return path
            if multiple:
                if isinstance(path, list):
                    return (path, "")
                return ([path] if path else [], "")
            return (path, "")

        return fake

    def _get_text(self, *args, **kwargs):
        title = args[1] if len(args) > 1 else kwargs.get("title", "")
        label = args[2] if len(args) > 2 else kwargs.get("label", "")
        rec = DialogRecord("input", title, label)
        self.records.append(rec)
        text, ok = self._inputs.popleft() if self._inputs else ("", False)
        rec.answer = (text, ok)
        return text, ok

    def _dialog_exec(self, dlg) -> int:
        rec = DialogRecord("dialog", dlg.windowTitle(), type(dlg).__name__)
        self.records.append(rec)
        for cls, fn in self._handlers:
            if isinstance(dlg, cls):
                result = fn(dlg)
                rec.answer = result
                return int(result) if result is not None else 0
        raise AssertionError(
            f"QDialog modal inesperado: {type(dlg).__name__} ({rec.title!r}); "
            "registra un handler con answer_dialogs.handle(...)"
        )

    def _dialog_show(self, dlg, original_show) -> None:
        if not any(isinstance(dlg, cls) for cls, _ in self._handlers):
            original_show(dlg)
            return
        dlg.done(self._dialog_exec(dlg))


@pytest.fixture
def answer_dialogs(qapp, monkeypatch, request):
    from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QMessageBox

    ans = DialogAnswerer()
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a: ans._msgbox_exec(self))
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: ans._clicked_button(self))
    for kind in ("critical", "warning", "information", "question"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(ans._static(kind)))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(ans._file("save")))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(ans._file("open")))
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(ans._file("open", multiple=True)))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(ans._file("dir")))
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(ans._get_text))
    monkeypatch.setattr(QDialog, "exec", lambda self, *a: ans._dialog_exec(self))
    original_show = QDialog.show
    monkeypatch.setattr(QDialog, "show", lambda self: ans._dialog_show(self, original_show))
    yield ans
    # Solo en tests que pasaron: en un xfail el diálogo esperado puede no existir aún.
    rep = getattr(request.node, "rep_call", None)
    if ans.pending and rep is not None and rep.passed:
        pytest.fail(f"answer_dialogs: respuestas encoladas sin usar: {ans.pending}", pytrace=False)


# ═════════════════════════════════════════════════════════════════════════════
#  Red, Groq, Gmail, WeasyPrint
# ═════════════════════════════════════════════════════════════════════════════

def _patch_online(monkeypatch, value: bool) -> None:
    import importlib

    # Con la red simulada, el monitor de conectividad sí comprueba (ver no_real_network).
    monkeypatch.setenv("DOCPRO_CONNECTIVITY_CHECKS", "1")

    for name in (
        "docpro_frontend.services.network",
        "docpro_frontend.services.gmail_service",
        "docpro_frontend.services.groq_service",
    ):
        importlib.import_module(name)
    from docpro_frontend.services import network

    original = network.is_online

    def fake_is_online(host: str = "gmail.googleapis.com") -> bool:
        return value

    for name, mod in list(sys.modules.items()):
        if name.startswith("docpro_frontend") and getattr(mod, "is_online", None) is original:
            monkeypatch.setattr(mod, "is_online", fake_is_online)


@pytest.fixture
def online(monkeypatch) -> None:
    _patch_online(monkeypatch, True)


@pytest.fixture
def offline(monkeypatch) -> None:
    _patch_online(monkeypatch, False)


class FakeGroq:
    """Sustituye a ``groq_service.Groq``.

    - ``replies[model] = "texto"`` o una excepción (instancia) para ese modelo.
      Una lista se consume en orden (una entrada por llamada; la última se repite).
      ``FakeGroq.Reply(content, finish_reason, ...)`` fija ``finish_reason``.
    - ``default_reply``: respuesta para modelos sin entrada en ``replies``.
    - ``models_error``: excepción que lanza ``models.list()`` (validación de key).
    - ``calls``: lista de dicts ``{"api_key", "model", "messages", "kwargs", "client_kwargs"}``.
    - ``headers``: cabeceras de la respuesta cruda (``with_raw_response``).
    """

    @dataclass
    class Reply:
        content: str
        finish_reason: str = "stop"
        prompt_tokens: int = 100
        completion_tokens: int = 50

    def __init__(self) -> None:
        self.replies: dict[str, object] = {}
        self.default_reply: object = "Texto mejorado por IA."
        self.models_error: Exception | None = None
        self.calls: list[dict] = []
        self.models_list_calls: int = 0
        self.headers: dict[str, str] = {"x-ratelimit-limit-tokens": "12000"}

    def _next_reply(self, model):
        reply = self.replies.get(model, self.default_reply)
        if isinstance(reply, list):
            reply = reply.pop(0) if len(reply) > 1 else reply[0]
        return reply

    def __call__(self, api_key: str | None = None, **client_kw):
        def create(model, messages, **kwargs):
            self.calls.append({"api_key": api_key, "model": model, "messages": messages,
                               "kwargs": kwargs, "client_kwargs": client_kw})
            reply = self._next_reply(model)
            if isinstance(reply, BaseException):
                raise reply
            if not isinstance(reply, FakeGroq.Reply):
                reply = FakeGroq.Reply(reply)
            choice = SimpleNamespace(message=SimpleNamespace(content=reply.content),
                                     finish_reason=reply.finish_reason)
            usage = SimpleNamespace(prompt_tokens=reply.prompt_tokens,
                                    completion_tokens=reply.completion_tokens)
            return SimpleNamespace(choices=[choice], usage=usage)

        def create_raw(**kwargs):
            parsed = create(**kwargs)
            return SimpleNamespace(headers=dict(self.headers), parse=lambda: parsed)

        def list_models():
            self.models_list_calls += 1
            if self.models_error is not None:
                raise self.models_error
            return SimpleNamespace(data=[SimpleNamespace(id="llama-3.3-70b-versatile")])

        completions = SimpleNamespace(
            create=create, with_raw_response=SimpleNamespace(create=create_raw))
        return SimpleNamespace(
            chat=SimpleNamespace(completions=completions),
            models=SimpleNamespace(list=list_models),
        )

    # Constructores de errores reales del SDK
    @staticmethod
    def _request():
        import httpx

        return httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")

    def auth_error(self) -> Exception:
        import groq
        import httpx

        resp = httpx.Response(401, request=self._request())
        return groq.AuthenticationError("Invalid API Key", response=resp, body=None)

    def status_error(self, status_code: int = 503) -> Exception:
        import groq
        import httpx

        resp = httpx.Response(status_code, request=self._request())
        return groq.APIStatusError(f"HTTP {status_code}", response=resp, body=None)

    def rate_limit_error(self, retry_after: str | None = "42") -> Exception:
        import groq
        import httpx

        headers = {"retry-after": retry_after} if retry_after is not None else {}
        resp = httpx.Response(429, request=self._request(), headers=headers)
        return groq.RateLimitError("Rate limit reached", response=resp, body=None)

    def json_validate_error(self, failed_generation: str = '{"secciones": [') -> Exception:
        import groq
        import httpx

        resp = httpx.Response(400, request=self._request())
        body = {"error": {"code": "json_validate_failed", "failed_generation": failed_generation,
                          "message": "Failed to generate JSON"}}
        return groq.BadRequestError("json_validate_failed", response=resp, body=body)

    def timeout_error(self) -> Exception:
        import groq

        return groq.APITimeoutError(request=self._request())

    def connection_error(self) -> Exception:
        import groq

        return groq.APIConnectionError(request=self._request())


@pytest.fixture
def fake_groq(monkeypatch) -> FakeGroq:
    from docpro_frontend.services import groq_service

    fake = FakeGroq()
    monkeypatch.setattr(groq_service, "Groq", fake)
    return fake


@dataclass
class FakeGmail:
    service: object
    open_url: Mock

    def set_online(self, value: bool) -> None:
        self.service.is_online.return_value = value

    def set_connected(self, value: bool) -> None:
        self.service.is_connected.return_value = value
        self.service.get_credentials.return_value = object() if value else None

    @property
    def send(self) -> Mock:
        return self.service.send


@pytest.fixture
def fake_gmail(isolated_env, open_url_spy, monkeypatch) -> FakeGmail:
    """``GmailService`` real con ``get_credentials``, ``send``, ``is_connected`` e
    ``is_online`` simulados (por defecto: online y conectado). ``build_mailto`` es real."""
    from docpro_frontend.services.gmail_service import GmailService

    svc = GmailService()
    monkeypatch.setattr(svc, "is_online", Mock(name="is_online", return_value=True))
    monkeypatch.setattr(svc, "is_connected", Mock(name="is_connected", return_value=True))
    monkeypatch.setattr(svc, "get_credentials", Mock(name="get_credentials", return_value=object()))
    monkeypatch.setattr(svc, "send", Mock(name="send", return_value=None))
    return FakeGmail(service=svc, open_url=open_url_spy)


def weasyprint_available() -> tuple[bool, str]:
    try:
        from weasyprint import HTML  # noqa: F401
    except Exception as exc:  # OSError si falta Pango
        return False, f"{type(exc).__name__}: {exc}"
    return True, ""


def minimal_pdf_bytes(text: str = "DocPro test PDF") -> bytes:
    import pymupdf

    doc = pymupdf.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 72), text[:200])
        return doc.tobytes()
    finally:
        doc.close()


class FakeWeasyprint:
    """Sustituye a ``pdf_service.HTML``: escribe un PDF mínimo válido y guarda el
    HTML renderizado en ``calls`` para que los tests lo inspeccionen."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    @property
    def last_html(self) -> str:
        return self.calls[-1] if self.calls else ""

    def __call__(self, string: str | None = None, **_kw):
        outer = self

        class _FakeDoc:
            def write_pdf(self, target=None, **_kwargs):
                outer.calls.append(string or "")
                data = minimal_pdf_bytes()
                if target is None:
                    return data
                Path(target).write_bytes(data)
                return None

        return _FakeDoc()


@pytest.fixture
def fake_weasyprint(monkeypatch) -> FakeWeasyprint:
    ok, _ = weasyprint_available()
    if not ok and "weasyprint" not in sys.modules:
        # Sin Pango ni siquiera se puede importar pdf_service: módulo stub.
        sys.modules["weasyprint"] = SimpleNamespace(HTML=None)  # type: ignore[assignment]
    from docpro_backend.services import pdf_service

    fake = FakeWeasyprint()
    monkeypatch.setattr(pdf_service, "HTML", fake)
    return fake


# ═════════════════════════════════════════════════════════════════════════════
#  Ventana completa
# ═════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def main_window(qtbot, db_engine, fake_gmail):
    """Ventana completa vía ``build_window()`` sobre la BD temporal y Gmail simulado."""
    from docpro_frontend.app_window import build_window

    ui = build_window(gmail_svc=fake_gmail.service)
    qtbot.addWidget(ui.window)
    yield ui
    ui.window.close()
    _wait_qt_pool()
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()


# ═════════════════════════════════════════════════════════════════════════════
#  Hooks
# ═════════════════════════════════════════════════════════════════════════════

def pytest_configure(config):
    try:
        from hypothesis import settings

        settings.register_profile("docpro", deadline=None)
        settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "docpro"))
    except ImportError:
        pass


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    """Deja el reporte de cada fase en ``item.rep_<fase>`` (lo usa answer_dialogs)."""
    rep = yield
    setattr(item, f"rep_{rep.when}", rep)
    return rep


def pytest_collection_modifyitems(config, items):
    """Tests ``@pytest.mark.weasyprint``: se saltan con motivo si falta Pango.
    En CI (``DOCPRO_REQUIRE_WEASYPRINT=1``) no se saltan: deben fallar."""
    if os.environ.get("DOCPRO_REQUIRE_WEASYPRINT") == "1":
        return
    ok, reason = weasyprint_available()
    if ok:
        return
    skip = pytest.mark.skip(reason=f"WeasyPrint real no disponible (falta Pango?): {reason}")
    for item in items:
        if "weasyprint" in item.keywords:
            item.add_marker(skip)
