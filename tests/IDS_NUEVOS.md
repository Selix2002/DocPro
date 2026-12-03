# IDs de test nuevos (fuera de `docpro-plan-de-testing.md`)

Funciones de v1.0.3–v1.0.6 que el plan no cubre. Las familias son por función (no por capa) para no chocar con la numeración del plan. Mismo formato de tabla que el plan.

## PF — Perfiles (v1.0.6)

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

## TA — Tema de documento y assets (v1.0.3–v1.0.6)

| ID | Componente | Caso | Tipo | Prioridad | Archivo |
|---|---|---|---|---|---|
| TA-01 | `theme_service.get_theme` / `resolve_font_stack` | Valores por defecto con settings ausentes o vacíos; guardados; pila de fuentes | integ | P1 | `backend/services/test_theme_assets.py` |
| TA-02 | `build_font_face_css` | Solo en Windows; una regla por archivo existente; Helvetica → archivos de Arial; familia desconocida → vacío | unit | P2 | ídem |
| TA-03 | `get_header_imagen` | Sin setting o archivo → `None`; relativo en `assets/`; absoluto legado; `.jpg` → `image/jpeg`; sin perfil activo → `None` | integ | P1 | ídem |
| TA-04 | `asset_service` | `store` copia y devuelve el nombre; `resolve`; `remove` idempotente; assets aislados por perfil | integ | P1 | ídem |
| TA-05 | PDF de cotización e informe | Usan colores, fuente e imagen de encabezado del perfil | integ | P0 | ídem |
| TA-06 | `ThemeForm` | Valores por defecto e ida y vuelta; fuente desconocida → Arial; elegir color; subir y quitar encabezado (`assets/header.png`); archivo faltante → "Sin imagen"; contraste del texto | UI | P1 | `frontend/ui/test_theme_form_ui.py` |
| TA-07 | Ajustes → Plantilla | Guardado diferido con detección de cambios; la vista previa renderiza con debounce y el tema actual | UI | P1 | ídem |

## OB — Observaciones anidadas de la cotización (v1.0.5)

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

## PL — Plantillas de sección

| ID | Componente | Caso | Tipo | Prioridad | Archivo |
|---|---|---|---|---|---|
| PL-01 | `TemplatesForm` / `TemplateRow` | Una fila por plantilla con su uso; reemplaza la lista; reenvía editar y borrar con el id. Código sin uso hoy: se prueba aislado | UI | P2 | `frontend/ui/test_obs_templates_ui.py` |

## MO — Modo oscuro y diálogos (3 dic 2026)

| ID | Componente | Caso | Tipo | Prioridad | Archivo |
|---|---|---|---|---|---|
| MO-01 | `theme.normalize_stylesheet` | El color se traduce según su rol (fondo, texto, borde); idempotente en ambos sentidos; fondos claros sin entrada en el mapa se oscurecen | unit | P0 | `frontend/ui/test_dark_mode_ui.py` |
| MO-02 | `theme` (filtro + paleta) | En oscuro, una hoja con colores claros fijos asignada después se oscurece al vuelo; `themeFixed` se respeta; la paleta de Qt sigue al tema | UI | P0 | ídem |
| MO-03 | `theme.activate` | Claro → oscuro → claro restaura la hoja original exacta | UI | P1 | ídem |
| MO-04 | `zoom_view.install_dialog_hoist` | Un `QMessageBox`/`QDialog` con padre dentro del editor con zoom es ventana propia de la principal (no embebido en la escena: rectángulo negro) | UI | P0 | ídem |

Bug #38 (modo oscuro a medias: ~600 colores claros fijos en 58 archivos; tarjetas blancas con texto invisible) y bug #39 (diálogos negros al duplicar / guardar cambios: Qt los embebía en la escena del `ZoomableView`), corregidos el 3 dic 2026. Que el XMP se omita con datos de ejemplo lo cubre `test_bp10_xmp_skips_non_document_models`.

## IM — Importar informe desde texto libre (dic 2026)

Diseño en `docpro-diseno-importar-informe.md`. Fixture: `tests/data/report_import/ejemplo.md` + `ejemplo_esperado.json` (respuesta ideal de la IA).

