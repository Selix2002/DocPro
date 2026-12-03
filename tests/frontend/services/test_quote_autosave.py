"""Autosave y acciones del editor de cotizaciones (FS-01 a FS-15).

Ramas de ``QuoteService._do_autosave``:
1. sin cliente ni documento → ``_create_client_and_quote``
2. sin cliente y con documento → ``_reassign_client_and_update_quote``
3. cliente conocido → ``_save_with_client`` (create o update)
"""
from __future__ import annotations

import threading
import time

import pytest
from sqlalchemy import text

from tests.factories import make_client, make_quote, make_rut
from tests.frontend.conftest import flush_autosave, quote_obs_text, set_quote_obs, type_name, type_rut

QS = "docpro_frontend.services.quote_service"


def _q(db_engine, sql, **params):
    with db_engine.connect() as con:
        return con.execute(text(sql), params).all()


def _count(db_engine, table) -> int:
    return _q(db_engine, f"SELECT COUNT(*) FROM {table}")[0][0]


def _doc(db_engine, doc_id):
    return _q(db_engine, "SELECT id, number, status, client_id FROM documents WHERE id = :i", i=doc_id)[0]


def _counting(monkeypatch, name):
    """Envuelve la función de worker ``name`` del módulo para contar llamadas."""
    import importlib

    mod = importlib.import_module(QS)
    original = getattr(mod, name)
    calls = []

    def wrapper(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(mod, name, wrapper)
    return calls


def _new_quote_with_client(qtbot, ed, rut=None, name="Cliente Nuevo Ñandú"):
    ed.svc.open_new()
    type_rut(qtbot, ed.client, rut or make_rut())
    type_name(qtbot, ed.client, name)


# ── FS-01 ───────────────────────────────────────────────────────────────────

def test_fs01_burst_of_changes_triggers_one_autosave_800ms_after_last(quote_editor, qtbot, monkeypatch, db_engine):
    """FS-01: una ráfaga de cambios → un solo ``_do_autosave`` 800 ms después del
    último; mientras tanto el estado es "Guardando…"."""
    calls = _counting(monkeypatch, "_create_client_and_quote")
    saved_at = []
    ed = quote_editor
    _new_quote_with_client(qtbot, ed)  # ráfaga: cada tecla del nombre emite field_changed
    ed.svc._autosave_timer.timeout.connect(lambda: saved_at.append(time.monotonic()))
    for i in range(5):
        set_quote_obs(ed.form, f"cambio {i}")
    last_change = time.monotonic()

    timer = ed.svc._autosave_timer
    assert timer.isActive() and timer.interval() == 800
    assert timer.remainingTime() > 600
    assert ed.header._autosave_lbl.text() == "Guardando…"
    assert calls == []

    qtbot.waitUntil(lambda: len(calls) == 1, timeout=3000)
    # El timer dispara una sola vez y no antes de 800 ms desde el último cambio
    # (medido con el reloj, para no depender de cuánto dure qtbot.wait bajo carga).
    assert len(saved_at) == 1 and saved_at[0] - last_change >= 0.79
    qtbot.wait(900)
    assert len(calls) == 1
    assert _count(db_engine, "documents") == 1
    assert ed.header._autosave_lbl.text() == "Guardado"


# ── FS-02 ───────────────────────────────────────────────────────────────────

def test_fs02_without_rut_or_name_timer_does_not_start(quote_editor, qtbot):
    """FS-02: sin RUT o sin nombre el timer no arranca."""
    ed = quote_editor
    ed.svc.open_new()
    type_name(qtbot, ed.client, "Solo Nombre")
    set_quote_obs(ed.form, "x")
    assert not ed.svc._autosave_timer.isActive()

    ed.svc.open_new()
    type_rut(qtbot, ed.client, make_rut())
    set_quote_obs(ed.form, "y")
    assert not ed.svc._autosave_timer.isActive()


@pytest.mark.parametrize("status", ["Finalizado", "Enviado", "Aprobado", "Rechazado"])
def test_fs02_non_borrador_timer_does_not_start(quote_editor, session, status):
    """FS-02: con status ≠ Borrador el timer no arranca."""
    quote = make_quote(session, status=status, commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    ed.form.field_changed.emit()
    assert not ed.svc._autosave_timer.isActive()


def test_fs02_while_loading_timer_does_not_start(quote_editor, session):
    """FS-02: con ``_loading=True`` el timer no arranca (la carga no autoguarda)."""
    quote = make_quote(session, commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    assert not ed.svc._autosave_timer.isActive()
    ed.svc._loading = True
    ed.form.field_changed.emit()
    assert not ed.svc._autosave_timer.isActive()


# ── FS-03 ───────────────────────────────────────────────────────────────────

def test_fs03_new_client_and_new_quote(quote_editor, qtbot, db_engine):
    """FS-03 (rama 1): RUT nuevo → se crean cliente y cotización enlazados."""
    ed = quote_editor
    rut = make_rut()
    _new_quote_with_client(qtbot, ed, rut, "Comercial Ñuble SpA")
    flush_autosave(ed)

    clients = _q(db_engine, "SELECT id, rut, name FROM clients")
    assert [(c[1], c[2]) for c in clients] == [(rut, "Comercial Ñuble SpA")]
    assert ed.svc._doc_id is not None
    assert _doc(db_engine, ed.svc._doc_id)[3] == clients[0][0]
    assert ed.svc._current_client_id == clients[0][0]


def test_fs03_branch1_with_existing_rut_reuses_client(quote_editor, session, qtbot, db_engine):
    """FS-03 (rama 1): si el RUT ya existe (sin pasar por la búsqueda), se reutiliza
    el cliente en lugar de crear otro."""
    client = make_client(session, commit=True)
    ed = quote_editor
    ed.svc.open_new()
    ed.client.set_rut(client.rut)  # sin textEdited → no hay búsqueda
    type_name(qtbot, ed.client, client.name)
    assert ed.svc._current_client_id is None
    flush_autosave(ed)

    assert _count(db_engine, "clients") == 1
    assert _doc(db_engine, ed.svc._doc_id)[3] == client.id


# ── FS-04 / FS-05 ───────────────────────────────────────────────────────────

def test_fs04_existing_quote_new_rut_reassigns_client(quote_editor, session, qtbot, db_engine):
    """FS-04 (rama 2): cotización existente + RUT nuevo → reasigna client_id con el
    mismo document_id y el mismo número."""
    quote = make_quote(session, commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    new_rut = make_rut()
    type_rut(qtbot, ed.client, new_rut)
    type_name(qtbot, ed.client, "Cliente Reasignado")
    flush_autosave(ed)

    new_client = _q(db_engine, "SELECT id FROM clients WHERE rut = :r", r=new_rut)[0][0]
    assert _count(db_engine, "documents") == 1
    assert _doc(db_engine, quote.document_id) == (quote.document_id, quote.number, "Borrador", new_client)
    assert ed.svc._doc_id == quote.document_id


def test_fs05_branch2_existing_rut_reassigns_and_updates_client(quote_editor, session, qtbot, db_engine):
    """FS-05 (rama 2): RUT de un cliente existente → reasigna y actualiza sus datos."""
    quote = make_quote(session, commit=True)
    other = make_client(session, name="Nombre Viejo", commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    ed.svc._current_client_id = None  # rama 2: cliente cambiado sin búsqueda resuelta
    ed.client.set_rut(other.rut)
    type_name(qtbot, ed.client, "Nombre Actualizado")
    flush_autosave(ed)

    assert _doc(db_engine, quote.document_id)[3] == other.id
    assert _q(db_engine, "SELECT name FROM clients WHERE id = :i", i=other.id)[0][0] == "Nombre Actualizado"
    assert _count(db_engine, "documents") == 1


def test_fs05_typing_existing_rut_reassigns_client(quote_editor, session, qtbot, db_engine):
    """FS-05 (camino real del usuario): escribir en una cotización existente el RUT de
    otro cliente existente reasigna la cotización a ese cliente."""
    quote = make_quote(session, commit=True)
    other = make_client(session, commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    type_rut(qtbot, ed.client, other.rut)  # la búsqueda lo encuentra → rama 3
    flush_autosave(ed)

    assert _doc(db_engine, quote.document_id)[3] == other.id


# ── FS-06 ───────────────────────────────────────────────────────────────────

def test_fs06_known_client_without_document_creates(quote_editor, session, qtbot, db_engine, monkeypatch):
    """FS-06 (rama 3): cliente conocido (encontrado por RUT) y sin documento → create."""
    client = make_client(session, commit=True)
    calls = _counting(monkeypatch, "_save_with_client")
    ed = quote_editor
    ed.svc.open_new()
    type_rut(qtbot, ed.client, client.rut)
    assert ed.svc._current_client_id == client.id
    flush_autosave(ed)

    assert len(calls) == 1 and calls[0][3] is None
    assert _count(db_engine, "documents") == 1
    assert _doc(db_engine, ed.svc._doc_id)[3] == client.id


def test_fs06_known_client_with_document_updates(quote_editor, session, db_engine, monkeypatch):
    """FS-06 (rama 3): cliente conocido y con documento → update (sin documento nuevo)."""
    quote = make_quote(session, commit=True)
    calls = _counting(monkeypatch, "_save_with_client")
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    set_quote_obs(ed.form, "Observación editada")
    flush_autosave(ed)

    assert len(calls) == 1 and calls[0][3] == quote.document_id
    assert _count(db_engine, "documents") == 1
    assert quote_obs_text(db_engine) == "Observación editada"


# ── FS-07 ───────────────────────────────────────────────────────────────────

def _branch1(ed, qtbot, session):
    _new_quote_with_client(qtbot, ed)


def _branch2(ed, qtbot, session):
    quote = make_quote(session, commit=True)
    ed.svc.open_existing(quote.document_id)
    type_rut(qtbot, ed.client, make_rut())
    type_name(qtbot, ed.client, "Otro Cliente")


def _branch3(ed, qtbot, session):
    quote = make_quote(session, commit=True)
    ed.svc.open_existing(quote.document_id)


@pytest.mark.parametrize("prepare", [_branch1, _branch2, _branch3], ids=["rama1", "rama2", "rama3"])
@pytest.mark.parametrize("show_iva", [False, True])
def test_fs07_show_iva_reaches_db(quote_editor, session, qtbot, db_engine, prepare, show_iva):
    """FS-07: ``show_iva`` llega a la BD en las 3 ramas."""
    ed = quote_editor
    prepare(ed, qtbot, session)
    ed.form._iva_toggle.setChecked(not show_iva)
    ed.form._iva_toggle.setChecked(show_iva)
    flush_autosave(ed)

    assert _q(db_engine, "SELECT show_iva FROM quotes WHERE document_id = :i", i=ed.svc._doc_id)[0][0] == int(show_iva)


# ── FS-09 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("client_kind", ["cliente-conocido", "cliente-nuevo"])
def test_fs09_second_timeout_before_created_does_not_duplicate(
    quote_editor_async, session, qtbot, monkeypatch, db_engine, client_kind
):
    """FS-09: con el pool real y latencia en el guardado, un segundo timeout antes
    de que llegue el callback de creación no crea un segundo documento ni termina
    en error, y el cambio hecho entretanto se guarda.

    Hoy: con cliente conocido se crean 2 cotizaciones; con cliente nuevo el
    segundo guardado choca con UNIQUE(clients.rut) y el cambio se pierde."""
    import importlib

    from PySide6.QtCore import QThreadPool

    mod = importlib.import_module(QS)
    name = "_save_with_client" if client_kind == "cliente-conocido" else "_create_client_and_quote"
    original = getattr(mod, name)
    entered = threading.Event()

    def slow(*args):
        entered.set()
        time.sleep(0.3)
        return original(*args)

    monkeypatch.setattr(mod, name, slow)
    ed = quote_editor_async
    ed.svc.open_new()
    if client_kind == "cliente-conocido":
        client = make_client(session, commit=True)
        ed.client.set_rut(client.rut)
        ed.client.fill_client(name=client.name, address=None, email=None, phone=None)
        ed.svc._current_client_id = client.id
    else:
        ed.client.set_rut(make_rut())
        ed.client.fill_client(name="Cliente Carrera", address=None, email=None, phone=None)

    ed.svc._do_autosave()
    assert entered.wait(5)
    set_quote_obs(ed.form, "cambio durante el guardado")
    ed.svc._autosave_timer.stop()
    ed.svc._do_autosave()  # segundo timeout antes del callback de creación

    QThreadPool.globalInstance().waitForDone(10_000)
    qtbot.waitUntil(lambda: ed.svc._doc_id is not None, timeout=3000)
    qtbot.wait(200)
    QThreadPool.globalInstance().waitForDone(10_000)
    qtbot.wait(100)
    assert _count(db_engine, "documents") == 1
    assert _count(db_engine, "clients") == 1
    assert ed.header._autosave_lbl.text() != "Error al guardar"
    assert quote_obs_text(db_engine) == "cambio durante el guardado"


# ── FS-10 ───────────────────────────────────────────────────────────────────

def test_fs06_edited_observations_stay_searchable(quote_editor, session, db_engine):
    """FS-06 / BT-07: tras editar las observaciones en el editor, la búsqueda FTS
    encuentra el texto nuevo (y no pierde la cotización)."""
    from docpro_frontend.services.search_service import _run, _sanitize

    quote = make_quote(session, observations="Incluye traslado a faena.", commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    set_quote_obs(ed.form, "Mantención de turbina Pelton")
    flush_autosave(ed)

    assert quote_obs_text(db_engine) == "Mantención de turbina Pelton"
    assert [r["doc_id"] for r in _run(_sanitize("Pelton"), None, None)] == [quote.document_id]


def test_fs10_back_with_pending_timer_saves_then_navigates(quote_editor, session, qtbot, db_engine):
    """FS-10: con el timer activo, "← Volver" guarda y después emite navigation_back."""
    quote = make_quote(session, commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    set_quote_obs(ed.form, "Guardado al volver")
    assert ed.svc._autosave_timer.isActive()

    seen = []
    ed.svc.navigation_back.connect(lambda: seen.append(quote_obs_text(db_engine)))
    with qtbot.waitSignal(ed.svc.navigation_back, timeout=2000):
        ed.svc._on_back()
    assert seen == ["Guardado al volver"]


def test_fs10_back_on_new_quote_with_pending_timer_creates_it(quote_editor, qtbot, db_engine):
    """FS-10: cotización nueva con timer activo → se crea antes de navegar."""
    ed = quote_editor
    _new_quote_with_client(qtbot, ed)
    assert ed.svc._autosave_timer.isActive()
    with qtbot.waitSignal(ed.svc.navigation_back, timeout=2000):
        ed.svc._on_back()
    assert _count(db_engine, "documents") == 1


# ── FS-11 ───────────────────────────────────────────────────────────────────

def test_fs11_autosave_error_clears_pending_flags(quote_editor):
    """FS-11: ``_on_autosave_error`` limpia ``_pending_back`` y ``_pending_finalize``."""
    svc = quote_editor.svc
    svc._pending_back = True
    svc._pending_finalize = True
    svc._on_autosave_error("disco lleno")
    assert (svc._pending_back, svc._pending_finalize) == (False, False)
    assert quote_editor.header._autosave_lbl.text() == "Error al guardar"


def test_fs11_failed_back_does_not_navigate_on_later_autosave(quote_editor, session, qtbot, monkeypatch):
    """FS-11 (consecuencia): si el guardado al volver falla, un autosave posterior
    exitoso no navega por sorpresa."""
    import importlib

    mod = importlib.import_module(QS)
    quote = make_quote(session, commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)

    original = mod._save_with_client
    monkeypatch.setattr(mod, "_save_with_client", lambda *a: (_ for _ in ()).throw(RuntimeError("fallo")))
    set_quote_obs(ed.form, "intento 1")
    navigated = []
    ed.svc.navigation_back.connect(lambda: navigated.append(True))
    ed.svc._on_back()
    assert navigated == []

    monkeypatch.setattr(mod, "_save_with_client", original)
    set_quote_obs(ed.form, "intento 2")
    flush_autosave(ed)
    assert navigated == []


# ── FS-12 ───────────────────────────────────────────────────────────────────

def test_fs12_finalize_unsaved_quote_saves_then_finalizes(quote_editor, qtbot, db_engine, answer_dialogs):
    """FS-12: sin documento, finalizar guarda y finaliza; el editor queda en solo
    lectura, con el número bloqueado y un snapshot de finalización."""
    ed = quote_editor
    _new_quote_with_client(qtbot, ed)
    answer_dialogs.answer(answer_dialogs.ACCEPT)
    ed.header.finalize_requested.emit()

    doc_id = ed.svc._doc_id
    assert doc_id is not None
    assert _doc(db_engine, doc_id)[2] == "Finalizado"
    assert ed.svc._status == "Finalizado"
    assert all(c._body.isReadOnly() for c in ed.form._obs_cards)
    assert ed.form._obs_add_btn.isHidden()
    assert ed.form._number_input.isReadOnly()
    assert ed.header._edit_num_btn.isHidden()
    snaps = _q(db_engine, "SELECT snapshot_json FROM document_versions WHERE document_id = :i ORDER BY version_num", i=doc_id)
    assert '"status": "Finalizado"' in snaps[-1][0]
    assert not ed.svc._autosave_timer.isActive()


def test_fs12_finalize_cancelled_does_nothing(quote_editor, session, db_engine, answer_dialogs):
    """FS-12 (contraparte): cancelar la confirmación no finaliza."""
    quote = make_quote(session, commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    answer_dialogs.answer(answer_dialogs.REJECT)
    ed.header.finalize_requested.emit()
    assert _doc(db_engine, quote.document_id)[2] == "Borrador"


# ── FS-13 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("action", "status", "expected"),
    [("approve", "Enviado", "Aprobado"), ("reject", "Enviado", "Rechazado")],
)
def test_fs13_approve_reject(quote_editor, session, db_engine, answer_dialogs, action, status, expected):
    """FS-13: aprobar/rechazar: cancelar no hace nada; confirmar cambia el estado."""
    quote = make_quote(session, status=status, commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    signal = getattr(ed.header, f"{action}_requested")

    answer_dialogs.answer(answer_dialogs.REJECT)
    signal.emit()
    assert _doc(db_engine, quote.document_id)[2] == status

    answer_dialogs.answer(answer_dialogs.ACCEPT)
    signal.emit()
    assert _doc(db_engine, quote.document_id)[2] == expected
    assert ed.svc._status == expected
    assert ed.header._status_pill.text() == expected


def test_fs13_duplicate(quote_editor, session, db_engine, answer_dialogs):
    """FS-13: duplicar: cancelar no hace nada; confirmar crea un Borrador nuevo con
    los mismos ítems y lo abre en el editor."""
    quote = make_quote(session, status="Finalizado", commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)

    answer_dialogs.answer(answer_dialogs.REJECT)
    ed.header.duplicate_requested.emit()
    assert _count(db_engine, "documents") == 1

    answer_dialogs.answer(answer_dialogs.ACCEPT)
    ed.header.duplicate_requested.emit()
    assert _count(db_engine, "documents") == 2
    new_id = ed.svc._doc_id
    assert new_id != quote.document_id
    assert _doc(db_engine, new_id)[2:] == ("Borrador", quote.client_id)
    assert ed.svc._status == "Borrador"
    items = lambda i: _q(db_engine, "SELECT quantity, description, unit_price FROM quote_items WHERE document_id = :i ORDER BY position", i=i)  # noqa: E731
    assert items(new_id) == items(quote.document_id)


def test_fs13_delete(quote_editor, session, qtbot, db_engine, answer_dialogs):
    """FS-13: eliminar: cancelar no hace nada; confirmar borra y navega al inicio."""
    quote = make_quote(session, commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)

    answer_dialogs.answer(answer_dialogs.REJECT)
    ed.header.delete_requested.emit()
    assert _count(db_engine, "documents") == 1

    answer_dialogs.answer(answer_dialogs.ACCEPT)
    with qtbot.waitSignal(ed.svc.navigation_back, timeout=2000):
        ed.header.delete_requested.emit()
    assert _count(db_engine, "documents") == 0


# ── FS-14 ───────────────────────────────────────────────────────────────────

def test_fs14_number_in_use_warns_and_keeps_number(quote_editor, session, db_engine, answer_dialogs):
    """FS-14: número en uso → aviso y el número no cambia."""
    other = make_quote(session, number="COT-0050", commit=True)
    quote = make_quote(session, number="COT-0001", commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)

    answer_dialogs.answer(answer_dialogs.REJECT)
    ed.header.number_change_requested.emit(other.number)

    assert answer_dialogs.titles() == ["Número en uso"]
    assert _doc(db_engine, quote.document_id)[1] == "COT-0001"


def test_fs14_free_number_is_updated(quote_editor, session, db_engine, answer_dialogs):
    """FS-14: número libre → se actualiza en BD, encabezado y formulario; el
    siguiente número asignado continúa desde él."""
    from tests.frontend.ui.test_numbering_ui import _next_number

    quote = make_quote(session, number="COT-0001", commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    ed.header.number_change_requested.emit("COT-0050")

    assert answer_dialogs.records == []
    assert _doc(db_engine, quote.document_id)[1] == "COT-0050"
    assert ed.header._number_lbl.text() == "COT-0050"
    assert ed.form._number_input.text() == "COT-0050"
    assert _next_number() == "COT-0051"


def test_fs14_free_number_syncs_counter(quote_editor, session, db_engine):
    """FS-14: tras el cambio a COT-0050 el contador guardado (= próximo número) es 51."""
    quote = make_quote(session, number="COT-0001", commit=True)
    ed = quote_editor
    ed.svc.open_existing(quote.document_id)
    ed.header.number_change_requested.emit("COT-0050")
    assert _q(db_engine, "SELECT value FROM settings WHERE key = 'quote_number'")[0][0] == "51"


# ── FS-15 ───────────────────────────────────────────────────────────────────

def test_fs15_prefill_for_client_does_not_autosave(quote_editor, session, qtbot, db_engine):
    """FS-15: ``open_new_for_client`` rellena el cliente sin disparar autosave."""
    client = make_client(session, commit=True)
    ed = quote_editor
    ed.svc.open_new_for_client(client.id)

    assert ed.client.get_client_data()["name"] == client.name
    assert not ed.svc._autosave_timer.isActive()
    qtbot.wait(1000)
    assert _count(db_engine, "documents") == 0
