"""Observaciones anidadas de la cotización (v1.0.5): ``ObsSubsectionCard``
(OB-01..03) y su uso en ``QuoteForm`` y el editor (OB-04, OB-06); lista de
plantillas de sección (PL-01). IDs nuevos; catálogo en ``tests/IDS_NUEVOS.md``."""
from __future__ import annotations

import dataclasses
import json

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from sqlalchemy import text

from tests.factories import make_quote
from tests.frontend.conftest import flush_autosave

pytestmark = pytest.mark.ui


def _card(qtbot, **kw):
    from docpro_frontend.quote.views.obs_subsection_card import ObsSubsectionCard

    card = ObsSubsectionCard(kw.pop("number", "1"), **kw)
    qtbot.addWidget(card)
    return card


def _numbers(card):
    out = [card._num_label.text()]
    for child in card._child_cards:
        out += _numbers(child)
    return out


def _flush_deletes():
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


TREE = [
    {"title": "Plazos", "content": "Entrega en 10 días", "children": [
        {"title": "Despacho", "content": "", "children": [
            {"title": "", "content": "Retiro en bodega", "children": []},
        ]},
        {"title": "", "content": "Sujeto a stock", "children": []},
    ]},
    {"title": "Garantía", "content": "6 meses", "children": []},
]


# ── OB-01: numeración y profundidad ─────────────────────────────────────────

def test_ob01_numbering_depth_limit_and_get_data(qtbot):
    """OB-01: los hijos se numeran 1.1, 1.1.1; el tercer nivel no admite más hijos
    (``MAX_DEPTH`` = 2); ``get_data`` devuelve el árbol recortado."""
    card = _card(qtbot, title=" Plazos ", content=" Entrega en 10 días \n")
    card._add_child_btn.click()
    card._add_child_btn.click()
    child = card._child_cards[0]
    child._add_child_btn.click()
    grandchild = child._child_cards[0]
    assert _numbers(card) == ["1.", "1.1.", "1.1.1.", "1.2."]
    assert grandchild._add_child_btn is None
    grandchild._add_child()  # no hace nada en el nivel máximo
    assert grandchild._child_cards == []

    grandchild._body.setPlainText("Retiro en bodega")
    data = card.get_data()
    assert data["title"] == "Plazos" and data["content"] == "Entrega en 10 días"
    assert data["children"][0]["children"][0] == {"title": "", "content": "Retiro en bodega", "children": []}
    assert len(data["children"]) == 2


def test_ob01_remove_child_renumbers_descendants(qtbot):
    """OB-01: borrar un hijo renumera los siguientes y sus descendientes."""
    card = _card(qtbot, number="2")
    card.load_children([{"title": "A"}, {"title": "B"}, {"title": "C", "children": [{"title": "C1"}]}])
    assert _numbers(card) == ["2.", "2.1.", "2.2.", "2.3.", "2.3.1."]
    card._child_cards[1].delete_requested.emit()
    _flush_deletes()
    assert _numbers(card) == ["2.", "2.1.", "2.2.", "2.2.1."]
    assert [c["title"] for c in card.get_data()["children"]] == ["A", "C"]
    card.set_number("5")
    assert _numbers(card) == ["5.", "5.1.", "5.2.", "5.2.1."]


# ── OB-02 / OB-03: señales y solo lectura ───────────────────────────────────

def test_ob02_data_changed_bubbles_from_any_level(qtbot):
    """OB-02: editar título o cuerpo en cualquier nivel, agregar o borrar un hijo
    emite ``data_changed`` en la tarjeta raíz."""
    card = _card(qtbot)
    card.load_children([{"title": "A", "children": [{"title": "A1"}]}])
    grandchild = card._child_cards[0]._child_cards[0]
    with qtbot.waitSignal(card.data_changed):
        qtbot.keyClicks(grandchild._title_edit, "x")
    with qtbot.waitSignal(card.data_changed):
        grandchild._body.setPlainText("cuerpo")
    with qtbot.waitSignal(card.data_changed):
        card._child_cards[0]._add_child_btn.click()
    with qtbot.waitSignal(card.data_changed):
        card._child_cards[0]._child_cards[1].delete_requested.emit()


def test_ob03_set_readonly_is_recursive(qtbot):
    """OB-03: solo lectura bloquea título, cuerpo e IA en todos los niveles y oculta
    los botones de agregar; al quitarla vuelven."""
    card = _card(qtbot)
    card.load_children([{"title": "A", "children": [{"title": "A1"}]}])
    every = [card, card._child_cards[0], card._child_cards[0]._child_cards[0]]
    card.set_readonly(True)
    for c in every:
        assert c._title_edit.isReadOnly() and c._body.isReadOnly() and not c._ai_btn.isEnabled()
        assert c._add_child_btn is None or not c._add_child_btn.isVisibleTo(card)
    card.set_readonly(False)
    for c in every:
        assert not c._title_edit.isReadOnly() and not c._body.isReadOnly()
        assert c._add_child_btn is None or c._add_child_btn.isVisibleTo(card)


