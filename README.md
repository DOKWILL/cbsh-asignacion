# Sistema de Asignación Académica — CBSH

**Universidad Simón Bolívar**

Sistema web desarrollado en Django para la gestión de asignación académica, horarios docentes y control de espacios físicos (aulas y laboratorios), evitando cruces de profesores y espacios físicos entre las distintas coordinaciones.

## Características Principales

- **4 Roles con Control de Acceso**:
  - **Administrador**: Control total (gestión de usuarios y roles, profesores, cursos con código, sedes, aulas/laboratorios, asignaciones, horarios, reportes y configuración).
  - **Ciencias Exactas**, **Ciencias Naturales** y **Laboratorios**: Crean, editan y eliminan asignaciones académicas, consultan catálogos y horarios, y descargan reportes en Excel y PDF.
- **Detección Global de Cruces entre Coordinaciones**:
  - Sin importar qué coordinador esté registrando una asignación, el sistema valida contra **todas** las asignaciones activas del periodo (de todas las áreas) tanto por **profesor** como por **espacio físico (aula o laboratorio)**.
  - Incluye verificación **en tiempo real (AJAX)** antes de enviar el formulario y validación estricta en servidor, indicando exactamente qué coordinación y usuario ya tiene asignado al docente o espacio.
- **Horarios Consolidados**:
  - Horario semanal por profesor (mostrando todos los cursos/laboratorios asignados por cualquier coordinación, con cálculo de carga horaria semanal).
  - Ocupación semanal por Aula y Laboratorio.
- **Reportes Institucionales (Excel y PDF)**:
  - Reporte general de todas las asignaciones (con filtros por periodo, coordinación, profesor, sede, tipo de espacio y día) descargable en **Excel (.xlsx)** y **PDF (.pdf)**.
  - Horario individual por profesor descargable en **Excel (.xlsx)** y **PDF (.pdf)**.
- **Dashboard Interactivo** con KPIs y gráficos Chart.js, además de **Modo Oscuro**.

## Instalación Rápida

```bash
# 1. Entrar a la carpeta del proyecto
cd Asignacion_Ciencias_Labs

# 2. Crear y activar entorno virtual
python -m venv venv
venv\Scripts\activate       # Windows

# 3. Instalar dependencias
pip install -r requirements.txt

# 4. Ejecutar migraciones
python manage.py makemigrations
python manage.py migrate

# 5. Cargar datos iniciales (4 roles, usuarios, sedes, aulas, labs, materias y asignaciones)
python seed/seed_data.py

# 6. Iniciar servidor
python manage.py runserver
```

## Credenciales de Prueba

| Usuario | Contraseña | Rol |
|---------|-----------|-----|
| `admin` | `admin123` | Administrador |
| `coord_exactas` | `coord123` | Ciencias Exactas |
| `coord_naturales` | `coord123` | Ciencias Naturales |
| `coord_labs` | `coord123` | Laboratorios |

## Despliegue en GitHub y Railway.com

1. Sube la carpeta `Asignacion_Ciencias_Labs` a un repositorio en **GitHub** (el `.gitignore` ya excluye `venv/`, `db.sqlite3`, `.env` y `staticfiles/`).
2. En **Railway.com** → **New Project** → **Deploy from GitHub repo** y selecciona tu repositorio.
3. Agrega una base de datos **PostgreSQL** en el mismo proyecto (**+ New → Database → Add PostgreSQL**).
4. En el servicio web de Django → pestaña **Variables**, configura:
   - `SECRET_KEY` = (una clave larga aleatoria)
   - `DEBUG` = `False`
   - `DATABASE_URL` = `${{Postgres.DATABASE_URL}}` (referencia directa al servicio Postgres)
   - `ADMIN_USERNAME` = `admin`
   - `ADMIN_PASSWORD` = (tu contraseña segura de administrador)
5. En **Settings → Networking → Generate Domain** genera el dominio público `*.up.railway.app`.
6. `railway.json` ejecuta automáticamente `collectstatic`, `migrate`, `init_produccion` (crea los 4 roles y el administrador inicial) e inicia Gunicorn.

