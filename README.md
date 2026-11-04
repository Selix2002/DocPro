# DocPro 📄

Aplicación de escritorio para Windows que genera **cotizaciones e informes técnicos en PDF**, gestiona clientes y los envía por correo desde la misma app.

Pensada para pequeñas empresas y técnicos independientes que hoy hacen sus cotizaciones a mano en Word o Excel.

📦 **Descarga:** instalador `.exe` en [Releases](https://github.com/Selix2002/DocPro/releases)

---

## Funcionalidades

- **Cotizaciones**: editor con ítems, cálculo de neto, IVA (19 %, opcional) y total, con vista previa del PDF en tiempo real y autoguardado.
- **Informes técnicos**: secciones dinámicas y plantillas reutilizables.
- **Clientes**: ficha, búsqueda, filtros y vista en grilla o tabla.
- **Historial y estados**: borrador, finalizado, enviado, aprobado o rechazado, con numeración automática de documentos.
- **Envío por Gmail** (OAuth 2.0) directamente desde la app.
- **Mejora de redacción con IA** (Groq): reescribe textos del informe con un clic.
- **Temas visuales** para los PDF, con vista previa en vivo y logo de la empresa.
- **Perfiles**: varias empresas emisoras en la misma instalación.

## Seguridad

- Las credenciales (token de Gmail y API key de Groq) se guardan **cifradas en disco** con Fernet (`cryptography`), nunca en texto plano.
- La autorización de Gmail usa **OAuth 2.0**: la app nunca ve la contraseña del usuario.
- Se hizo una [auditoría estática del código](plan.md) con hallazgos priorizados por severidad, entre ellos los riesgos de *supply chain* del pipeline de build.

## Arquitectura

Monorepo con *workspace* de `uv`:

```
DocPro/
├── frontend/   # Interfaz PySide6 (Qt): vistas, widgets, servicios de UI
├── backend/    # Lógica de negocio: SQLAlchemy + Alembic (SQLite), servicios, PDF
│   └── templates/   # Plantillas Jinja2 → HTML → PDF (WeasyPrint)
├── docpro.spec # Empaquetado con PyInstaller
└── docpro.iss  # Instalador con Inno Setup
```

**Flujo del PDF:** datos (SQLite) → plantilla Jinja2 → HTML → WeasyPrint → PDF, mostrado con `QPdfView`.

## Stack

| Área | Tecnología |
|------|-----------|
| Interfaz | Python 3.13, PySide6 (Qt 6) |
| Datos | SQLAlchemy 2, Alembic, SQLite |
| PDF | Jinja2, WeasyPrint, PyMuPDF |
| Integraciones | Gmail API (OAuth 2.0), Groq |
| Seguridad | cryptography (Fernet) |
| Build y CI/CD | uv, PyInstaller, Inno Setup, GitHub Actions |
| Tests | pytest (unitarios + integración con migraciones) |

## CI/CD

Al subir un tag `v*`, **GitHub Actions** compila la app en un *runner* Windows con PyInstaller, genera el instalador con Inno Setup y lo publica como *release* de forma automática.

```bash
git tag v1.0.6 && git push origin v1.0.6
```

## Desarrollo local

Requiere Python 3.13 y [uv](https://github.com/astral-sh/uv). En Windows, WeasyPrint necesita el runtime de GTK3.

```bash
git clone https://github.com/Selix2002/DocPro.git
cd DocPro
uv sync --all-packages
uv run docpro-frontend
```

Tests:

```bash
cd backend
uv run pytest
```

## Autor

**Sebastián Muñoz** · [GitHub](https://github.com/Selix2002) · sebamunoz2021@gmail.com