| ID | Componente | Caso | Tipo | Prioridad | Archivo |
|---|---|---|---|---|---|
| IM-01 | `report_import.process_response` / `to_form_payload` | El fixture pasa sin advertencias; nota de cierre última; subsecciones por equipo; ítems unidos por línea; Trabajo y cliente mapeados. El ejemplo del prompt cumple sus propias reglas | unit | P0 | `backend/services/test_report_import.py` |
| IM-02 | `report_import.strip_marker` | Quita numeración (`1.`, `1\.`, `2)`, `1.2.`, `a)`), viñetas, `#` y negritas; no toca datos (`24 horas`, `18.000 BTU/h`, `2.5 HP`, `-20 °C`) | unit | P0 | ídem |
| IM-03 | `report_import.normalize` | Títulos sin número ni `:`; vacíos descartados; ítem suelto; números a texto; observaciones en lista o texto; claves ausentes = null | unit | P1 | ídem |
| IM-04 | `report_import.parse_date` | ISO, `dd/mm/aaaa`, `dd-mm-aaaa`, «20 de octubre de 2026» → ISO; inválidas → null con aviso | unit | P1 | ídem |
| IM-05 | `report_import.normalize` (RUT) | RUT canónico; DV inválido → aviso; `rut_valid` | unit | P0 | ídem |
| IM-06 | `report_import.parse_json` / `normalize` | JSON inválido o fuera del esquema → `ReportImportError` con mensaje para el reintento; bloque ```json aceptado | unit | P0 | ídem |
| IM-07 | `report_import.check_fidelity` | Números omitidos listados; cobertura bajo el umbral avisa; cambios de formato (fecha, RUT), anexo, numeración y conectores no cuentan | unit | P0 | ídem |
| IM-08 | `report_import.merge_client` / `merge_trabajo` | Lo propuesto reemplaza; `None` no borra; descripción al campo extra «Servicio» (reutilizado o agregado); no muta el original | unit | P0 | ídem |
| IM-09 | `report_import.review_warnings` | Sin RUT propuesto ni actual → «Sin RUT el informe no se guardará» primero | unit | P1 | ídem |
| IM-10 | `report_import.validate_input` / `build_retry_messages` | Vacío o sobre 30.000 caracteres → error; mensajes del reintento | unit | P1 | ídem |
| IM-11 | `groq_service.structure_report` | Una llamada en modo `json_object` (temp. 0,1, 8192 tokens, `max_retries=0`) con el prompt del importador; devuelve informe, modelo, tokens y cabeceras `x-ratelimit-*` | integ | P0 | `frontend/services/test_report_import_groq.py` |
| IM-12 | `structure_report` | Texto vacío o largo, sin key o sin conexión → error específico sin llamar a la API | integ | P0 | ídem |
| IM-13 | `structure_report` | JSON inválido o fuera del esquema → un reintento con la respuesta y el error; dos fallos → siguiente modelo; todos → `invalid`; el 400 `json_validate_failed` cuenta como respuesta inválida | integ | P0 | ídem |
| IM-14 | `structure_report` | `finish_reason == "length"` nunca se aplica: siguiente modelo; todos cortados → `too_long` | integ | P0 | ídem |
| IM-15 | `structure_report` | 429 → siguiente modelo sin esperar; todos limitados → mensaje con la espera más corta (`retry-after` en s o min) | integ | P1 | ídem |
| IM-16 | `structure_report` | Key inválida o sin conexión → error sin probar otro modelo; 404/5xx/timeout → siguiente modelo (detalle en el log); todos → `unavailable` «Ningún modelo…»; la cadena parte del elegido (uno antiguo → el por defecto); gpt-oss con `reasoning_effort="low"`; respuesta vacía → `invalid` | integ | P1 | ídem |
| IM-17 | `report_import.flatten_payload` / `current_fields` / `with_fields` / `use_existing_client` | Los 10 campos de la revisión ida y vuelta (vacío → None, RUT canónico, sin mutar); valores actuales desde el formulario («Servicio» del campo extra); con cliente guardado mandan sus datos y la nota avisa otro nombre | unit | P0 | `backend/services/test_report_import.py` |
| IM-18 | `ImportReportDialog` (paso 1) | «Interpretar» activo con texto y bajo el límite; contador de caracteres | UI | P1 | `frontend/ui/test_import_dialog_ui.py` |
| IM-19 | `ImportReportDialog` (paso 2) | Tabla Actual/Propuesto (fechas dd/mm/aaaa, cambios en negrita, vacío = se mantiene); árbol numerado como el PDF (subsecciones plegadas); advertencias; aviso de reemplazo | UI | P0 | ídem |
| IM-20 | `ImportReportDialog` | Sin key, 429 o JSON inválido → mensaje en el paso 1, texto conservado, se puede reintentar | UI | P0 | ídem |
| IM-21 | `ImportReportDialog.payload` | «Aplicar» entrega lo editado (fecha → ISO, vacío → None, RUT canónico); fecha inválida bloquea | UI | P0 | ídem |
| IM-22 | `ImportReportDialog` | RUT de un cliente guardado → se proponen sus datos; nota si la IA leyó otro nombre | UI | P0 | ídem |
| IM-23 | `ImportReportDialog` | Sin secciones → `sections` None y se mantienen; «← Editar texto» conserva el texto; diálogo cerrado no se interpreta | UI | P1 | ídem |
| IM-24 | `ReportHeader` («✦ Importar») | Solo en Borrador; desactivado sin API key (se revisa al abrir) o sin conexión, con tooltip | UI | P1 | `frontend/services/test_report_import_apply.py` |
| IM-25 | `ReportService.apply_import` (informe nuevo) | RUT nuevo válido → crea cliente e informe con las secciones importadas, Trabajo con «Servicio», observaciones y fecha; solo la v1 | integ | P0 | ídem |
| IM-26 | `ReportService.apply_import` (informe existente) | Versión con el contenido anterior antes de reemplazar; mismo cliente sin búsqueda; al salir se versiona lo importado | integ | P0 | ídem |
| IM-27 | `ReportService.apply_import` | RUT de otro cliente guardado → la búsqueda termina antes del autosave: se reasigna sin crear cliente ni pisar el original | integ | P0 | ídem |
| IM-28 | `ReportService.apply_import` | Informe nuevo sin RUT → formulario lleno, nada guardado; al completar RUT y nombre el autosave normal lo crea | integ | P0 | ídem |
| IM-29 | `ReportForm.apply_import` / `import_current` | `None` no borra (cliente, Trabajo, fecha); campos extra sin duplicar al importar dos veces; `sections` None mantiene las actuales; valores actuales y secciones con contenido | UI | P0 | ídem |
| IM-30 | Flujo completo | Botón → diálogo (Groq simulado) → «Aplicar» → informe guardado; cancelar no cambia nada | e2e | P0 | ídem |

## VP — Vista previa del informe sin guardar (dic 2026)

Sin RUT o nombre el informe no se guarda (necesita un cliente en la BD), pero la vista previa se genera igual desde el formulario.

| ID | Componente | Caso | Tipo | Prioridad | Archivo |
|---|---|---|---|---|---|
| VP-01 | `report_service._form_preview_model` | Mismas reglas que el guardado: Trabajo de contexto, subsecciones con su padre, observaciones aparte, «Sin título»; numeración 1 / 1.1 / 2 | unit | P1 | `frontend/services/test_report_form_preview.py` |
| VP-02 | `ReportService._on_ctrl_s` | Informe nuevo sin RUT ni nombre → Ctrl+S genera la vista previa con lo escrito; no guarda | integ | P0 | ídem |
| VP-03 | `ReportService._on_field_changed` | Sin RUT, editar programa la vista previa desde el formulario (800 ms); el autosave no corre | integ | P0 | ídem |
| VP-04 | `ReportService.apply_import` | Importar sin RUT en un informe nuevo muestra la vista previa con lo importado | integ | P0 | ídem |
| VP-05 | `ReportService._on_ctrl_s` | Guardado y completo → vista previa desde la BD; si ya no se puede guardar → desde el formulario | integ | P1 | ídem |

## GM — Modelos de Groq y respaldo silencioso (dic 2026)

Modelos: `llama-3.1-8b-instant`, `llama-3.3-70b-versatile` (por defecto), `openai/gpt-oss-120b`. Si el elegido falla, responde otro sin avisar y queda como elegido. Cambia FS-81 (cadena de tres modelos, 404 y timeout pasan al siguiente) y UI-83 (sin toast de respaldo: el modelo que respondió queda guardado).

| ID | Componente | Caso | Tipo | Prioridad | Archivo |
|---|---|---|---|---|---|
| GM-01 | `groq_settings.load_model` / `remember_model` | Sin setting o antiguo → por defecto; guarda solo modelos de la lista y solo si cambia | integ | P0 | `frontend/services/test_groq_models.py` |
| GM-02 | Ajustes · Groq | Exactamente los tres modelos en orden; muestra el guardado (también tras un respaldo); uno antiguo se ve como el por defecto, sin cambios sin guardar | UI | P0 | ídem |
| GM-03 | `ImportReportDialog` | Modelo elegido con 404 → responde otro sin nota de respaldo y queda guardado | UI | P0 | ídem |
| GM-04 | `ImportReportDialog` | Ningún modelo responde → «Ningún modelo de Groq respondió»; el guardado no cambia | UI | P1 | ídem |
| IM-31 | `ImportReportDialog` («↻ Reintentar») | En la revisión, vuelve a interpretar el mismo texto con temperatura 0,5 y reemplaza la revisión (descarta lo editado); si falla, error en la revisión y se conserva la anterior, aplicable | UI | P1 | `frontend/ui/test_import_dialog_ui.py` |

## CG — Pantalla de carga (dic 2026)

Indicador de carga reutilizable y tareas lentas fuera del hilo de la interfaz: splash al iniciar, overlay sobre la ventana o un editor mientras corre una tarea, y `busy.wait` para el código que debe seguir siendo secuencial (cambiar de perfil, restaurar un backup, validar Groq).

| ID | Componente | Caso | Tipo | Prioridad | Archivo |
|---|---|---|---|---|---|
| CG-01 | `Spinner` | Anima solo visible; el ángulo da la vuelta; pinta con el color del tema (claro/oscuro); `set_color_key` | UI | P1 | `frontend/ui/test_loading_ui.py` |
| CG-02 | `LoadingOverlay` | Uno por widget (`for_widget`); no aparece antes del retardo; contador anidado; `stop` de más no hace nada; mensaje por defecto | UI | P0 | ídem |
| CG-03 | `LoadingOverlay` | Cubre el widget y queda encima; sigue el tamaño; tarjeta centrada; velo semitransparente con el fondo del tema | UI | P1 | ídem |
| CG-04 | `LoadingOverlay` | Bloquea teclado, clics y atajos del widget cubierto desde `start` (aunque el velo no se vea); otras ventanas y diálogos siguen funcionando; filtro global solo con tareas | UI | P0 | ídem |
| CG-05 | `StartupSplash` | Sin bordes, centrado, spinner animado; `set_message`; `finish` lo cierra | UI | P1 | ídem |
| CG-06 | `PreviewPanel` (cotización e informe) | "Generando vista previa…" con spinner del color del editor, que se detiene al terminar | UI | P2 | ídem |
| CG-07 | `busy.wait` | Corre en otro hilo y devuelve; relanza la misma excepción; la UI procesa eventos mientras espera; sin app o desde otro hilo corre directo | unit | P0 | `frontend/services/test_busy.py` |
| CG-08 | `busy.run_busy` | Overlay activo con mensaje durante la tarea y cerrado antes de `on_result`/`on_error`; sin `on_error` registra; sin widget; pool real; widget destruido antes de terminar | integ | P0 | ídem |
| CG-09 | `busy.busy_overlay` | Activo durante el bloque, cerrado al salir y ante excepciones; `None` → sin overlay | unit | P1 | ídem |
| CG-10 | `warmup.warm_up_pdf_engine` | Importa `pdf_service` en un `Worker`; si falla solo registra | unit | P2 | ídem |
| CG-11 | `main.launch` / `main.main` | Pasos en el splash; perfiles y migraciones fuera del hilo de UI, ventana en él; error → aviso, sin ventana; código de salida | integ | P0 | ídem |
| CG-12 | `profile_service.switch_to` / `build_window` | Migraciones del perfil en otro hilo y listeners en el de UI; cambiar y crear perfil con overlay sobre la ventana; si falla, overlay cerrado antes del aviso | integ | P0 | `frontend/services/test_loading_integration.py` |
| CG-13 | `SettingsService` / `BackupService` | Validar Groq, exportar y restaurar (copia y migración) fuera del hilo de UI, con overlay y mensaje; overlay cerrado al terminar | integ | P0 | ídem |
| CG-14 | `QuoteService` / `ReportService` | Abrir, duplicar, restaurar versión, exportar PDF, preparar y enviar correo con overlay y mensaje; cerrado también si falla; color por editor | integ | P0 | ídem |
| CG-15 | `LoadingOverlay.start(immediate=True)` / `theme.set_restyle_wrapper` / `build_window` | Overlay inmediato (sin retardo) para trabajo en el hilo de la UI; mensaje anidado vuelve al exterior; el cambio de tema muestra "Aplicando el tema…" sobre la ventana solo si el tema cambia; si el envoltorio falla el tema cambia igual; cambiar de perfil muestra el overlay al instante y anida el del tema | integ | P0 | `frontend/ui/test_loading_ui.py`, `frontend/services/test_busy.py`, `frontend/services/test_loading_integration.py` |