# ── OB-04: QuoteForm ────────────────────────────────────────────────────────

def test_ob04_form_roundtrip_filters_empty_and_renumbers(quote_editor, session):
    """OB-04: ``set_data`` recrea el árbol; ``get_data`` descarta las tarjetas raíz
    vacías (sin texto en ningún nivel) y conserva las que solo tienen hijos con texto;
    borrar una tarjeta raíz renumera."""
    form = quote_editor.form
    quote = make_quote(session, commit=True)
    quote_editor.svc.open_existing(quote.document_id)
    form.set_data(dataclasses.replace(quote, observations_json=TREE))
    assert form.get_data()["observations_json"] == TREE

    form._add_obs_card()  # vacía
    form._add_obs_card(children=[{"title": "", "content": "solo el hijo"}])
    data = form.get_data()["observations_json"]
    assert len(data) == 3 and data[2]["children"][0]["content"] == "solo el hijo"

    form._obs_cards[0].delete_requested.emit()
    _flush_deletes()
    assert [c._num_label.text() for c in form._obs_cards] == ["1.", "2.", "3."]
    assert form.get_data()["observations_json"][0]["title"] == "Garantía"


def test_ob04_legacy_plain_observations_become_one_card(quote_editor, session):
    """OB-04: una cotización antigua con ``observations`` en texto y sin
    ``observations_json`` se abre con una tarjeta con ese texto."""
    quote = make_quote(session, observations="Texto antiguo\nsegunda línea", commit=True)
    session.execute(text("UPDATE quotes SET observations_json = NULL WHERE document_id = :d"),
                    {"d": quote.document_id})
    session.commit()
    quote_editor.svc.open_existing(quote.document_id)
    cards = quote_editor.form._obs_cards
    assert len(cards) == 1 and cards[0]._body.toPlainText() == "Texto antiguo\nsegunda línea"


def test_ob04_no_observations_gives_none(quote_editor):
    """OB-04: sin tarjetas, o solo vacías, ``observations_json`` es ``None``."""
    form = quote_editor.form
    form._clear_obs_cards()
    assert form.get_data()["observations_json"] is None
    form._add_obs_card()
    form._obs_cards[0].load_children([{"title": "", "content": ""}])
    assert form.get_data()["observations_json"] is None


# ── OB-06: autosave del árbol ───────────────────────────────────────────────

def test_ob06_nested_edit_is_autosaved(quote_editor, session, db_engine):
    """OB-06: escribir en una sub-subsección dispara el autosave y el árbol completo
    queda en ``quotes.observations_json``."""
    quote = make_quote(session, commit=True)
    quote_editor.svc.open_existing(quote.document_id)
    form = quote_editor.form
    form._clear_obs_cards()
    form._add_obs_card(title="Plazos")
    form._obs_cards[0]._add_child_btn.click()
    form._obs_cards[0]._child_cards[0]._add_child_btn.click()
    form._obs_cards[0]._child_cards[0]._child_cards[0]._body.setPlainText("Retiro en bodega")
    assert quote_editor.svc._autosave_timer.isActive()
    flush_autosave(quote_editor)

    with db_engine.connect() as con:
        raw = con.execute(text("SELECT observations_json FROM quotes WHERE document_id = :d"),
                          {"d": quote.document_id}).scalar()
    saved = json.loads(raw)
    assert saved[0]["title"] == "Plazos"
    assert saved[0]["children"][0]["children"][0]["content"] == "Retiro en bodega"


# ── PL-01: lista de plantillas (código sin uso) ─────────────────────────────

def test_pl01_templates_form_rows_and_signals(qtbot):
    """PL-01: ``TemplatesForm`` muestra una fila por plantilla con su uso, reemplaza
    la lista en cada ``set_templates`` y reenvía editar/borrar con el id. (Hoy no
    está conectado a Ajustes: se prueba aislado.)"""
    from docpro_frontend.settings.views.templates_form import TemplatesForm
    from docpro_frontend.settings.widgets.template_row import TemplateRow

    form = TemplatesForm()
    qtbot.addWidget(form)
    form.set_templates([{"id": 7, "name": "Diagnóstico", "usage_count": 3},
                        {"id": 9, "name": "Recomendaciones", "usage_count": 0}])
    _flush_deletes()
    rows = form.findChildren(TemplateRow)
    assert [(r._name_lbl.text(), r._meta_lbl.text()) for r in rows] == [
        ("Diagnóstico", "Sección completa · Usada 3 veces"),
        ("Recomendaciones", "Sección completa · Usada 0 veces")]

    with qtbot.waitSignal(form.edit_template_requested) as edit:
        rows[1]._edit_btn.click()
    with qtbot.waitSignal(form.delete_template_requested) as delete:
        rows[0]._del_btn.click()
    assert (edit.args, delete.args) == ([9], [7])

    form.set_templates([{"id": 1, "name": "Única", "usage_count": 1}])
    _flush_deletes()
    assert [r._name_lbl.text() for r in form.findChildren(TemplateRow)] == ["Única"]
