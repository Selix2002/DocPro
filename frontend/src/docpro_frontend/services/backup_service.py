import shutil
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget

from docpro_frontend.services.busy import busy_overlay, wait

_SQLITE_MAGIC = b"SQLite format 3\x00"


def _is_valid_sqlite(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(16) == _SQLITE_MAGIC
    except OSError:
        return False


class BackupService:
    def export(self, db_path: Path, parent: QWidget | None = None) -> str | None:
        """
        Opens a save dialog and copies the SQLite DB to the chosen path.
        Returns an ISO timestamp string on success, None if cancelled.
        """
        default_name = f"docpro_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        dest, _ = QFileDialog.getSaveFileName(
            parent,
            "Exportar copia de seguridad",
            str(Path.home() / default_name),
            "Base de datos SQLite (*.db)",
        )
        if not dest:
            return None
        with busy_overlay(parent, "Exportando la copia de seguridad…"):
            wait(lambda: shutil.copy2(db_path, dest))
        return datetime.now().isoformat()

    @staticmethod
    def safety_copy_path(db_path: Path) -> Path:
        """Copia de la BD anterior a la última restauración (para deshacerla si
        el backup no se puede migrar)."""
        return Path(db_path).with_name(Path(db_path).name + ".pre-restore")

    def restore(
        self,
        db_path: Path,
        parent: QWidget | None = None,
        before_replace: Callable[[], None] | None = None,
    ) -> bool:
        """
        Opens an open dialog, asks for confirmation, and overwrites db_path.
        ``before_replace`` runs right before the copy (close DB connections).
        The previous DB is kept at ``safety_copy_path(db_path)``.
        Returns True if the restore was performed (caller must migrate and reload).
        """
        src, _ = QFileDialog.getOpenFileName(
            parent,
            "Restaurar desde backup",
            str(Path.home()),
            "Base de datos SQLite (*.db)",
        )
        if not src:
            return False

        if not _is_valid_sqlite(src):
            QMessageBox.critical(
                parent,
                "Archivo inválido",
                "El archivo seleccionado no es una base de datos SQLite válida.",
            )
            return False

        reply = QMessageBox.warning(
            parent,
            "Restaurar backup",
            "Esto reemplazará toda la base de datos actual.\n"
            "La acción no se puede deshacer. ¿Continuar?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return False

        if before_replace is not None:
            before_replace()
        with busy_overlay(parent, "Restaurando la copia de seguridad…"):
            wait(lambda: self._replace_db(src, db_path))
        return True

    def _replace_db(self, src: str, db_path: Path) -> None:
        """Guarda la BD actual como copia de seguridad y la reemplaza por ``src``."""
        if Path(db_path).exists():
            shutil.copy2(db_path, self.safety_copy_path(db_path))
        shutil.copy2(src, db_path)

    def undo_restore(self, db_path: Path) -> bool:
        """Vuelve a la BD previa a la última restauración, si hay copia."""
        safety = self.safety_copy_path(db_path)
        if not safety.exists():
            return False
        shutil.copy2(safety, db_path)
        return True
