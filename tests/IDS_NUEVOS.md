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
