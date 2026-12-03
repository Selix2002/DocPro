# DocPro — Plan de testing

**Versión 1.0 · 1 de diciembre de 2026 · Base: commit `373b7e7` (v1.0.2)**

Estrategia y catálogo de tests para DocPro. Incluye las reglas de negocio confirmadas con el usuario, que en varios puntos difieren del código actual: los tests marcados **[falla hoy]** describían el comportamiento esperado antes de ajustar la implementación (al 3 dic 2026 todos pasan).

---

## Tabla de contenidos

1. [Resumen de testeabilidad](#1-resumen-de-testeabilidad)
2. [Reglas de negocio confirmadas](#2-reglas-de-negocio-confirmadas)
3. [Infraestructura](#3-infraestructura)
4. [Backend — unitarios e integración](#4-backend--unitarios-e-integración)
5. [Frontend — servicios](#5-frontend--servicios)
6. [Interfaz (pytest-qt)](#6-interfaz-pytest-qt)
7. [Flujos end-to-end](#7-flujos-end-to-end)
8. [Riesgos y bugs detectados](#8-riesgos-y-bugs-detectados)
9. [Orden de implementación](#9-orden-de-implementación)
10. [Supuestos abiertos y tests futuros](#10-supuestos-abiertos-y-tests-futuros)
11. [Anexo — estado de la BD de desarrollo](#11-anexo--estado-de-la-bd-de-desarrollo)
12. [IDs nuevos (v1.0.3–v1.0.6)](#12-ids-nuevos-v103v106)

---

## 1. Resumen de testeabilidad

- **Infraestructura de tests implementada** (`tests/`, 2 dic 2026): pytest + pytest-qt, BD temporal migrada, CI en Linux y Windows. Al 3 dic 2026 los 211 casos del plan tienen test, la suite pasa completa (693 tests) y no queda ningún `xfail`. `backend/test_pdf_quote.py` y `backend/test_pdf_report.py` siguen siendo scripts visuales sin asserts.
- **Backend muy testeable**: repositorios y servicios reciben una `Session` y devuelven DTOs inmutables.
- **Acoplamiento a rutas en import-time**: `db/engine.py` fija la ruta de la BD (raíz del repo en dev) al importarse, `SessionLocal` queda ligado a ese engine y `EncryptionService` calcula `~/.docpro` al cargar el módulo. Se resuelve con el refactor de la sección 3.5.
- **Frontend acoplado a diálogos modales y threads**: los servicios mezclan lógica con `QMessageBox.exec()`, `QFileDialog` y `QThreadPool.globalInstance()`. Requiere parches de diálogos y un pool síncrono.
- **Bugs confirmados empíricamente** (ver sección 8): el parseo convierte `"2.5"` en 25; FTS5 deja tokens obsoletos; `updated_at` no cambia al editar contenido; el cambio de RUT en informes crea un informe nuevo; la restauración de informes pierde la jerarquía; la fecha de emisión de informes no se persiste. Todos corregidos al 3 dic 2026 (ver sección 8).
- **XMP implementado** (3 dic 2026): `pdf_service.py` embebe el documento como JSON en los metadatos XMP; la Fase 7 (importación) puede leerlo.
- Los tests deben correr en **Linux y Windows**.

---

## 2. Reglas de negocio confirmadas

Estas reglas son la fuente de verdad para los resultados esperados.

| Tema | Regla | ¿Coincide con el código actual? |
|---|---|---|
| Transiciones de estado | Solo `Borrador → Finalizado → Enviado → {Aprobado \| Rechazado}`. No se puede aprobar ni rechazar sin haber enviado. No se puede reenviar desde `Enviado`. No hay retroceso. | Sí, desde el 2 dic 2026: `DocumentRepository.update_status` lanza `InvalidTransitionError` |
| IVA desactivado | No se guarda IVA: `iva = 0` y `total = neto` en BD, snapshot, PDF y UI | Sí, desde el 2 dic 2026 (antes guardaba el 19 % igualmente) |
| IVA activo | `iva = round_half_up(neto × 0,19)`, guardado como pesos enteros | Sí, desde el 2 dic 2026 (`services/money.py`) |
| Redondeo CLP | Half-up (2,5 → 3) | Sí, desde el 2 dic 2026 (`services/money.py`) |
| Entrada numérica | La coma es siempre decimal. El punto es separador de miles **solo** si va seguido de grupos exactos de 3 dígitos; en cualquier otro caso es decimal (`"2.5"` → 2,5) | Sí, desde el 2 dic 2026 (`money.parse_number`) |
| RUT | Se normaliza a formato canónico y se valida el DV (módulo 11). RUT nuevos con DV inválido se bloquean; los existentes inválidos se aceptan con aviso | Sí, desde el 2 dic 2026 (`services/rut.py` + migración `d4e5f6a7b8c9`) |
| Numeración | El contador de Ajustes es el **próximo** número a asignar; si está ocupado, el primer libre ≥ contador (entre todos los tipos) | Sí, desde el 2 dic 2026 (`number_service`) |
| Reseteo del contador | Si se resetea por debajo de los existentes, los documentos existentes se renombran con sufijo (`-A`, `-B`, …). Solo los registros de la BD, no los PDFs ya generados ni enviados | Sí, desde el 2 dic 2026: `reset_counter` + confirmación en Ajustes |
| Versionado | Snapshot al crear, uno al salir del editor por sesión de edición (solo si hubo cambios), y al finalizar. Tope de ~20 versiones por documento. Restaurar solo en `Borrador` | Sí, desde el 2 dic 2026: v1 al crear (también informes), versión al salir del editor (Volver, abrir otro, cerrar la app) solo si el contenido cambió, al finalizar; tope de 20 (se poda la más antigua); panel 🕓 para listar y restaurar |
| IA "Mejorar redacción" | Usa todo el texto del campo | Sí (CLAUDE.md dice "texto seleccionado": hay que corregir la documentación) |
| Plataformas de test | Linux y Windows | — |

---

## 3. Infraestructura

### 3.1 Dependencias

Al grupo `dev` del `pyproject.toml` raíz:

| Paquete | Uso |
|---|---|
| `pytest` | Runner |
| `pytest-qt` | `qtbot`, `QApplication` compartida, `waitSignal` |
| `pytest-mock` | `mocker` |
| `pytest-cov` | Cobertura |
| `pytest-timeout` | Evita cuelgues con workers o diálogos |
| `time-machine` | Congelar el reloj con fechas con zona horaria (funciona en Windows) |
| `hypothesis` | Tests de propiedad para parseo numérico, totales y redondeo |

Para leer PDFs se usa `pymupdf`, que ya es dependencia del backend.

### 3.2 Configuración

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
qt_api = "pyside6"
xfail_strict = true
timeout = 60
markers = [
    "ui: tests de interfaz con pytest-qt",
    "e2e: flujos completos",
    "slow: tests lentos",
    "weasyprint: requieren WeasyPrint real (Pango)",
]
```

Entorno: `QT_QPA_PLATFORM=offscreen` (fijado en `conftest.py` antes de importar Qt).

### 3.3 Estructura

```
tests/
├── conftest.py                 # aislamiento, BD temporal, diálogos, mocks
├── factories.py                # make_client / make_quote / make_report
├── data/                       # snapshots JSON, PDFs de prueba
├── backend/
│   ├── repositories/
│   ├── triggers/               # updated_at + FTS5
│   ├── services/               # numeración, totales, estados, versionado
│   ├── pdf/
│   └── migrations/
├── frontend/
│   ├── services/
│   └── ui/
└── e2e/
```

### 3.4 Fixtures clave

| Fixture | Scope | Qué hace |
|---|---|---|
| `guard_real_db` | session, autouse | Registra hash y mtime de `docpro.db` y de `~/.docpro/` al inicio y falla si cambiaron al final |
| `isolated_env` | function, autouse | Redirige `HOME`, `USERPROFILE`, `APPDATA`, `DOCPRO_DB_PATH` y `tempfile.tempdir` a `tmp_path` |
| `migrated_db_template` | session | Crea una BD en tmp y ejecuta `alembic upgrade head` con `Config(backend/alembic.ini)` |
| `db_engine` | function | Copia la plantilla, crea el engine con el listener `PRAGMA foreign_keys=ON`, ejecuta `SessionLocal.configure(bind=…)`. Teardown: `engine.dispose()` (obligatorio en Windows por bloqueo de archivos) |
| `session` | function | `SessionLocal()` con rollback al cerrar |
| `db_at_revision(rev)` | factory | BD migrada solo hasta `rev`, para tests de migración |
| `enc_dir` | function | `EncryptionService(base_dir=tmp_path)` |
| `sync_pool` | function | Reemplaza `QThreadPool` en cada módulo de servicio por un stub cuyo `start(w)` ejecuta `w.run()` de forma síncrona |
| `answer_dialogs` | function | Parchea `QMessageBox.exec`/`clickedButton` para "pulsar" un botón por su texto; parchea `critical`, `warning`, `information` y `QFileDialog.get*FileName` |
| `online` / `offline` | function | Parchea `is_online` en `network`, `gmail_service` y `groq_service` (cada uno lo importa por nombre) |
| `fake_groq` | function | Parchea `groq_service.Groq` con respuestas o excepciones configurables |
| `fake_gmail` | function | `GmailService` con `get_credentials`, `send`, `is_connected` e `is_online` simulados; espía sobre `QDesktopServices.openUrl` |
| `fake_weasyprint` | function | Parchea `pdf_service.HTML` para escribir un PDF mínimo (tests de UI y E2E rápidos) |
| `reset_globals` | function, autouse | Restaura `theme.current` y vacía `worker._active` |
| `main_window` | function | Ventana completa vía `build_window()` (sin hupper ni `sys.exit`) |

### 3.5 Refactor de testeabilidad (aprobado)

1. `db/engine.py`: `_db_path()` respeta la variable de entorno `DOCPRO_DB_PATH` si existe.
2. `EncryptionService.__init__(base_dir: Path | None = None)`; por defecto `~/.docpro`.
3. Extraer `build_window()` de `main()` en `main.py`, para construir la ventana sin hupper, sin migraciones y sin `sys.exit`.

### 3.6 Windows

- CI: matriz `ubuntu-latest` + `windows-latest`, Python 3.13 y `uv`, como job previo al build en `.github/workflows/build.yml`.
- WeasyPrint en Windows requiere Pango (MSYS2). Los tests `@pytest.mark.weasyprint` se instalan con eso en CI y se saltan con motivo explícito si falta en local.
- Bloqueo de archivos: `engine.dispose()`, cerrar documentos de PyMuPDF y de la vista previa antes de limpiar `tmp_path`.
- Parchear `USERPROFILE` y `APPDATA` además de `HOME`. Simular siempre `QDesktopServices.openUrl`: en Windows abriría el cliente de correo real.
- Zona horaria: usar `time-machine` con fechas con zona (`time.tzset` no existe en Windows).
- Nada de comparación de capturas píxel a píxel: las fuentes difieren entre sistemas (`Segoe UI`).
- Abrir archivos con `encoding="utf-8"` explícito; probar nombres con `ñ` y tildes.

---

## 4. Backend — unitarios e integración

Columnas: `ID | Archivo/clase bajo prueba | Caso de prueba | Tipo | Prioridad | Mocks`.

### 4.1 Repositorios

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| BR-01 | `ClientRepository` | `create` + `get_by_rut` devuelve el mismo cliente | integ | P0 | — |
| BR-02 | `ClientRepository` | RUT duplicado → `IntegrityError` | integ | P0 | — |
| BR-03 | `ClientRepository` | RUT inexistente → `NoResultFound`; `update` con kwargs parciales | integ | P1 | — |
| BR-04 | `ClientRepository.delete` | Cliente con documentos → `IntegrityError` por FK (verifica `PRAGMA foreign_keys=ON`) | integ | P1 | — |
| BR-05 | `ClientRepository` | `get_by_rut` encuentra al cliente con cualquier formato (`12.345.678-5`, `12345678-5`, `123456785`) | integ | P0 | — |
| BR-06 | `ClientRepository` | Dos formatos del mismo RUT no crean dos clientes (UNIQUE sobre valor canónico) | integ | P0 | — |
| BR-10 | `QuoteRepository.create` | Crea `documents` (quote, Borrador) + `quotes` + ítems con `position` | integ | P0 | — |
| BR-11 | `QuoteRepository.get_full` | JOIN manual devuelve (doc, quote, ítems ordenados, client); id de un report → `NoResultFound` | integ | P0 | — |
| BR-12 | `QuoteRepository.update` | Reemplaza todos los ítems (IDs nuevos) y recalcula totales | integ | P0 | — |
| BR-13 | `_calc_totals` (parametrizado) | Vacío → 0/0/0; subtotales, neto e IVA en pesos enteros half-up; `total = neto + iva` | unit | P0 | — |
| BR-14 | `_calc_totals` + `show_iva` | IVA desactivado → `iva = 0`, `total = neto`; reactivado → IVA 19 % recalculado | unit | P0 | — |
| BR-15 | `_calc_totals` (hypothesis) | Invariante: neto + iva == total para cualquier conjunto de ítems; casos límite donde bancario ≠ half-up | unit | P0 | — |
| BR-16 | `QuoteRepository.delete` | Cascada borra quotes, quote_items, document_versions y send_log | integ | P0 | — |
| BR-17 | `Document.number` | Número duplicado (también entre quote y report) → `IntegrityError` | integ | P0 | — |
| BR-20 | `ReportRepository.create` | Crea `documents(type=report)` + fila vacía en `reports` | integ | P0 | — |
| BR-21 | `ReportRepository.replace_sections` | Mapea `temp_id` a ids reales con `parent_id` correcto; borra las secciones previas | integ | P0 | — |
| BR-22 | `ReportRepository.get_full` | Orden: raíces primero, luego por `position` | integ | P1 | — |
| BR-23 | `report_sections` | CTE recursiva devuelve un árbol de 3 niveles completo | integ | P1 | — |
| BR-24 | `ReportRepository.delete` | Cascada de secciones e hijos (`parent_id ON DELETE CASCADE`) | integ | P0 | — |
| BR-25 | Persistencia de informe | La fecha de emisión del informe se guarda y se recupera | integ | P0 | — |
| BR-30 | `DocumentRepository.update_status` | `finalized_at` y `sent_at` en formato ISO UTC | integ | P0 | time-machine |
| BR-31 | `DocumentRepository.update_status` | Matriz 5×5 de transiciones: solo B→F, F→E, E→A y E→R son válidas; el resto lanza excepción | integ | P0 | — |
| BR-32 | CHECK constraints | `status='Foo'` o `type='x'` → `IntegrityError` | integ | P1 | — |
| BR-33 | `DocumentRepository.list_history` / `search_fts` | Filtros, orden por `updated_at DESC`; FTS por número, nombre, RUT, observaciones y texto de sección | integ | P1 | — |
| BR-40 | `DocumentVersionRepository.save_snapshot` | `version_num` correlativo por documento | integ | P0 | — |
| BR-41 | `DocumentVersionRepository.restore` (quote) | Ítems reinsertados con IDs nuevos (≠ snapshot); `show_iva` e IVA restaurados | integ | P0 | — |
| BR-42 | `DocumentVersionRepository.restore` | Solo se permite sobre documentos en `Borrador`; en otro estado lanza excepción | integ | P0 | — |
| BR-43 | `DocumentVersionRepository.restore` (report) | La jerarquía padre/hijo se conserva (también desde snapshots antiguos planos) | integ | P0 | — |
| BR-44 | `DocumentVersionRepository` | Con más de 20 versiones se poda la más antigua; `version_num` sigue creciendo y no se reutiliza | integ | P1 | — |
| BR-50 | `SettingRepository` / `CompanyProfileRepository` | Upsert de settings; `save()` dos veces deja una sola fila de perfil | integ | P1 | — |
| BR-51 | `SendLogRepository` / `SectionTemplateRepository` | `log_send` + `list_by_document` en orden desc; `usage_count` por defecto 0 | integ | P2 | — |

### 4.2 Triggers y FTS5

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| BT-01 | trigger `documents_updated_at` | UPDATE de status sin tocar `updated_at` → `updated_at` cambia | integ | P0 | — |
| BT-02 | guarda anti-recursión | UPDATE con `updated_at` explícito → el trigger no lo pisa y no hay recursión | integ | P0 | — |
| BT-03 | `update_quote` / `update_sections` | Editar ítems, observaciones o secciones actualiza `documents.updated_at` **[falla hoy, confirmado]** | integ | P0 | time-machine |
| BT-04 | `updated_at` | Un único formato (UTC ISO `…Z`) en todas las rutas de escritura **[falla hoy]**: `quotes.py:43` y `reports.py:35` usan hora local | integ | P1 | time-machine |
| BT-05 | `fts_documents_ai` | Documento nuevo encontrable por número y RUT | integ | P0 | — |
| BT-06 | `fts_quotes_au` | Observaciones "bomba" → "válvula": la nueva se encuentra y **la vieja no** **[falla hoy, confirmado]** | integ | P0 | — |
| BT-07 | `fts_sections_ai` / `au` / `ad` | Insertar, editar y borrar sección se refleja en la búsqueda, sin tokens obsoletos | integ | P0 | — |
| BT-08 | `fts_clients_au` | Renombrar cliente: el nombre nuevo se encuentra, el viejo no | integ | P0 | — |
| BT-09 | `fts_documents_ad` | Documento borrado no aparece | integ | P0 | — |
| BT-10 | FTS en general | Tras N updates, `MATCH` devuelve un rowid por documento (sin duplicados) | integ | P0 | — |
| BT-11 | FTS + renombrado con sufijo | Tras un reseteo, FTS encuentra `COT-0023-A` | integ | P1 | — |
| BT-12 | tokenizer `unicode61` | "valvula" encuentra "válvula" | integ | P2 | — |

> Nota: `INSERT INTO fts_documents(fts_documents) VALUES('integrity-check')` **pasa** aunque haya tokens obsoletos (verificado). No sirve como único chequeo: BT-06 y BT-07 deben buscar el término viejo.

### 4.3 Servicios del backend

**Numeración (`number_service.py`)**

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| BS-01 | `next_number` | BD vacía y contador 1 → `COT-0001` / `IT-0001`; el contador pasa a 2 | integ | P0 | — |
| BS-02 | `next_number` | El contador es el próximo número: contador 30 → `COT-0030` | integ | P0 | — |
| BS-03 | `next_number` | Si el número del contador ya existe sin sufijo, avanza hasta uno libre (nunca `IntegrityError`) | integ | P0 | — |
| BS-04 | `preview_next_number` | Invariante: preview == lo que asignará `next_number` | integ | P0 | — |
| BS-05 | `next_number` | Números con sufijo (`COT-0023-A`) se ignoran al calcular el máximo | integ | P0 | — |
| BS-06a | `reset_counter` | Con COT-0001..0027, resetear a 1 → existentes con número ≥ 1 pasan a `-A`; el siguiente documento es `COT-0001` | integ | P0 | — |
| BS-06b | `reset_counter` | Segundo reseteo usa el siguiente sufijo libre (`-B`); nunca choca con UNIQUE | integ | P0 | — |
| BS-06c | `reset_counter` | Solo cambia `documents.number`: `send_log`, snapshots y PDFs no se tocan | integ | P1 | — |
| BS-06d | `reset_counter` | Reseteo de informes independiente del de cotizaciones | integ | P1 | — |
| BS-07 | `sync_counter` | Número manual mayor al contador → el contador queda en número + 1 | integ | P1 | — |
| BS-08 | prefijos | Prefijo personalizado; prefijos iguales en quote y report no colisionan | integ | P2 | — |

**Cotizaciones (`services/quote_service.py`)**

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| BS-10 | `create_quote` | Número automático frente a manual; snapshot v1 creado | integ | P0 | — |
| BS-11 | `update_quote` | No crea snapshot (los autosaves no versionan) | integ | P0 | — |
| BS-12 | IVA | `create` y `update` con `show_iva=False` guardan `iva=0`, `total=neto`; alternar True↔False recalcula | integ | P0 | — |
| BS-13 | `finalize` / `approve` / `reject` | Status y timestamps correctos en el camino válido | integ | P0 | time-machine |
| BS-14 | transiciones | Aprobar desde Borrador/Finalizado, finalizar desde Aprobado, reenviar desde Enviado → excepción | integ | P0 | — |
| BS-15 | `duplicate_quote` | Número nuevo, Borrador, mismos ítems, observaciones y `show_iva`; `issue_date` = hoy | integ | P0 | time-machine |
| BS-16 | `_save_snapshot` | El JSON incluye `show_iva` | unit | P1 | — |
| BS-17 | migración de datos IVA | Cotizaciones con `show_iva=0` e `iva>0` se recalculan a `iva=0`, `total=neto` | integ | P0 | — |

**Informes (`services/report_service.py`)**

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| BS-20 | `create_report` | Ignora `data.number` y usa `next_number` | integ | P1 | — |
| BS-21 | `update_sections` | No crea snapshot por autosave | integ | P0 | — |
| BS-22 | `duplicate_report` | Conserva jerarquía de 3 niveles, `content_json` y fecha de emisión | integ | P0 | — |
| BS-23 | `get_firma` | Setting > nombre de empresa como fallback; imagen inexistente → None; `.jpg` → `image/jpeg` | integ | P1 | — |
| BS-24 | `finalize_report` | Status, `finalized_at` y snapshot | integ | P0 | — |

**Política de versionado**

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| BV-01 | servicios de documento | Crear documento → v1 | integ | P0 | — |
| BV-02 | servicios de documento | Varios autosaves en la misma sesión de edición → 0 versiones nuevas | integ | P0 | — |
| BV-03 | servicios de documento | Cerrar sesión de edición con cambios → +1; sin cambios → +0 | integ | P0 | — |
| BV-04 | servicios de documento | Finalizar → +1 | integ | P0 | — |

### 4.4 PDF

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| BP-01 | `pdf_service._fmt_clp` | 0; 1234567 → `$ 1.234.567`; half-up: 2,5 → `$ 3`, 12345,5 → `$ 12.346`; negativos | unit | P0 | — |
| BP-02 | `_fmt_date`, `_fmt_qty`, `_fmt_key`, `_content_lines` | Formatos y entradas inválidas; `_fmt_qty(2.5)` → `2,5` | unit | P1 | — |
| BP-03 | `quote_pdf_filename` / `report_pdf_filename` | `COT-0023_Empresa_Patagonia_SpA.pdf`; elimina `/ \ : *`; conserva ñ y tildes | unit | P0 | — |
| BP-04 | `quote.html.j2` | `show_iva=False` → "I.V.A (0%)", `$ 0`, TOTAL = Neto; `True` → 19 % e IVA en pesos enteros | unit | P0 | `HTML` simulado |
| BP-05 | `quote.html.j2` | Neto + IVA mostrados == Total mostrado (sin diferencia de $1) | unit | P0 | `HTML` simulado |
| BP-06 | `report.html.j2` | Muestra la fecha de emisión guardada, no `created_at` | unit | P0 | `HTML` simulado |
| BP-07 | autoescape | Descripción con `<script>` se escapa | unit | P1 | — |
| BP-08 | `_build_sections_tree` | Numeración 1, 1.1, 1.2, 2; secciones de contexto sin número | unit | P1 | — |
| BP-09 | `render_quote_pdf` / `render_report_pdf` | WeasyPrint real: PDF válido; texto extraído con PyMuPDF contiene número y total | integ | P1 | `weasyprint`, `slow` |
| BP-10 | XMP | Metadatos JSON recuperables desde el PDF — no implementado, `xfail` hasta la Fase 7 | integ | P1 | — |

### 4.5 Migraciones

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| BM-01 | cadena Alembic | Head único, `down_revision` lineal; upgrade base → head en BD vacía | integ | P0 | — |
| BM-02 | schema vs. modelos | Diff de autogenerate vacío (excluyendo `fts_documents` y triggers) | integ | P0 | — |
| BM-03 | idempotencia | `upgrade head` dos veces seguidas no hace nada la segunda | integ | P0 | — |
| BM-04 | `c9e1f04a7b2d` | BD en `a1b2…` con `created_at='CURRENT_TIMESTAMP'` → fecha real; resto intacto | integ | P1 | — |
| BM-05 | `d3e4f5a6b7c8` | BD en `c9e1…` con docs, ítems y secciones → CHECK acepta Aprobado/Rechazado; filas, índices y **triggers** intactos; `integrity_check` ok | integ | P0 | — |
| BM-06 | `e5f6a7b8c9d0` | Índice FTS reconstruido con el nombre actual; existe `fts_clients_au` | integ | P1 | — |
| BM-07 | `f1a2b3c4d5e6` | Cotizaciones existentes quedan con `show_iva=1` | integ | P0 | — |
| BM-08 | defaults | Inserts sin `status` ni `created_at` producen `Borrador` y fecha real, no los literales `'Borrador'` (con comillas) ni `'CURRENT_TIMESTAMP'` **[falla hoy, confirmado en BD]** | integ | P1 | — |
| BM-09 | migración RUT | Normaliza RUT existentes sin perder documentos; los inválidos se conservan marcados | integ | P0 | — |
| BM-10 | migración IVA | Ver BS-17 | integ | P0 | — |
| BM-11 | deriva de esquema | Columnas y triggers de una BD dada == los de una BD migrada desde cero | integ | P2 | — |
| BM-12 | downgrades | `d3e4` lleva Aprobado/Rechazado a Enviado; `a1b2` es idempotente | integ | P2 | — |

---

## 5. Frontend — servicios

### 5.1 `QuoteService` (autosave y acciones)

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| FS-01 | `_on_field_changed` | Ráfaga de 5 cambios → un solo `_do_autosave` 800 ms después del último; estado "saving" | integ | P0 | qtbot, `sync_pool` |
| FS-02 | `_on_field_changed` | Sin RUT o nombre, status ≠ Borrador o `_loading=True` → no arranca el timer | integ | P0 | qtbot |
| FS-03 | `_do_autosave` rama 1 | Cliente nuevo + cotización nueva; RUT existente reutiliza el cliente | integ | P0 | `sync_pool` |
| FS-04 | `_do_autosave` rama 2 (v1.0.2) | Cotización existente + RUT nuevo → reasigna `client_id`, mismo `document_id`, mismo número | integ | P0 | `sync_pool` |
| FS-05 | `_do_autosave` rama 2 | RUT de cliente existente → reasigna y actualiza los datos del cliente | integ | P0 | `sync_pool` |
| FS-06 | `_do_autosave` rama 3 | Cliente conocido: sin documento → `create`; con documento → `update` | integ | P0 | `sync_pool` |
| FS-07 | `_do_autosave` | `show_iva` llega a la BD en las 3 ramas | integ | P0 | `sync_pool` |
| FS-08 | `_do_autosave` | RUT nuevo con DV inválido → no guarda y muestra error de validación | integ | P0 | `sync_pool` |
| FS-09 | `_do_autosave` | Carrera: un segundo timeout antes de `_on_created` no crea un segundo documento **[falla hoy]** | integ | P0 | pool real + latencia |
| FS-10 | `_on_back` | Timer activo → guarda y luego emite `navigation_back` | integ | P0 | qtbot |
| FS-11 | `_on_autosave_error` | Limpia `_pending_back` y `_pending_finalize` **[falla hoy]** | integ | P1 | `sync_pool` |
| FS-12 | `_on_finalize` | Sin documento → guarda y finaliza; queda en solo lectura, número bloqueado, snapshot creado | integ | P0 | `answer_dialogs` |
| FS-13 | approve / reject / duplicate / delete | Cancelar no hace nada; confirmar ejecuta la acción y navega o abre el nuevo documento | integ | P1 | `answer_dialogs` |
| FS-14 | cambio de número | Número en uso → aviso; libre → se actualiza y se sincroniza el contador | integ | P1 | `answer_dialogs` |
| FS-15 | `open_new_for_client` | El prefill no dispara autosave (no crea borradores fantasma) | integ | P1 | `sync_pool` |
| FS-16 | salir del editor | Al salir con cambios se crea una versión (BV-03) | integ | P0 | `sync_pool` |
| FS-17 | `_on_send_gmail` | Offline → mailto; sin cuenta → mailto; online y conectado → compositor | integ | P0 | `fake_gmail` |
| FS-18 | `_on_send_gmail` | Desde `Enviado` no se puede reenviar (ni vía Gmail ni mailto) | integ | P0 | `fake_gmail` |
| FS-19 | `_send_email_via_gmail` | Éxito → 1 fila en `send_log`, status Enviado, `sent_at`; excepción en `send` → sin log ni cambio de status | integ | P0 | `fake_gmail` |
| FS-20 | `_offer_mailto` | Abre `mailto:…?subject=Cotizaci%C3%B3n…`; "Marcar como Enviado" → log + Enviado (solo desde Finalizado); "No" → nada | integ | P0 | `answer_dialogs`, espía `openUrl` |
| FS-21 | vista previa | Doble buffer slot 0/1; bloqueo evita renders concurrentes; un error desbloquea | integ | P2 | `fake_weasyprint` |

### 5.2 `ReportService`

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| FS-30 | `_do_autosave` | Crea cliente + informe con "Trabajo efectuado" (`content_json`, `position=0`) | integ | P0 | `sync_pool` |
| FS-31 | `_do_autosave` | Cambio de RUT en informe existente → reasigna el cliente sin crear documento nuevo | integ | P0 | `sync_pool` |
| FS-32 | `_do_autosave` | La fecha de emisión se persiste | integ | P0 | `sync_pool` |
| FS-33 | `_apply_sections` | Subsecciones con padre; `extra_fields` a snake_case; colisión con "fecha"; `position` duplicada no rompe `temp_id` | unit | P1 | — |
| FS-34 | envío | Mismas reglas que FS-17 a FS-20 | integ | P1 | `fake_gmail` |

### 5.3 Ajustes, cifrado y backup

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| FS-40 | `SettingsService` | `load_all` → `has_unsaved_changes()` False; tocar cada uno de los 4 formularios → True; revertir → False | integ | P0 | qtbot |
| FS-41 | `SettingsService.save_all` | Persiste perfil, `firma.*`, prefijos, contadores, tema y `groq_model`; la key queda cifrada | integ | P0 | `enc_dir` |
| FS-42 | `SettingsService` | Gmail connect/disconnect y backup no cambian el estado dirty | integ | P1 | `enc_dir` |
| FS-43 | numeración | "Próxima" mostrada == número asignado; contador ausente → 1 | integ | P0 | — |
| FS-44 | numeración | Guardar un contador por debajo de lo existente pide confirmación y renombra con sufijo | integ | P0 | `answer_dialogs` |
| FS-45 | `_on_backup_restore` | `engine.dispose()` + `load_all`; luego migra el backup restaurado si es de una revisión antigua | integ | P1 | `answer_dialogs` |
| FS-50 | `EncryptionService` | Genera `secret.key` o reutiliza el existente; roundtrip de key Groq y token dict; los `.enc` no contienen texto plano | unit | P0 | `enc_dir` |
| FS-51 | `EncryptionService` | Key distinta o corrupta → error manejado (no rompe `load_all`) | unit | P1 | `enc_dir` |
| FS-52 | `BackupService.export` | Copia byte a byte; cancelar → None | integ | P1 | `QFileDialog` |
| FS-53 | `BackupService.restore` | Rechaza archivos no SQLite; con Cancelar no toca la BD | integ | P0 | dialogs |

### 5.4 Búsqueda, historial y clientes

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| FS-60 | `SearchService` | Debounce de 250 ms: ráfaga → 1 query; resultados obsoletos (`qid`) se descartan; menos de 2 caracteres → [] | integ | P1 | qtbot |
| FS-61 | `search_service._sanitize` | Quita `"()*:^\`; tokens como prefijo `"tok"*`; "COT-0023" y "COT-0023-A" no rompen `MATCH` | unit | P0 | — |
| FS-62 | `history_service._fetch_history` | Paginación (página fuera de rango se acota), filtros, orden, búsqueda | integ | P1 | — |
| FS-63 | `history_service._rel_time` | Un timestamp UTC se muestra en hora local correcta (sin desfase de 3–4 h) **[falla hoy]** | unit | P1 | time-machine |
| FS-64 | `clients_service` | Paginación y búsqueda por nombre, RUT (cualquier formato) y email; borrar cliente con documentos → `ValueError` con mensaje | integ | P0 | — |

### 5.5 RUT

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| FS-70 | utilidad de RUT | Normaliza `12345678-5`, `123456785`, `12.345.678-5`, `12.345.678-k` al formato canónico | unit | P0 | — |
| FS-71 | utilidad de RUT | DV módulo 11, incluidos `K` y `0`; tabla de RUT válidos e inválidos | unit | P0 | — |
| FS-72 | utilidad de RUT (hypothesis) | `normalizar(normalizar(x)) == normalizar(x)` | unit | P1 | — |

### 5.6 Groq, Gmail y red

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| FS-80 | `GroqService.improve_text` | Offline → (None, None) sin llamar a la API; usa todo el texto del campo | unit | P0 | `fake_groq`, `offline` |
| FS-81 | `GroqService.improve_text` | `APIStatusError` → prueba el siguiente modelo; `AuthenticationError` → aborta | unit | P1 | `fake_groq` |
| FS-82 | `GroqService.validate` | Vacía, inválida, sin conexión, válida | unit | P1 | `fake_groq` |
| FS-83 | `GmailService.get_credentials` | Sin token; válido; expirado con refresh ok (guarda con email); `RefreshError` → limpia el token | unit | P0 | `Credentials` simulado |
| FS-84 | `GmailService.send` | MIME correcto: To, Subject con tildes codificado RFC 2047 (regresión, verificado que hoy funciona), PDF + extras con filename | unit | P1 | `build` simulado |
| FS-85 | `build_mailto` / `network.is_online` | Subject codificado; `is_online` true/false; el socket se cierra | unit | P1 | socket |

---

## 6. Interfaz (pytest-qt)

| ID | Archivo/clase | Caso de prueba | Tipo | Prio | Mocks |
|---|---|---|---|---|---|
| UI-01 | `DashboardWidget` | Botones de nueva cotización/informe/ajustes emiten sus señales; las tabs cambian de vista | UI | P1 | — |
| UI-02 | `DashboardWidget` | "Próxima" del dashboard == "Próxima" de Ajustes | UI | P0 | — |
| UI-03 | `search_dropdown` | Muestra resultados y emite `document_opened(id, 'cot'/'inf')` | UI | P1 | `sync_pool` |
| UI-10 | `ItemsTable` | Escribir cantidad y precio → subtotal y `totals_changed(neto, iva, total)` en pesos enteros | UI | P0 | — |
| UI-11 | `items_table._parse_float` | Matriz de la regla de parseo (tabla abajo) | unit | P0 | — |
| UI-12 | `ItemsTable` (hypothesis) | Ida y vuelta: `set_data(x)` → `get_data()` == x; se muestra con coma decimal (`2,5`) | UI | P0 | — |
| UI-13 | `ItemsTable` | Agregar o eliminar fila recalcula totales y renumera posiciones | UI | P1 | — |
| UI-14 | `TotalsBar` | IVA off → "IVA (0%)", `$ 0`, Total = Neto; on → restaura; Neto + IVA == Total mostrado | UI | P0 | — |
| UI-15 | `QuoteForm` | El toggle IVA emite `field_changed` y se propaga a la tabla | UI | P0 | — |
| UI-16 | `QuoteForm.set_readonly` | Deshabilita fecha, observaciones, ítems, botón IA y toggle IVA | UI | P0 | — |
| UI-17 | `QuoteForm` | El campo de número queda bloqueado en documentos ya guardados **[falla hoy]** | UI | P1 | — |
| UI-18 | `QuoteHeader.set_status` | Botones por estado: Borrador (finalizar, eliminar), Finalizado (enviar), Enviado (aprobar, rechazar), Aprobado/Rechazado (ninguna acción de estado) | UI | P0 | — |
| UI-19 | `ClientSection` | RUT de 3 o más caracteres → `rut_entered`; `fill_client` no emite (usa `textEdited`) | UI | P0 | — |
| UI-20 | autocompletado por RUT | RUT existente (cualquier formato) → campos llenos y badge "found"; inexistente → "not_found" conservando los campos | UI | P0 | `sync_pool` |
| UI-21 | `ClientSection` | RUT existente con DV inválido → aviso visible sin bloquear; RUT nuevo inválido → error | UI | P0 | `sync_pool` |
| UI-22 | `NewClientDialog` | Validación de campos requeridos y del RUT; aceptar crea el cliente | UI | P1 | — |
| UI-23 | `QuoteHeader` | Etiquetas de autosave idle/saving/saved/error; Ctrl+S lanza la vista previa | UI | P1 | — |
| UI-30 | `SectionsList` / `SectionBlock` | Agregar, eliminar y reordenar secciones y subsecciones; posiciones consecutivas | UI | P0 | — |
| UI-31 | `TrabajoSection` / Observaciones | Campos fijos y extra; Observaciones opcional on/off | UI | P1 | — |
| UI-32 | `MetaRow` (informe) | La fecha de emisión cargada es la guardada, no la de hoy | UI | P0 | `sync_pool` |
| UI-33 | `ReportHeader` | Botones según estado (misma matriz que UI-18 sin aprobar/rechazar) | UI | P1 | — |
| UI-40 | `ClientsWidget` | Alternar grid/tabla; filtro → `load(params)`; paginación deshabilitada en los extremos | UI | P1 | `sync_pool` |
| UI-41 | `ClientFormDialog` | Crear y editar; RUT duplicado (en cualquier formato) muestra error | UI | P0 | `sync_pool` |
| UI-42 | `client_card` | "Nueva cotización" emite `create_quote_for_client(id)`; badge de RUT inválido | UI | P1 | — |
| UI-50 | `HistoryWidget` | Filtros vuelven a la página 0; paginación; la fila abre el documento con el tipo correcto | UI | P1 | `sync_pool` |
| UI-60 | `back_to_dashboard` | Cambio sin guardar + "← Inicio" → diálogo; Cancelar se queda; "Volver sin guardar" navega | UI | P0 | `answer_dialogs` |
| UI-61 | `AppearanceForm` | El chip emite `theme_changed` y `theme.current` cambia | UI | P1 | — |
| UI-62 | tema | "Volver sin guardar" revierte el tema previsualizado **[falla hoy]** | UI | P1 | `answer_dialogs` |
| UI-63 | tema | Los widgets existentes se re-estilizan en vivo y "system" detecta el SO — `xfail` hasta implementarlo | UI | P2 | — |
| UI-64 | `GroqForm` / `GmailForm` | `validate_requested(key, model)`; estados de tile y card | UI | P1 | `fake_groq` |
| UI-65 | `CounterRow` | "Próxima" == número que se asignará; valor por debajo de lo existente muestra aviso de renombrado | UI | P0 | — |
| UI-70 | `EmailComposerDialog` | Prefill de destinatario, asunto y cuerpo; el PDF aparece adjunto | UI | P0 | — |
| UI-71 | `EmailComposerDialog` | Agregar y quitar extras; más de 25 MB → aviso y no acepta | UI | P1 | `QFileDialog` |
| UI-72 | `EmailComposerDialog` | Destinatario vacío o inválido → no acepta **[falla hoy]** | UI | P1 | — |
| UI-80 | `AiImproveButton` | Campo vacío → no lanza worker | UI | P0 | — |
| UI-81 | `AiImproveButton` | Clic → deshabilitado "Mejorando…" → burbuja con la sugerencia; el campo original no cambia | UI | P0 | `fake_groq`, `sync_pool` |
| UI-82 | `SuggestionBubble` | Aplicar reemplaza todo el texto del campo; Rechazar lo deja intacto y oculta la burbuja | UI | P0 | — |
| UI-83 | `AiImproveButton` | Modelo de respaldo → `FallbackToast`; sin API key → tooltip y botón rehabilitado | UI | P1 | `fake_groq` |
| UI-84 | `AiImproveButton` | Offline → deshabilitado antes del clic **[falla hoy]** | UI | P1 | `offline` |
| UI-85 | botón 🕓 de versiones | Deshabilitado en documentos sin guardar; el panel lista versiones y restaura solo en Borrador | UI | P2 | — |

**Matriz de parseo numérico (UI-11)**

| Entrada | Esperado | Motivo |
|---|---|---|
| `2.5` | 2.5 | Punto sin grupo de 3 → decimal |
| `10.00` | 10.0 | Ídem |
| `1.2345` | 1.2345 | Ídem |
| `1.234` | 1234 | Grupo exacto de 3 → miles |
| `1.234.567` | 1234567 | Miles |
| `1,5` | 1.5 | Coma decimal |
| `1.234,56` | 1234.56 | Miles + coma decimal |
| `$ 10.000` | 10000 | Símbolo y espacios se ignoran |
| `1.23.4` | inválido | Agrupación incoherente |
| `abc`, `-5` | inválido | No numérico o negativo |

---

## 7. Flujos end-to-end

Todos usan BD temporal migrada, `answer_dialogs`, `fake_gmail` y la ventana de `build_window()`. Solo el flujo 1 usa WeasyPrint real.

1. **Ciclo completo de cotización.** Dashboard → Nueva cotización → RUT válido nuevo + nombre → 2 ítems (uno con `2.5`, otro con `1.234`) → esperar 800 ms → en la BD: cliente, documento Borrador, cantidades 2.5 y 1234, totales en pesos enteros → IVA off → `iva=0`, `total=neto` → Finalizar → snapshot creado y formulario en solo lectura → Exportar PDF → el texto contiene "I.V.A (0%)" y TOTAL = Neto → Enviar (Gmail online y conectado) → `Enviado`, 1 fila en `send_log` → el botón de enviar ya no está → Aprobar → `Aprobado`.
   **Esperado:** aparece en el historial como Aprobado; ningún intento de transición inválida tiene efecto.
2. **Cambio de RUT.** Abrir una cotización existente → cambiar a un RUT nuevo válido → autosave.
   **Esperado:** mismo `document_id` y número, `client_id` nuevo, cantidad de documentos igual, FTS encuentra el RUT nuevo y no el viejo. Repetir con un informe.
3. **Informe técnico.** Nuevo → RUT existente en otro formato (se autocompleta) → fecha de emisión distinta de hoy → Trabajo efectuado + 2 secciones con subsecciones → autosave → salir y volver a abrir: fecha conservada y una versión nueva → Finalizar → PDF con numeración 1 / 1.1 / 2 y la fecha elegida → Duplicar → jerarquía preservada → Enviar offline → mailto → "Marcar como Enviado".
   **Esperado:** `Enviado` + `send_log`; `openUrl` llamado con el asunto codificado.
4. **Numeración y reseteo.** Con COT-0001..0005 existentes, fijar el contador de cotizaciones en 1 en Ajustes → confirmar → Guardar.
   **Esperado:** los existentes pasan a `COT-000N-A`; Ajustes y dashboard muestran "Próxima: COT-0001"; la nueva cotización recibe `COT-0001`; la búsqueda encuentra `COT-0003-A`; `send_log` y snapshots intactos. Luego, modificar otro campo y pulsar "← Inicio" → diálogo de guardia → Cancelar se queda.
5. **Backup y restauración.** Crear datos → exportar backup → borrar una cotización → restaurar el backup.
   **Esperado:** la cotización vuelve, la búsqueda funciona y el dashboard se refresca sin reiniciar. Variante con un backup de revisión antigua: se migra al restaurar.
6. **Smoke de pantallas.** Sobre una BD de ejemplo, recorrer dashboard, historial, clientes, ajustes, cotización nueva/borrador/aprobada, informe nuevo/existente, compositor y burbuja de IA, capturando cada una con `grab()`.
   **Esperado:** sin excepciones, sin escrituras en la BD (hash igual antes y después). Sin comparación de píxeles.

---

## 8. Riesgos y bugs detectados

Leyenda de estado: **Confirmado** (reproducido), **Código** (visto en el código), **Descartado**, **Resuelto** (corregido; sus tests ya no son xfail).

| # | Ubicación | Descripción | Estado | Tests |
|---|---|---|---|---|
| 1 | `quote/views/items_table.py:24`, `:111`, `:113` | `_parse_float` borra todos los puntos y `set_data` escribe `"2.5"`: al reabrir una cotización con 2,5 y editarla, se guarda 25. `"10.00"` → 1000 | Resuelto (2 dic 2026): `money.parse_number`; celdas inválidas marcadas en rojo | UI-11, UI-12 |
| 2 | `services/report_service.py:142` (frontend) | Con `client_id is None` siempre crea un informe nuevo, aunque `doc_id` exista: el cambio de RUT duplica el informe y deja huérfano el original | Resuelto (2 dic 2026): se reasigna el cliente (nuevo o existente) al mismo documento | FS-31 |
| 3 | `services/report_service.py:108` (backend) + `document_versions.py:99` | El snapshot de informes es plano (`parent_id`) y `_insert_sections` espera `children`: restaurar deja todas las secciones como raíz | Resuelto (2 dic 2026): snapshot anidado (`version` 2) sin IDs; restore acepta también el formato plano antiguo | BR-43 |
| 4 | `baa89440b9ab_initial_schema.py:172, 190, 198, 212, 226, 242, 252` | `'delete'` en FTS5 sin contenido con valores `''` en lugar de los originales: quedan tokens obsoletos | Resuelto (3 dic 2026): FTS con `contentless_delete=1`; cada trigger borra la fila por `rowid` y la reinserta (migración `f7a8b9c0d1e2`) | BT-06, BT-07 |
| 5 | `quotes.py:69`, `reports.py:48` | Editar contenido no toca `documents`, así que `updated_at` no cambia | Resuelto (3 dic 2026): `QuoteRepository.update`, `replace_sections` y `set_issue_date` actualizan `documents.updated_at` | BT-03 |
| 6 | `quotes.py:43`, `reports.py:35` vs. `initial_schema.py:156`, `documents.py:62` | Formatos y zonas de `updated_at` mezclados (10 locales, 6 UTC en la BD de desarrollo); `history_service.py:136` interpreta UTC como hora local | Resuelto (3 dic 2026): escrituras nuevas en UTC `…Z` (`utc_now()`); `_rel_time` interpreta `…Z` como UTC (historial y dashboard). Los valores antiguos en hora local se dejan así | BT-04, FS-63 |
| 7 | `counter_row.py:90`, `number_service.py:44`, `:68`, `settings_service.py:80`, `quote_form.py:100` | Ajustes muestra el contador como "Próxima" pero se asigna contador + 1; el preview ignora el contador; la cotización envía el número del preview tal cual. Visible en la interfaz: dashboard "COT-0028" vs. Ajustes "COT-0025" | Resuelto (2 dic 2026): contador = próximo número, primer libre ≥ contador entre todos los tipos (también resuelve los prefijos iguales, BS-08), `reset_counter` renombra con sufijo tras confirmar, Ajustes y dashboard muestran el mismo número, el cambio manual de número sincroniza el contador | BS-01..08, FS-14, FS-43, FS-44, UI-02, UI-65, BT-11, E2E 4 |
| 8 | `quote_service.py:152-176` (frontend) | Autosave sin guarda de guardado en curso: un segundo timeout antes del callback puede crear un segundo documento | Resuelto (3 dic 2026): guarda `_saving` / `_save_again` en cotizaciones e informes: un segundo autosave espera al primero y luego guarda lo pendiente | FS-09 |
| 9 | `quote_service.py:226`, `report_service.py:204` (frontend) | `_on_autosave_error` no limpia `_pending_back` ni `_pending_finalize` | Resuelto (3 dic 2026): `_on_autosave_error` limpia `_pending_back` y `_pending_finalize` (cotizaciones e informes) | FS-11 |
| 10 | `documents.py:59` + `approve_quote` / `reject_quote` | Sin validación de transiciones en el backend | Resuelto (2 dic 2026): `ALLOWED_TRANSITIONS` + `InvalidTransitionError` en `update_status`; la UI muestra el error al aprobar o rechazar | BR-31, BS-14, E2E 1 |
| 11 | `quote_service.py:122` (backend), `document_versions.py:60-82` | El snapshot no guarda `show_iva`; `restore()` lleva cualquier estado a Borrador | Resuelto (2 dic 2026): el snapshot guarda `show_iva`; `restore()` solo en Borrador y recupera `show_iva` y `observations_json` | BR-41, BR-42, BS-16 |
| 12 | `report_service.py:43` (backend) | Un snapshot por autosave de informe (98 versiones para 16 documentos en la BD de desarrollo) | Resuelto (2 dic 2026): el autosave no versiona; versión al salir del editor | BS-21, BV-02 |
| 13 | `report/views/meta_row.py:53`, `report_form.py:100`, `report.html.j2:306` | La fecha de emisión del informe no se guarda; el PDF usa `created_at` y al reabrir se muestra la fecha de hoy | Resuelto (2 dic 2026): columna `reports.issue_date` (migración `e6f7a8b9c0d1`, rellena con la fecha de `created_at`) | BR-25, BP-06, UI-32 |
| 14 | `quote_form.py` (`reset`, `_on_loaded`) | El campo de número queda editable en documentos guardados, incluso Aprobados; lo escrito se ignora en silencio | Resuelto (3 dic 2026): `lock_number()` al cargar un documento guardado (cotizaciones e informes); el número solo cambia con ✎ | UI-17 |
| 15 | `repositories/quotes/quotes.py` (`_calc_totals`) | Con IVA desactivado se guarda igualmente el 19 % (contradice la regla confirmada) | Resuelto (2 dic 2026): `calc_totals(show_iva)` + migración `c2d3e4f5a6b7` para los datos existentes | BR-14, BS-12, BS-17 |
| 16 | `pdf_service.py:116`, `items_table.py:20` | Redondeo bancario en lugar de half-up | Resuelto (2 dic 2026): `services/money.py` en repositorio, PDF y UI | BR-13, BR-15, BP-01, UI-10, UI-14 |
| 17 | `pdf_service.py` (`render_*`) | No embebe metadatos XMP; bloquea la Fase 7 | Resuelto (3 dic 2026): `pdf_service` escribe el documento como JSON en XMP (`docpro:data`) con PyMuPDF tras renderizar | BP-10 |
| 18 | `quote_service.py:1094` (frontend) | Envía el correo antes de confirmar en BD: si el commit falla, el correo sale sin registro | Resuelto (3 dic 2026): el envío se registra (sin confirmar) antes de llamar a Gmail y se confirma después | FS-19 |
| 19 | `backup_service.py:69` | Restaura sobre la BD en uso y no migra después: un backup antiguo rompe la app hasta reiniciar | Resuelto (3 dic 2026): se cierran las conexiones antes de copiar, se migra el backup a head y, si falla, se vuelve a la BD previa (`.pre-restore`) | FS-45 |
| 20 | `encryption_service.py:5-9` | Rutas calculadas al importar; `InvalidToken` sin manejar; el archivo es `groq_key.enc` pero CLAUDE.md dice `groq_api.enc` | Resuelto (3 dic 2026): clave corrupta o distinta → secretos como no configurados (sin excepción); al guardar se aparta la clave dañada. El archivo real es `groq_key.enc` (CLAUDE.md corregido) | FS-50, FS-51 |
| 21 | `theme.py:97`, `main.py:172` | `activate()` solo cambia el diccionario (no re-estiliza ni detecta el SO); descartar cambios no revierte el tema | Resuelto (3 dic 2026): `activate()` re-estiliza en vivo los widgets existentes, `system` sigue al SO (también al cambiar) y "Volver sin guardar" recarga el tema guardado | UI-62, UI-63 |
| 22 | `ai_improve_button.py:44`, `settings_service.py:105` | El botón no se deshabilita offline; el modelo por defecto es `llama-3.3-70b-versatile` y CLAUDE.md dice `llama3-70b-8192` | Resuelto en parte (3 dic 2026): el botón se deshabilita sin conexión (`services/connectivity.py`, comprobación en un worker). **Queda:** el modelo por defecto es `llama-3.3-70b-versatile` y CLAUDE.md dice `llama3-70b-8192` | UI-84 |
| 23 | `network.py:6`; `quote_service.py:551`, `:647` | El socket no se cierra; `is_online()` se llama en el hilo de UI (bloqueo de hasta 2 s por llamada) | Resuelto en parte (3 dic 2026): el socket se cierra. **Queda:** el envío llama a `is_online()` en el hilo de la UI | FS-85 |
| 24 | `client_section.py:188-193` | RUT sin normalización ni validación; una consulta por tecla con respuestas que pueden llegar desordenadas. 6 de 8 RUT de la BD de desarrollo tienen DV inválido | Resuelto en parte (2 dic 2026): `services/rut.py` normaliza y valida; el repositorio guarda y busca en formato canónico; migración `d4e5f6a7b8c9` para los datos existentes; RUT nuevo inválido no se guarda (aviso en rojo), existente inválido se acepta con aviso y badge en Clientes; la búsqueda de clientes acepta cualquier formato; la consulta empieza con 3 caracteres tecleados. **Queda:** una consulta por tecla, sin descartar respuestas desordenadas | BR-05, BR-06, BM-09, FS-08, FS-64, FS-70..72, UI-19..22, UI-41, UI-42 |
| 25 | `email_composer_dialog.py:142` | No valida el destinatario | Resuelto (3 dic 2026): el compositor exige uno o más correos válidos separados por comas | UI-72 |
| 26 | `history_service.py:82` | Búsqueda del historial con ILIKE sobre número y nombre, no FTS (no busca por RUT ni contenido) | Resuelto (3 dic 2026): el historial combina número y cliente (sin mayúsculas ni tildes) con los resultados FTS (RUT y contenido) | FS-62 |
| 27 | `quote_service.py:707`, `:738` (frontend) | `_create_quote` y `_update_quote` son código muerto que no propaga `show_iva` | Código | — |
| 28 | `baa89440b9ab_initial_schema.py` | Defaults literales: `'Borrador'` con comillas y `'CURRENT_TIMESTAMP'` como texto (8/8 clientes, 4/5 `send_log`, 98/98 versiones en la BD de desarrollo) | Resuelto (3 dic 2026): defaults reales parcheados en `sqlite_master` (`f7a8b9c0d1e2`) y en los modelos | BM-08 |
| 29 | BD de desarrollo | Deriva de esquema por el bug de CASCADE de la antigua `d3e4`: faltaban `show_iva` y 5 triggers FTS. Reparada; ninguna instalación de usuario afectada | Confirmado, resuelto | BM-11 |
| 30 | `gmail_service.py:133` | Asunto con tildes mal codificado | Descartado (se codifica bien en RFC 2047) | FS-84 (regresión) |
| 31 | `a1b2c3d4e5f6` | Con la columna `city` presente, el upgrade falla al renombrar la tabla temporal (`no such table: main.clients` en `fts_documents_ai`) | Resuelto (3 dic 2026): `ALTER TABLE … DROP COLUMN` nativo | BM-12 |
| 32 | `b1c2d3e4f5a6` / modelo `Quote` | `observations_json` es TEXT en la BD y VARCHAR en el modelo: autogenerate ve deriva | Resuelto (3 dic 2026): el modelo usa `Text` | BM-02 |
| 33 | `quote.html.j2` (`render_obs`) | Una subsección vacía se omite pero consume su número (`1.2.` sin `1.1.`) | Resuelto (3 dic 2026): filtro `prune_obs` antes de numerar | OB-05 |
| 34 | editor de cotizaciones (v1.0.5) | Solo guardaba `observations_json` y dejaba `observations` en NULL: las observaciones salían de la búsqueda | Resuelto (3 dic 2026): `observations` guarda el texto plano del árbol; la migración `f7a8b9c0d1e2` rellena los existentes | FS-06 |
| 35 | `quote_service._save_with_client` (frontend) | Escribir el RUT de otro cliente existente en una cotización guardada no reasignaba `documents.client_id` | Resuelto (3 dic 2026) | FS-05 |
| 36 | `clients_service._search_filter` | `ILIKE` de SQLite solo ignora mayúsculas en ASCII: "ñandú" no encontraba "Ñandú" | Resuelto (3 dic 2026): función SQL `docpro_fold` (sin mayúsculas ni tildes) | FS-64 |
| 37 | `GmailService.send` | Con ñ o tildes en el nombre del PDF, el adjunto llegaba sin nombre | Resuelto (3 dic 2026): parámetro `filename` en RFC 2231 | FS-84 |
| 38 | `theme` | Modo oscuro a medias: los colores claros fijos (~600 en 58 archivos) no cambiaban; tarjetas blancas con texto claro invisible | Resuelto (3 dic 2026): hojas normalizadas por rol (fondo/texto/borde) al activar y al vuelo; paleta de Qt según el tema | MO-01..MO-03 |
| 39 | `ZoomableView` | Los diálogos abiertos desde un editor (Duplicar, Eliminar, …) salían como un rectángulo negro: Qt los embebía en la escena con zoom | Resuelto (3 dic 2026): se re-parentan a la ventana principal al crearse | MO-04 |

---

## 9. Orden de implementación

1. **Fase 0 — Infraestructura.** Refactor de la sección 3.5, `conftest.py` con todas las fixtures, factories, configuración de pytest y CI en Linux y Windows.
2. **Fase 1 — Reglas de negocio (P0).** Transiciones (BR-31, BS-14, FS-18), IVA y redondeo (BR-13..15, BS-12, BS-17, BP-01, BP-04, BP-05, UI-14), parseo (UI-11, UI-12), RUT (BR-05, BR-06, FS-70..72, FS-08, UI-21, BM-09), numeración y reseteo (BS-01..06, FS-43, FS-44, UI-02, UI-65), fecha del informe (BR-25, BP-06, FS-32, UI-32) y cambio de RUT en informes (FS-31). Estos tests fallan hasta que se ajuste el código.
3. **Fase 2 — Datos.** Triggers y FTS (BT-*), versionado (BR-40..44, BS-11, BS-21, BV-*) y migraciones (BM-*).
4. **Fase 3 — Servicios del frontend.** Autosave y carreras (FS-01..16), envío (FS-17..21, FS-34), ajustes, cifrado y backup (FS-40..53), búsqueda e historial (FS-60..64), Groq y Gmail (FS-80..85).
5. **Fase 4 — Interfaz y E2E.** UI-* restantes, los 6 flujos E2E, PDFs reales con WeasyPrint (BP-09) y cobertura con `pytest-cov`.

---

## 10. Supuestos abiertos y tests futuros

### Supuestos (asumidos, por confirmar)

1. Los sufijos de renombrado son letras consecutivas (`-A`, `-B`, …) y se aplican a los documentos con número ≥ al valor del reseteo.
2. Los subtotales y el neto también se redondean a pesos enteros con half-up, igual que el IVA.
3. La versión al salir del editor solo se crea si el contenido cambió desde el último snapshot.
4. Los snapshots conservan el número original del documento aunque después se renombre con sufijo.
5. El formato canónico del RUT es `12.345.678-5` (con puntos y guion, K en mayúscula), como el de los datos existentes.

### Tests futuros (Fase 7 — importación de PDF, no implementada)

- Roundtrip sin pérdidas: exportar → importar cotización e informe y comparar todos los campos, incluidos `show_iva`, jerarquía de secciones y fecha de emisión.
- Heurística con `pdfplumber` / `PyMuPDF` sobre un set de PDFs de terceros de referencia.
- Flujo asistido de confirmación de campos en la UI.

---

## 11. Anexo — estado de la BD de desarrollo

- **1 de diciembre de 2026:** `docpro.db` (raíz del repo) tenía `alembic_version = f1a2b3c4d5e6` pero le faltaban la columna `quotes.show_iva` y los triggers `fts_sections_ai`, `fts_sections_au`, `fts_sections_ad`, `fts_quotes_ai` y `fts_quotes_au`.
- **Reparación aplicada:** se agregó `show_iva`, se recrearon los 5 triggers con el SQL de `baa89440b9ab` y se reconstruyó el índice FTS como en `e5f6a7b8c9d0`. Resultado: `integrity_check` ok, FTS `integrity-check` ok, 10 triggers.
- **Respaldo previo:** `docpro-backup-20261201.db` en la raíz del repo (ignorado por git). Para revertir: `cp docpro-backup-20261201.db docpro.db`.
- **Datos relevantes para tests:** 16 documentos, 8 clientes (6 con RUT de DV inválido), 98 versiones, `updated_at` en dos formatos, defaults literales en `clients`, `send_log` y `document_versions`.

---

## 12. IDs nuevos (v1.0.3–v1.0.6)

Funciones de v1.0.3–v1.0.6 posteriores a la versión 1.0 de este plan. Las familias son por función (no por capa) para no chocar con la numeración anterior. Los archivos son relativos a `tests/`. Copia de `tests/IDS_NUEVOS.md` al 2 de diciembre de 2026.

### 12.1 PF — Perfiles (v1.0.6)

| ID | Componente | Caso | Tipo | Prioridad | Archivo |
|---|---|---|---|---|---|
| PF-01 | `ProfileRegistry.slugify` | Quita tildes, ñ → n, minúsculas, guiones; vacío → `perfil` | unit | P1 | `backend/profiles/test_profile_registry_context.py` |
| PF-02 | `ProfileRegistry.create_profile` | Slugs únicos (`-2`, `-3`); el primero queda activo; `set_active`; nombre en blanco → `Perfil`; crea la carpeta | integ | P0 | ídem |
| PF-03 | `ProfileRegistry.rename_profile` | Cambia solo el nombre (no el slug); vacío o inexistente → error | integ | P1 | ídem |
| PF-04 | `ProfileRegistry.delete_profile` | No borra el activo ni el último; mueve a `profiles/_trash` o borra con `trash=False` | integ | P1 | ídem |
| PF-05 | `ProfileRegistry` | Activar inexistente → error; `profiles.json` corrupto → `ProfileRegistryError`; guardado atómico | integ | P1 | ídem |
| PF-06 | `ProfileContext` | Sin inicializar → `RuntimeError`; rutas del perfil; `set_active`/`rename` avisan a los listeners; un listener roto no corta a los demás | integ | P0 | ídem |
| PF-07 | `default_root_dir` | `DOCPRO_DATA_DIR` manda y se crea | unit | P1 | ídem |
| PF-08 | `bootstrap_profiles` | Instalación previa → perfil con el nombre de la empresa; mueve BD, secretos y firma; `firma.imagen` → nombre de archivo; sin instalación → "Principal"; idempotente; slug activo inválido → primer perfil | integ | P0 | `frontend/services/test_profiles_services.py` |
| PF-09 | `profile_bootstrap` | No pisa un destino existente; BD legada ilegible → "Principal" | integ | P1 | ídem |
| PF-10 | `profile_service.create_and_activate` / `switch_to` | Crea, activa y migra la BD nueva; datos aislados entre perfiles; volver conserva los datos | integ | P0 | ídem |
| PF-11 | `profile_service` | Nombre vacío → error; cambiar al activo no migra; slug inexistente → error; renombrar | integ | P1 | ídem |
| PF-12 | `ProfileChip` | Etiqueta del activo; menú con activo marcado y en negrita; señales; el menú se reconstruye sin acumular | UI | P1 | `frontend/ui/test_profiles_ui.py` |
| PF-13 | `prompt_new_profile` / `prompt_rename_profile` | Nombre recortado; vacío, cancelar o mismo nombre → `None` | UI | P1 | ídem |
| PF-14 | `build_window` (perfiles) | Cambiar perfil actualiza título y chip, recarga Ajustes y vuelve al dashboard; crear y renombrar desde el menú; error → aviso y sin cambio | UI | P0 | ídem |

### 12.2 TA — Tema de documento y assets (v1.0.3–v1.0.6)

| ID | Componente | Caso | Tipo | Prioridad | Archivo |
|---|---|---|---|---|---|
| TA-01 | `theme_service.get_theme` / `resolve_font_stack` | Valores por defecto con settings ausentes o vacíos; guardados; pila de fuentes | integ | P1 | `backend/services/test_theme_assets.py` |
| TA-02 | `build_font_face_css` | Solo en Windows; una regla por archivo existente; Helvetica → archivos de Arial; familia desconocida → vacío | unit | P2 | ídem |
| TA-03 | `get_header_imagen` | Sin setting o archivo → `None`; relativo en `assets/`; absoluto legado; `.jpg` → `image/jpeg`; sin perfil activo → `None` | integ | P1 | ídem |
| TA-04 | `asset_service` | `store` copia y devuelve el nombre; `resolve`; `remove` idempotente; assets aislados por perfil | integ | P1 | ídem |
| TA-05 | PDF de cotización e informe | Usan colores, fuente e imagen de encabezado del perfil | integ | P0 | ídem |
| TA-06 | `ThemeForm` | Valores por defecto e ida y vuelta; fuente desconocida → Arial; elegir color; subir y quitar encabezado (`assets/header.png`); archivo faltante → "Sin imagen"; contraste del texto | UI | P1 | `frontend/ui/test_theme_form_ui.py` |
| TA-07 | Ajustes → Plantilla | Guardado diferido con detección de cambios; la vista previa renderiza con debounce y el tema actual | UI | P1 | ídem |

### 12.3 OB — Observaciones anidadas de la cotización (v1.0.5)

| ID | Componente | Caso | Tipo | Prioridad | Archivo |
|---|---|---|---|---|---|
| OB-01 | `ObsSubsectionCard` | Numeración 1.1 / 1.1.1; tope de 3 niveles; `get_data` recortado; borrar renumera descendientes | UI | P0 | `frontend/ui/test_obs_templates_ui.py` |
| OB-02 | `ObsSubsectionCard` | `data_changed` sube desde cualquier nivel (editar, agregar, borrar) | UI | P1 | ídem |
| OB-03 | `ObsSubsectionCard.set_readonly` | Recursivo; oculta "Añadir sub-ítem" | UI | P1 | ídem |
| OB-04 | `QuoteForm` (observaciones) | Ida y vuelta del árbol; descarta raíces vacías; conserva raíces con hijos con texto; renumera; texto antiguo → una tarjeta; sin contenido → `None` | UI | P0 | ídem |
| OB-05 | `create_quote` / `update_quote` / `quote.html.j2` | El JSON vuelve idéntico (ñ sin escapar); `update` reemplaza; `[]` → NULL; el PDF numera con sangría, una viñeta por línea y omite vacías sin consumir número | integ | P0 | `backend/services/test_quote_observations.py` |
| OB-06 | Editor de cotización | Editar una sub-subsección dispara el autosave y guarda el árbol completo | UI | P0 | `frontend/ui/test_obs_templates_ui.py` |

La pérdida del texto de observaciones en la búsqueda FTS (bug #34) la cubre `test_fs06_edited_observations_stay_searchable` en `frontend/services/test_quote_autosave.py`; corregida el 3 dic 2026.

La numeración del PDF con subsecciones vacías (bug #33: una subsección vacía se omitía pero consumía su número, `1.2.` sin `1.1.`) la cubre `test_ob05_pdf_numbering_skips_empty` en `backend/services/test_quote_observations.py`; corregida el 3 dic 2026.

### 12.4 PL — Plantillas de sección

| ID | Componente | Caso | Tipo | Prioridad | Archivo |
|---|---|---|---|---|---|
| PL-01 | `TemplatesForm` / `TemplateRow` | Una fila por plantilla con su uso; reemplaza la lista; reenvía editar y borrar con el id. Código sin uso hoy: se prueba aislado | UI | P2 | `frontend/ui/test_obs_templates_ui.py` |
