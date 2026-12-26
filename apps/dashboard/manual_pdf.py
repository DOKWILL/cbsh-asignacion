"""
Generador de Manual de Usuario detallado por Rol en formato PDF.

Utiliza la misma plantilla editorial institucional de Universidad Simón Bolívar
(Departamento de Ciencias Básicas, Sociales y Humanas) definida en informe_pdf.py:
- Encabezado en todas las páginas con escudo, dependencia, rol en verde petróleo y línea verde.
- Pie de página con numeración automática 'Página X de Y'.
- Portadilla tipográfica, barra visual de cobertura de permisos, secciones numeradas en
  verde institucional (#09843B), tablas minimalistas (#E6F4EA), guías paso a paso por módulo,
  reglas institucionales, guía de JARVIS CBSH, preguntas frecuentes y bloque de firma.
"""
import io
import os
from datetime import date

from django.conf import settings
from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    HRFlowable,
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.graphics.shapes import Drawing, Rect, String

from apps.auth_app.models import ConfiguracionSistema, Rol
from .informe_pdf import (
    GRIS_ALT,
    GRIS_BORDE,
    GRIS_MUTED,
    GRIS_SUB,
    GRIS_TEXTO,
    MESES_ABR,
    ROJO_ALERTA,
    TEAL_PERIODO,
    VERDE_BG_TH,
    VERDE_MEDIO,
    VERDE_OK,
    VERDE_SUAVE,
    VERDE_USB,
    _InformeNumberedCanvas,
)


ROLES_MANUAL_ORDEN = [
    (Rol.ADMIN, 'Administrador'),
    (Rol.CIENCIAS_EXACTAS, 'Ciencias Exactas'),
    (Rol.CIENCIAS_NATURALES, 'Ciencias Naturales'),
    (Rol.LABORATORIOS, 'Laboratorios'),
    (Rol.ASISTENTE, 'Asistente'),
    (Rol.FUNCIONES_ADICIONALES, 'Funciones Adicionales'),
]

ROLES_VALIDOS = {cod for cod, _ in ROLES_MANUAL_ORDEN}

# Catálogo de capturas reales anotadas del sistema (ubicadas en static/img/manual/)
CATALOGO_ILUSTRACIONES = {
    'login': {
        'archivo': '01_login.jpg',
        'titulo': 'Pantalla de inicio de sesión institucional de la plataforma CBSH.',
        'leyenda': [
            ('1', 'Campos de usuario y contraseña institucionales.'),
            ('2', 'Botón Iniciar Sesión para ingresar según el rol asignado.'),
        ],
    },
    'dashboard': {
        'archivo': '02_dashboard.jpg',
        'titulo': 'Dashboard Analítico interactivo con filtros combinables, KPIs y gráficas en tiempo real.',
        'leyenda': [
            ('1', 'Botón visible Manual de Usuario en la barra superior (descarga por rol).'),
            ('2', 'Barra de 8 filtros interactivos en vivo (Periodo, Coordinación, Programa, Semestre, Jornada, Sede, Espacio y Día).'),
            ('3', 'Tarjetas KPI en tiempo real (asignaciones, profesores, horas aula, otras actividades y cruces).'),
            ('4', 'Gráficas interactivas con clic directo para filtrar y cambio de métrica (Bloques / Horas).'),
            ('5', 'Botón flotante JARVIS CBSH disponible en todas las vistas y roles.'),
        ],
    },
    'asignaciones_nueva': {
        'archivo': '03_asignaciones_nueva.jpg',
        'titulo': 'Formulario de Nueva Asignación Académica con grupo T01, fusión de cursos y multi-bloque.',
        'leyenda': [
            ('1', 'Buscador rápido de curso (por nombre/código/malla), grupo T01 por defecto y filtro de profesor.'),
            ('2', 'Opción de fusión con curso de otro programa (precarga automática de horario, salón y profesor sin cruces).'),
            ('3', 'Botón "+ Agregar otro bloque / salón" para dividir un curso en distintos días o salones.'),
            ('4', 'Selección de día, franja horaria y aula/laboratorio con validación global de cruces y disponibilidad en vivo.'),
        ],
    },
    'horario_profesor': {
        'archivo': '04_horario_profesor.jpg',
        'titulo': 'Vista semanal horizontal (Días × Horas) del horario de un profesor.',
        'leyenda': [
            ('1', 'Descarga individual del horario en Excel, PDF o impresión directa.'),
            ('2', 'Resumen de bloques asignados, horas clase, días y control de cruces.'),
            ('3', 'Matriz semanal horizontal con cursos, códigos, grupos, programas y estado de salón.'),
        ],
    },
    'disponibilidad_espacios': {
        'archivo': '05_disponibilidad_espacios.jpg',
        'titulo': 'Consulta en tiempo real de disponibilidad y ocupación de aulas y laboratorios.',
        'leyenda': [
            ('1', 'Filtros por periodo, sede, tipo (Aula/Lab), capacidad mínima/máxima, día y franja horaria.'),
            ('2', 'Botón Consultar Disponibilidad para verificar al instante qué espacios están libres u ocupados.'),
            ('3', 'Indicador de configuración de disponibilidad y porcentaje semanal de ocupación en tiempo real.'),
        ],
    },
    'matriz_disponibilidad': {
        'archivo': '06_matriz_disponibilidad_espacio.jpg',
        'titulo': 'Panel de configuración de disponibilidad de un aula o laboratorio (Admin y Laboratorios).',
        'leyenda': [
            ('1', 'Modo Disponible total: habilita el espacio en todas las franjas libres.'),
            ('2', 'Modo Disponible por franjas: despliega la matriz Días × Horas para habilitar o bloquear horas puntuales (y modo No disponible para cierre temporal).'),
            ('3', 'Nota operativa visible en tiempo real para todos los roles del sistema.'),
            ('4', 'Botón Guardar Disponibilidad con efecto inmediato en asignaciones y reportes.'),
        ],
    },
    'funciones_adicionales': {
        'archivo': '07_funciones_adicionales.jpg',
        'titulo': 'Módulo Funciones Adicionales con cursos asignados, proyección de estudiantes y tope de 40 h.',
        'leyenda': [
            ('1', 'Selector de periodo y botones de descarga individual (Ver Reporte, Excel y PDF).'),
            ('2', 'Listado automático de cursos que orienta el profesor con malla, franja horaria y horas aula.'),
            ('3', 'Registro de horas y descripción detallada de Otras Actividades.'),
            ('4', 'Validador automático en vivo que garantiza el tope máximo de 40 horas semanales.'),
        ],
    },
    'reportes': {
        'archivo': '08_reportes.jpg',
        'titulo': 'Panel central de Reportes (PDF/Excel), Manual de Usuario e Informe Ejecutivo.',
        'leyenda': [
            ('1', 'Accesos directos a Manual de Usuario PDF (por rol), Informe Ejecutivo PDF y Reporte General.'),
            ('2', 'Consolidado General de Profesores descargable en Excel y PDF (filtrable por área).'),
            ('3', 'Libro Excel multi-hoja con el horario de todos los profesores (1 hoja por profesor + Resumen).'),
            ('4', 'Reporte de Funciones Adicionales en Formato Proyección de Asignación Académica filtrable por coordinación.'),
        ],
    },
    'profesores': {
        'archivo': '09_profesores.jpg',
        'titulo': 'Directorio de Profesores con especialidad, cumpleaños, provisionales y unificación.',
        'leyenda': [
            ('1', 'Consolidado Excel/PDF, botón Unificar Duplicados y creación rápida de "+ Profesor Nuevo_1" (provisional).'),
            ('2', 'Importación masiva desde Excel y registro manual de nuevos profesores.'),
            ('3', 'Visualización directa de documento, área, especialidad, fecha de cumpleaños, vinculación y formación.'),
        ],
    },
    'periodos_migracion': {
        'archivo': '10_periodos_migracion.jpg',
        'titulo': 'Administración de Periodos Académicos y Motor de Migración de Asignaciones.',
        'leyenda': [
            ('1', 'Creación de nuevos periodos académicos con fechas de inicio/fin y activación opcional.'),
            ('2', 'Migración de asignaciones entre periodos conservando fusiones, espacios, proyecciones y funciones adicionales.'),
            ('3', 'Tabla de periodos registrados con conteo de bloques, profesores y botón Activar.'),
        ],
    },
    'jarvis_cbsh': {
        'archivo': '11_jarvis_cbsh.jpg',
        'titulo': 'Asistente inteligente JARVIS CBSH con hilo de 3 consultas, voz y preguntas guía.',
        'leyenda': [
            ('1', 'Indicador de memoria activa del hilo (máximo 3 consultas consecutivas).'),
            ('2', 'Botón Nueva conversación para reiniciar el hilo a 0/3 y comenzar otro tema.'),
            ('3', 'Etiqueta "Continuando hilo" y botones directos de descarga PDF (Informe Ejecutivo o Manual).'),
            ('4', 'Preguntas guía aclaratorias con botones interactivos para afinar y hacer más exacta cada respuesta.'),
            ('5', 'Botón de micrófono para comandos por voz y caja de consulta en lenguaje natural.'),
        ],
    },
}

# Mapa de ilustraciones por subtítulo de módulo en cada rol
ILUSTRACIONES_POR_MODULO = {
    Rol.ADMIN: {
        0: ['dashboard'],
        1: ['profesores'],
        2: ['asignaciones_nueva'],
        3: ['matriz_disponibilidad', 'disponibilidad_espacios'],
        4: ['funciones_adicionales'],
        5: ['reportes', 'periodos_migracion'],
    },
    Rol.CIENCIAS_EXACTAS: {
        0: ['dashboard'],
        1: ['asignaciones_nueva'],
        2: ['horario_profesor'],
        3: ['disponibilidad_espacios'],
        4: ['funciones_adicionales', 'reportes'],
    },
    Rol.CIENCIAS_NATURALES: {
        0: ['dashboard'],
        1: ['asignaciones_nueva'],
        2: ['horario_profesor'],
        3: ['disponibilidad_espacios'],
        4: ['funciones_adicionales', 'reportes'],
    },
    Rol.LABORATORIOS: {
        0: ['matriz_disponibilidad'],
        1: ['disponibilidad_espacios'],
        2: ['asignaciones_nueva'],
        3: ['reportes'],
    },
    Rol.ASISTENTE: {
        0: ['profesores'],
        1: ['reportes'],
        2: ['dashboard', 'horario_profesor'],
    },
    Rol.FUNCIONES_ADICIONALES: {
        0: ['funciones_adicionales'],
        1: ['reportes'],
        2: ['dashboard', 'horario_profesor'],
    },
}


def resolver_rol_usuario(usuario):
    """Retorna el código de rol del usuario autenticado (default administrador si es superusuario)."""
    if usuario is None:
        return Rol.ADMIN
    if getattr(usuario, 'rol', None) and usuario.rol.nombre in ROLES_VALIDOS:
        return usuario.rol.nombre
    if getattr(usuario, 'es_admin', False) or getattr(usuario, 'is_superuser', False):
        return Rol.ADMIN
    return Rol.ASISTENTE


def obtener_definicion_manual_rol(rol_codigo):
    """Retorna toda la especificación detallada (permisos, pasos, reglas y FAQ) para el rol seleccionado."""
    cod = (rol_codigo or '').strip().lower()
    if cod not in ROLES_VALIDOS:
        cod = Rol.ADMIN

    # Permisos base por módulo: (Módulo, Estado, Nivel [full|edit|view|none], Alcance)
    if cod == Rol.ADMIN:
        perfil = {
            'codigo': Rol.ADMIN,
            'nombre': 'Administrador',
            'titulo_rol': 'Administrador del Sistema',
            'subtitulo': 'Guía operativa integral de administración, catálogos, asignación académica, disponibilidad en tiempo real, reportes y migración de periodos.',
            'resumen': (
                'El rol de Administrador posee control integral sobre el Sistema de Asignación Académica del '
                'Departamento de Ciencias Básicas, Sociales y Humanas (CBSH). Está diseñado para la Jefatura '
                'de Departamento y la administración técnica de la plataforma: permite administrar catálogos '
                'maestros, gestionar usuarios y roles, configurar periodos académicos y migrar asignaciones, '
                'supervisar todas las coordinaciones, controlar la disponibilidad de aulas y laboratorios en '
                'tiempo real, editar funciones adicionales y generar la totalidad de reportes ejecutivos.'
            ),
            'permisos': [
                ('Dashboard Analítico', 'Acceso completo', 'full', 'Filtros interactivos globales, KPIs de horas y gráficas en tiempo real.'),
                ('Asignaciones Académicas', 'Acceso completo', 'full', 'Crear, editar, fusionar, importar, eliminar por área y auditar cruces globales.'),
                ('Horario por Profesor y Programa', 'Acceso completo', 'full', 'Consulta visual semanal, cursos fusionados y exportación Excel/PDF.'),
                ('Disponibilidad Aulas y Labs', 'Administrar + Consultar', 'full', 'Configurar franjas habilitadas/bloqueadas y consultar ocupación en vivo.'),
                ('Funciones Adicionales', 'Acceso completo', 'full', 'Registrar estudiantes proyectados, otras actividades (tope 40 h) y reportes.'),
                ('Reportes (PDF / Excel)', 'Acceso completo', 'full', 'Todos los reportes institucionales, Informe Ejecutivo PDF y asignación inline de salón.'),
                ('Catálogo de Profesores', 'Acceso completo', 'full', 'Crear, editar, importar Excel, unificar duplicados y gestionar provisionales.'),
                ('Programas y Cursos (Mallas)', 'Acceso completo', 'full', 'Gestionar programas, mallas curriculares, cursos transversales e importación Excel.'),
                ('Sedes, Aulas y Laboratorios', 'Acceso completo', 'full', 'Crear, editar, importar Excel y definir capacidades y disponibilidad.'),
                ('Usuarios y Roles', 'Acceso completo', 'full', 'Crear cuentas, asignar cualquiera de los 6 roles, bloquear y restablecer contraseñas.'),
                ('Periodos y Migración', 'Acceso completo', 'full', 'Crear periodos académicos, cambiar periodo activo y migrar asignaciones entre periodos.'),
                ('JARVIS CBSH (Texto y Voz)', 'Acceso completo', 'full', 'Consultas en vivo, hilo de 3 consultas, preguntas guía, Informe PDF y Manuales PDF.'),
            ],
            'modulos_guia': [
                (
                    '1. Dashboard Analítico Interactivo',
                    'Al ingresar, el Dashboard presenta los indicadores clave del periodo activo (asignaciones, profesores, cursos, aulas, laboratorios, cruces activos, horas aula, horas de otras actividades y estudiantes proyectados).',
                    [
                        'Utilice la barra de filtros interactivos para segmentar por Periodo, Coordinación, Programa, Semestre, Jornada, Sede, Tipo de Espacio y Día sin recargar la página.',
                        'Haga clic sobre las barras o sectores de las gráficas interactivas para filtrar rápidamente por coordinación, día, jornada o programa.',
                        'Use el botón de descarga rápida o pida a JARVIS un Informe Ejecutivo PDF para llevar los indicadores a documento institucional.',
                    ],
                ),
                (
                    '2. Gestión de Catálogos Maestros e Importación Masiva',
                    'Solo el Administrador puede crear, importar y estructurar los catálogos base del departamento.',
                    [
                        'Profesores: registre o importe masivamente desde Excel. Cree profesores provisionales ("profesor nuevo_1", "profesor nuevo_2") mientras se formaliza contratación, registre fecha de cumpleaños y especialidad, y utilice el botón "Unificar duplicados" para consolidar registros repetidos conservando asignaciones.',
                        'Programas y Cursos: registre cada curso con su Tipo de Malla (ej. Malla 14 — 10 semestres, Malla 22 — 9 semestres). El sistema permite cursos transversales con el mismo código en diferentes programas o mallas.',
                        'Sedes, Aulas y Laboratorios: importe espacios masivamente desde Excel con sede, tipo (Aula/Laboratorio) y capacidad.',
                    ],
                ),
                (
                    '3. Asignación Académica, Multi-bloque y Fusión de Cursos',
                    'Desde el módulo Asignaciones puede administrar los horarios de todas las coordinaciones con validación global de cruces.',
                    [
                        'Nueva Asignación: el grupo se propone automáticamente con nomenclatura T01. Al elegir día y franja horaria, el selector de espacios muestra en tiempo real cuáles aulas/laboratorios están disponibles, ocupados o bloqueados.',
                        'Multi-bloque (varios salones): use "+ Agregar otro bloque horario" para programar un mismo curso con el mismo profesor en distintos días o salones (ej. 2 horas en un aula y 1 hora en laboratorio).',
                        'Fusión de cursos: active la opción de fusión para unir cursos de programas diferentes con igual o similar denominación; al seleccionar un curso ya asignado se precargan día, horario, salón y profesor sin generar falso cruce.',
                        'Importación y limpieza por área: importe horarios en formato PM-DO-CIB-FO14 y utilice "Eliminar por Área" cuando requiera reiniciar únicamente una coordinación y periodo específico.',
                    ],
                ),
                (
                    '4. Disponibilidad de Aulas y Laboratorios en Tiempo Real',
                    'Desde "Disponibilidad Aulas y Labs" o "Aulas y Laboratorios", el Administrador y el Coordinador de Laboratorios controlan qué espacios y franjas están habilitados.',
                    [
                        'Haga clic en "Configurar disponibilidad" sobre cualquier aula o laboratorio para habilitar/inhabilitar el espacio completo o activar el control detallado por franja Días × Horas.',
                        'Marque en la matriz interactiva las franjas habilitadas o bloqueadas (ej. mantenimiento o reserva institucional) y agregue una nota operativa visible para todos los roles.',
                        'En el buscador rápido de disponibilidad en tiempo real, seleccione día, hora inicio, hora fin y capacidad para visualizar los salones libres y asignar en un clic (+ Asignar).',
                    ],
                ),
                (
                    '5. Funciones Adicionales (Tope 40 horas)',
                    'Permite consolidar las horas de clase con las horas de otras actividades y estudiantes proyectados por profesor.',
                    [
                        'Seleccione un profesor para ver sus cursos, códigos, mallas, horarios y total de horas aula.',
                        'Ingrese el número de estudiantes proyectados por curso, las horas para otras actividades y su descripción. El sistema valida automáticamente que Horas Aula + Otras Actividades no supere las 40 horas semanales.',
                        'Descargue el reporte individual o el consolidado general en el "FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA" (Excel o PDF), filtrable por coordinación.',
                    ],
                ),
                (
                    '6. Reportes Institucionales, Usuarios y Migración de Periodos',
                    'Centraliza la reportería oficial y la administración del ciclo de vida de cada semestre.',
                    [
                        'Reportes (PDF/Excel): descargue Informe Ejecutivo PDF, Horarios de todos los profesores (1 hoja por profesor), Horarios por programa (1 hoja por semestre y PDF), Reporte por Semestre — Franjas Horarias (con asignación directa de aula/lab en línea) y Consolidado de Profesores.',
                        'Usuarios y Roles: cree cuentas para Coordinadores, Asistentes y encargados de Funciones Adicionales, defina contraseñas iniciales o bloquee cuentas inactivas.',
                        'Periodos y Configuración: cree nuevos periodos académicos (ej. 2027-2, 2028-1), cambie el periodo activo y use el motor de "Migrar Asignaciones entre Periodos" eligiendo si conserva salones, fusiones, proyecciones y funciones adicionales.',
                    ],
                ),
            ],
            'reglas': [
                ('Cruces Globales', 'El sistema impide asignar el mismo profesor, el mismo salón o el mismo curso/grupo en franjas superpuestas dentro del mismo periodo.'),
                ('Restricción Doctor(a) en Noche', 'Los profesores con nivel de formación Doctor(a) no pueden recibir asignaciones que toquen la jornada Noche (18:00 a 22:00).'),
                ('Disponibilidad Real de Espacios', 'Si un aula o laboratorio está deshabilitado o tiene una franja bloqueada en su matriz de disponibilidad, el sistema bloquea su asignación automáticamente.'),
                ('Tope de 40 Horas Semanales', 'En Funciones Adicionales la suma de Horas de Clase + Horas de Otras Actividades nunca puede superar 40 horas por profesor.'),
                ('Fusión Inter-programas', 'Solo se pueden fusionar cursos pertenecientes a programas académicos diferentes; el bloque fusionado cuenta una sola vez en la carga del profesor.'),
            ],
            'faq': [
                ('¿Cómo preparo un nuevo semestre sin digitación manual desde cero?', 'Ingrese a "Periodos y Configuración", cree el nuevo periodo (ej. 2027-2) y utilice el formulario "Migrar Asignaciones entre Periodos" seleccionando el periodo origen y las opciones a copiar.'),
                ('¿Cómo reemplazo un "profesor nuevo_1" cuando ya es contratado?', 'Vaya a Catálogos → Profesores, edite el registro provisional, ingrese los datos reales (apellidos, nombres, cédula, correo, vinculación) y desmarque "Por contratar". Todas sus asignaciones se actualizan automáticamente.'),
                ('¿Qué pasa si varios profesores aparecen duplicados tras una importación?', 'En el módulo Profesores haga clic en "Unificar duplicados"; el sistema transfiere cédula, correo, celular y formato Apellidos-Nombres hacia el registro con asignaciones y elimina el duplicado sin carga.'),
            ],
        }
    elif cod in (Rol.CIENCIAS_EXACTAS, Rol.CIENCIAS_NATURALES):
        es_exactas = (cod == Rol.CIENCIAS_EXACTAS)
        nombre_area = 'Ciencias Exactas' if es_exactas else 'Ciencias Naturales'
        perfil = {
            'codigo': cod,
            'nombre': nombre_area,
            'titulo_rol': f'Coordinador de {nombre_area}',
            'subtitulo': f'Guía operativa para la programación académica, control de cruces, funciones adicionales y reportes de la Coordinación de {nombre_area}.',
            'resumen': (
                f'El rol de Coordinador de {nombre_area} gestiona la planeación y asignación académica de los cursos '
                f'y profesores asociados a su coordinación en el Departamento de Ciencias Básicas, Sociales y Humanas. '
                f'Permite crear y editar horarios, fusionar cursos entre programas, importar horarios protegiendo otras '
                f'áreas, verificar disponibilidad de aulas y laboratorios en tiempo real, registrar funciones adicionales '
                f'y descargar reportes oficiales en Excel y PDF.'
            ),
            'permisos': [
                ('Dashboard Analítico', 'Acceso completo', 'full', 'Visualización de KPIs, filtros interactivos por coordinación/programa y gráficas.'),
                ('Asignaciones Académicas', 'Gestión operativa', 'full', 'Crear, editar, fusionar, importar (protegido para su área) y eliminar por su área.'),
                ('Horario por Profesor y Programa', 'Acceso completo', 'full', 'Matrices semanales horizontales, cursos fusionados y descargas Excel/PDF.'),
                ('Disponibilidad Aulas y Labs', 'Consulta en tiempo real', 'view', 'Ver espacios libres/ocupados/bloqueados en vivo y saltar directo a + Asignar.'),
                ('Funciones Adicionales', 'Edición + Reportes', 'edit', 'Registrar estudiantes proyectados, otras actividades (tope 40 h) y exportar reportes.'),
                ('Reportes (PDF / Excel)', 'Acceso completo', 'full', 'Descargar reportes, Informe Ejecutivo PDF y asignar aula/lab directamente en tabla.'),
                ('Catálogos (Prof., Cursos, Espacios)', 'Solo consulta', 'view', 'Consultar directorios, mallas, códigos, especialidades y capacidades.'),
                ('Configurar Disponibilidad Espacios', 'No habilitado', 'none', 'Reservado al Administrador y al Coordinador de Laboratorios.'),
                ('Usuarios, Roles y Periodos', 'No habilitado', 'none', 'Reservado exclusivamente al rol Administrador.'),
                ('JARVIS CBSH (Texto y Voz)', 'Acceso completo', 'full', 'Consultas de disponibilidad docente/espacios, hilo de 3 turnos, Informe y Manual PDF.'),
            ],
            'modulos_guia': [
                (
                    '1. Dashboard y Seguimiento de Carga',
                    f'Revise el avance de la Coordinación de {nombre_area} en tiempo real aplicando filtros en el Dashboard.',
                    [
                        f'Filtre por Coordinación "{nombre_area}" y por el periodo académico vigente para monitorear bloques programados, bloques sin salón y cruces activos (objetivo: 0).',
                        'Verifique los profesores con menor carga horaria para equilibrar nuevas asignaciones.',
                    ],
                ),
                (
                    '2. Creación de Asignaciones, Multi-bloque y Fusión de Cursos',
                    'El módulo Asignaciones centraliza la programación horaria con validaciones automáticas en tiempo real.',
                    [
                        'Nueva Asignación: busque el curso por nombre o código y filtre al profesor por nombre. El grupo se asigna por defecto como T01.',
                        'Antes de guardar, observe el indicador en vivo de aulas/laboratorios: el selector marca claramente los espacios disponibles, ocupados o bloqueados para ese día y franja.',
                        'Curso dividido en varios salones: haga clic en "+ Agregar otro bloque horario" para programar sesiones del mismo curso y profesor en distintos días o salones.',
                        'Fusión de cursos: si un curso tiene pocos estudiantes, seleccione fusionarlo con otro curso de igual/similar denominación de un programa diferente; si el curso destino ya está asignado, el sistema precarga horario, salón y profesor sin generar cruce.',
                    ],
                ),
                (
                    '3. Importación Segura y Limpieza por Área',
                    'Las herramientas masivas respetan estrictamente el alcance de su coordinación para evitar sobrescribir trabajo de otras áreas.',
                    [
                        f'Al importar horarios en formato PM-DO-CIB-FO14, el sistema aplica automáticamente el alcance de {nombre_area} y omite profesores de otras áreas o que ya tengan horario cargado (cuando la protección está activa).',
                        f'El botón "Eliminar por Área" solo le permite limpiar asignaciones de {nombre_area} en el periodo seleccionado, solicitando confirmación explícita.',
                    ],
                ),
                (
                    '4. Consulta de Disponibilidad de Aulas y Laboratorios en Tiempo Real',
                    'Evite cruces de espacios consultando el estado real definido por el encargado de laboratorios y aulas.',
                    [
                        'Ingrese a "Disponibilidad Aulas y Labs", seleccione el día, franja horaria y capacidad mínima requerida.',
                        'Identifique los espacios marcados en verde (Disponible) y haga clic en "+ Asignar" para abrir el formulario de asignación con ese salón y franja preseleccionados.',
                    ],
                ),
                (
                    '5. Funciones Adicionales y Reportes Institucionales',
                    'Complete la proyección académica de sus profesores y descargue los entregables oficiales.',
                    [
                        'En "Funciones Adicionales" registre estudiantes proyectados y horas de otras actividades (con descripción) respetando el tope máximo de 40 horas semanales.',
                        'En "Reportes (PDF/Excel)" descargue horarios por profesor (1 hoja por docente), horarios por programa (1 hoja por semestre y PDF), el "Reporte por Semestre — Franjas Horarias" (donde además puede asignar aulas pendientes en línea) y el Informe Ejecutivo PDF.',
                    ],
                ),
            ],
            'reglas': [
                ('Protección de Áreas', f'Sus importaciones y eliminaciones por área se restringen a {nombre_area} sin afectar a las demás coordinaciones.'),
                ('Alerta Doctor(a) en Noche', 'Si intenta asignar un curso en jornada Noche (18:00–22:00) a un profesor con título de Doctor(a), el sistema bloqueará el registro y mostrará la alerta normativa.'),
                ('Control Global de Cruces', 'No se permite cruzar el mismo profesor, el mismo espacio físico ni asignar el mismo curso/grupo a dos profesores distintos.'),
                ('Disponibilidad Real de Espacios', 'Solo se pueden asignar salones habilitados en la franja consultada; los salones marcados como no disponibles o bloqueados por Laboratorios quedan protegidos.'),
                ('Tope 40 Horas', 'La suma de Horas Aula + Otras Actividades en Funciones Adicionales no puede exceder 40 horas semanales.'),
            ],
            'faq': [
                ('¿Cómo encuentro rápido un profesor libre para un horario específico?', 'Abra JARVIS CBSH y pregunte: "¿A qué profesores se les puede asignar un curso el lunes de 8 a 10?". Luego puede refinar en el mismo hilo: "Solo de ' + nombre_area + '".'),
                ('¿Por qué un salón aparece bloqueado en Nueva Asignación?', 'Porque el Administrador o el Coordinador de Laboratorios restringió su disponibilidad en esa franja horaria o el salón ya está ocupado por otra coordinación.'),
                ('¿Puedo asignar el aula desde el módulo de Reportes?', 'Sí. Tanto en el Reporte General como en el Reporte por Semestre — Franjas Horarias puede elegir el aula/laboratorio directamente en la fila y guardar en un clic.'),
            ],
        }
    elif cod == Rol.LABORATORIOS:
        perfil = {
            'codigo': Rol.LABORATORIOS,
            'nombre': 'Laboratorios',
            'titulo_rol': 'Coordinador de Laboratorios y Espacios',
            'subtitulo': 'Guía operativa para el control en tiempo real de disponibilidad de aulas y laboratorios, programación de prácticas y reportería.',
            'resumen': (
                'El rol de Coordinador de Laboratorios tiene una responsabilidad estratégica doble dentro del '
                'Departamento de Ciencias Básicas, Sociales y Humanas: (1) administrar en tiempo real la '
                'disponibilidad general y por franjas horarias de todas las aulas y laboratorios para evitar '
                'cruces y agilizar el trabajo de todas las coordinaciones, y (2) gestionar las asignaciones '
                'académicas, funciones adicionales y reportes correspondientes a Laboratorios.'
            ),
            'permisos': [
                ('Disponibilidad Aulas y Labs', 'Administrar + Consultar', 'full', 'Habilitar/deshabilitar espacios, definir matriz Días × Horas y publicar notas en vivo.'),
                ('Dashboard Analítico', 'Acceso completo', 'full', 'KPIs de ocupación de aulas/laboratorios, bloques sin salón y filtros en tiempo real.'),
                ('Asignaciones Académicas', 'Gestión operativa', 'full', 'Crear, editar, fusionar, importar y gestionar asignaciones de Laboratorios.'),
                ('Horario por Profesor y Programa', 'Acceso completo', 'full', 'Consultar horarios completos y detectar prácticas fusionadas o sin espacio.'),
                ('Funciones Adicionales', 'Edición + Reportes', 'edit', 'Registrar proyecciones y otras actividades (tope 40 h) y exportar reportes.'),
                ('Reportes (PDF / Excel)', 'Acceso completo', 'full', 'Descargar reportes, Informe Ejecutivo PDF y asignar aulas/labs directo desde tabla.'),
                ('Catálogos (Prof., Cursos, Espacios)', 'Consulta + Disponibilidad', 'view', 'Consultar catálogos y acceder al botón de disponibilidad en cada aula/laboratorio.'),
                ('Usuarios, Roles y Periodos', 'No habilitado', 'none', 'Reservado exclusivamente al rol Administrador.'),
                ('JARVIS CBSH (Texto y Voz)', 'Acceso completo', 'full', 'Consultar salones libres por capacidad/sede/franja, hilo de 3 turnos y Manual/Informe PDF.'),
            ],
            'modulos_guia': [
                (
                    '1. Administración de Disponibilidad de Aulas y Laboratorios en Tiempo Real',
                    'Esta es la función central del rol: cualquier cambio que guarde se refleja inmediatamente para todos los roles del sistema.',
                    [
                        'Ingrese a "Disponibilidad Aulas y Labs" (o a "Aulas y Laboratorios") y haga clic en el botón "Disponibilidad" del espacio deseado.',
                        'Estado general: active o desactive "Disponible para asignación". Si lo desactiva, ningún coordinador podrá asignar ese espacio hasta que vuelva a habilitarse.',
                        'Control por franjas horarias: active "Controlar disponibilidad por franjas (Días × Horas)" y haga clic sobre las celdas de la matriz interactiva para marcar en verde las horas habilitadas y en rojo las horas bloqueadas (mantenimiento, reservas o alistamiento).',
                        'Agregue una "Nota de disponibilidad" (ej. "En mantenimiento lunes 6–10 a.m.") y guarde. El sistema valida estas reglas en vivo en Nueva Asignación, Edición, Reportes y verificador de cruces.',
                    ],
                ),
                (
                    '2. Monitoreo en Vivo y Filtro por Capacidad',
                    'Supervise la ocupación real de toda la planta física de aulas y laboratorios.',
                    [
                        'En "Disponibilidad Aulas y Labs" filtre por Sede, Tipo (Aula/Laboratorio), Capacidad mínima, Día y Franja Horaria.',
                        'Verifique de inmediato qué espacios están Libres, Ocupados (con detalle del curso y profesor) o Bloqueados por configuración.',
                        'Haga clic en el nombre de cualquier espacio para abrir su matriz semanal horizontal (días en horizontal, horas en vertical) y revisar todos los bloques asignados.',
                    ],
                ),
                (
                    '3. Asignaciones de Laboratorios y Asignación Rápida de Espacios',
                    'Programe prácticas de laboratorio y complete los bloques marcados como "Por asignar".',
                    [
                        'Desde "Asignaciones" cree bloques nuevos (grupo por defecto T01), divida sesiones en varios espacios con multi-bloque o fusione cursos entre programas.',
                        'Desde "Reportes (PDF/Excel)" — tanto en el Reporte General como en el Reporte por Semestre — asigne directamente el aula o laboratorio en la misma tabla sin abrir formularios adicionales.',
                    ],
                ),
                (
                    '4. Funciones Adicionales y Reportes',
                    'Gestione las actividades complementarias del personal docente y descargue la documentación oficial.',
                    [
                        'Registre en "Funciones Adicionales" estudiantes proyectados y otras actividades respetando el límite de 40 horas semanales.',
                        'Genere el Informe Ejecutivo PDF (general o filtrado por Laboratorios) desde Reportes o solicitándolo directamente a JARVIS CBSH.',
                    ],
                ),
            ],
            'reglas': [
                ('Efecto Inmediato en Todo el Sistema', 'Al bloquear un espacio o una franja en su matriz de disponibilidad, el bloqueo aplica al instante en Nueva Asignación, multi-bloque y asignación inline en Reportes.'),
                ('Validación Global de Cruces', 'Ningún aula o laboratorio puede asignarse simultáneamente a dos cursos distintos (salvo cuando el curso es fusionado en un mismo bloque).'),
                ('Restricción Doctor(a) en Noche', 'Los profesores con título de Doctor(a) no pueden ser asignados en horario nocturno (18:00–22:00).'),
                ('Tope 40 Horas', 'En Funciones Adicionales la suma total de horas semanales por profesor no puede superar 40 horas.'),
            ],
            'faq': [
                ('¿Cómo bloqueo un laboratorio solo los miércoles en la mañana por mantenimiento?', 'Abra "Disponibilidad" de ese laboratorio, mantenga activo "Disponible para asignación", marque "Controlar disponibilidad por franjas", desmarque las casillas de miércoles 06:00 a 12:00, escriba la nota y guarde.'),
                ('¿Cómo sé qué bloques aún no tienen salón asignado?', 'En el Dashboard filtre por Espacio: "Por asignar", o pregunte a JARVIS: "¿Qué clases no tienen aula asignada?".'),
                ('¿Los demás coordinadores ven las notas de disponibilidad que registro?', 'Sí. Todos los roles visualizan en tiempo real el estado y la nota operativa tanto en "Disponibilidad Aulas y Labs" como en el selector de espacios.'),
            ],
        }
    elif cod == Rol.ASISTENTE:
        perfil = {
            'codigo': Rol.ASISTENTE,
            'nombre': 'Asistente',
            'titulo_rol': 'Asistente Administrativo del Departamento',
            'subtitulo': 'Guía operativa para actualización del directorio de profesores, consulta de horarios y descarga de reportes oficiales.',
            'resumen': (
                'El rol de Asistente está diseñado para el apoyo administrativo del Departamento de Ciencias Básicas, '
                'Sociales y Humanas. Concentra permisos precisos para mantener actualizada la base de datos de '
                'profesores (datos personales, contacto, especialidad, cumpleaños y vinculación), consultar horarios '
                'y disponibilidad de aulas/laboratorios en tiempo real, y descargar todos los reportes institucionales '
                'en Excel y PDF (incluyendo el Consolidado de Profesores), protegiendo la integridad de las '
                'asignaciones académicas.'
            ),
            'permisos': [
                ('Dashboard Analítico', 'Consulta interactiva', 'view', 'Explorar KPIs, gráficas interactivas y filtros detallados de todo el departamento.'),
                ('Catálogo de Profesores', 'Edición completa', 'edit', 'Editar información de profesores, cédula, correo, celular, especialidad y cumpleaños.'),
                ('Reportes (PDF / Excel)', 'Descarga completa', 'full', 'Descargar Consolidado de Profesores (Excel/PDF), Horarios, Franjas e Informe Ejecutivo PDF.'),
                ('Horario por Profesor y Programa', 'Solo consulta', 'view', 'Visualizar matrices semanales de profesores y programas académicos.'),
                ('Disponibilidad Aulas y Labs', 'Consulta en tiempo real', 'view', 'Consultar disponibilidad, ocupación y notas de salones y laboratorios en vivo.'),
                ('Funciones Adicionales', 'Consulta + Reportes', 'view', 'Visualizar consolidados y descargar reportes en Excel y PDF (sin edición).'),
                ('Asignaciones Académicas', 'No habilitado', 'none', 'No puede crear, modificar, eliminar asignaciones ni asignar salones en reportes.'),
                ('Catálogos (Cursos, Programas, Sedes)', 'No habilitado', 'none', 'Administrados por el rol Administrador.'),
                ('Usuarios, Roles y Periodos', 'No habilitado', 'none', 'Reservado exclusivamente al rol Administrador.'),
                ('JARVIS CBSH (Texto y Voz)', 'Acceso completo', 'full', 'Consultar profesores, cumpleaños, horarios, reportes, Informe PDF y Manual PDF.'),
            ],
            'modulos_guia': [
                (
                    '1. Actualización del Directorio de Profesores',
                    'El módulo Profesores es su espacio principal de edición para mantener completos los registros docentes.',
                    [
                        'Ingrese a "Profesores" en el menú lateral y busque al profesor por nombre, cédula, área o vinculación.',
                        'Haga clic en "Editar" para actualizar identificación (reemplazando códigos pendientes PEND-), correo institucional, teléfono celular, especialidad, nivel de formación, vinculación y fecha de cumpleaños.',
                        'Verifique en la tabla principal que los campos de especialidad y cumpleaños aparezcan correctamente registrados.',
                    ],
                ),
                (
                    '2. Descarga del Consolidado de Profesores y Reportes Oficiales',
                    'Desde "Reportes (PDF/Excel)" puede descargar todos los entregables administrativos en un clic.',
                    [
                        'Consolidado General de Profesores: seleccione un área específica (opcional) o deje "Todas las áreas" y haga clic en "Descargar Consolidado Excel" o "Descargar Consolidado PDF".',
                        'Horarios por Profesor y por Programa: descargue el archivo Excel consolidado con una hoja por cada profesor, los horarios por programa (1 hoja por semestre en Excel o PDF) y el Reporte por Semestre — Franjas Horarias.',
                        'Informe Ejecutivo PDF: haga clic en "Informe Ejecutivo PDF" en la parte superior de Reportes (o pídaselo a JARVIS) para obtener el documento gerencial completo con gráficas.',
                    ],
                ),
                (
                    '3. Consulta de Horarios, Disponibilidad y Dashboard',
                    'Acceda en tiempo real a la información académica sin riesgo de alterar programaciones.',
                    [
                        'Use el Dashboard con sus 8 filtros combinables para revisar cifras por periodo, coordinación, programa o jornada.',
                        'En "Horario por Profesor", "Horario por Programa" y "Disponibilidad Aulas y Labs" verifique horarios y disponibilidad en vivo para atender solicitudes de profesores o estudiantes.',
                        'Use JARVIS CBSH para consultas rápidas como "Cumpleaños de profesores este mes", "Profesores con menos de 24 horas" o "Horario de [nombre del profesor]".',
                    ],
                ),
            ],
            'reglas': [
                ('Protección de Asignaciones', 'El rol Asistente no modifica ni elimina bloques de horario ni asignaciones de aulas; cualquier cambio de horario debe solicitarse al Coordinador del área.'),
                ('Datos Completos de Profesores', 'Mantener actualizados cédula, correo, celular, especialidad y fecha de cumpleaños garantiza reportes consolidados y búsquedas precisas en JARVIS.'),
                ('Consistencia de Periodos', 'Al descargar reportes de horarios o funciones adicionales, verifique el filtro de periodo académico seleccionado.'),
            ],
            'faq': [
                ('¿Por qué no me aparece el botón de crear asignación o guardar salón?', 'Por política de permisos del rol Asistente, la creación y edición de horarios corresponde únicamente a los Coordinadores y al Administrador.'),
                ('¿Cómo descargo rápidamente el directorio de profesores en Excel o PDF?', 'Ingrese a Reportes (PDF/Excel) → tarjeta "Consolidado General de Profesores", elija el área deseada (o todas) y presione Excel o PDF.'),
                ('¿Puedo consultar cumpleaños de profesores por mes con JARVIS?', 'Sí. Abra JARVIS CBSH y escriba o diga: "Cumpleaños de profesores en mayo" (y luego puede continuar el hilo preguntando "¿Y en junio?").'),
            ],
        }
    else:  # Rol.FUNCIONES_ADICIONALES
        perfil = {
            'codigo': Rol.FUNCIONES_ADICIONALES,
            'nombre': 'Funciones Adicionales',
            'titulo_rol': 'Responsable de Funciones Adicionales',
            'subtitulo': 'Guía operativa para la gestión de carga complementaria (tope 40 h), proyección de estudiantes y reportes de horarios.',
            'resumen': (
                'El rol de Funciones Adicionales está especializado en la consolidación de la carga total semanal '
                'de los profesores del Departamento de Ciencias Básicas, Sociales y Humanas. Permite editar las '
                'proyecciones de estudiantes, registrar las horas y descripciones de otras actividades bajo la '
                'validación estricta del tope de 40 horas semanales, emitir el Formato Proyección de Asignación '
                'Académica (individual y general por coordinación), consultar horarios y descargar reportes por '
                'profesor y por programa.'
            ),
            'permisos': [
                ('Funciones Adicionales', 'Edición completa', 'full', 'Registrar estudiantes proyectados, horas/descripción de otras actividades (máx. 40 h) y reportes.'),
                ('Dashboard Analítico', 'Consulta interactiva', 'view', 'Monitorear KPIs de horas aula, horas otras actividades, gran total y filtros en vivo.'),
                ('Horario por Profesor', 'Consulta + Descarga', 'view', 'Ver matriz semanal de cada profesor y descargar horarios en Excel y PDF.'),
                ('Horario por Programa', 'Consulta + Descarga', 'view', 'Consultar horarios por programa (con cursos fusionados) y descargar Excel/PDF.'),
                ('Disponibilidad Aulas y Labs', 'Consulta en tiempo real', 'view', 'Visualizar disponibilidad y ocupación actual de aulas y laboratorios.'),
                ('Reportes (PDF / Excel)', 'Descarga de reportes', 'full', 'Descargar reportes de Funciones Adicionales, horarios por profesor/programa e Informe PDF.'),
                ('Asignaciones Académicas', 'No habilitado', 'none', 'No modifica bloques de horario ni asigna salones.'),
                ('Catálogos y Administración', 'No habilitado', 'none', 'Sin acceso de edición a catálogos maestros, usuarios ni configuración.'),
                ('JARVIS CBSH (Texto y Voz)', 'Acceso completo', 'full', 'Consultar cargas horarias, profesores < 24 h, funciones adicionales, Informe y Manual PDF.'),
            ],
            'modulos_guia': [
                (
                    '1. Gestión del Módulo Funciones Adicionales (Validación Tope 40 h)',
                    'Este es el módulo principal de trabajo para su rol.',
                    [
                        'Ingrese a "Funciones Adicionales" y seleccione el periodo académico y, si desea, filtre por Coordinación.',
                        'Haga clic en "Gestionar" sobre un profesor para ver automáticamente sus cursos asignados: código, nombre, semestre, créditos, programa, grupo, malla, horario, franja horaria y total de horas de clase.',
                        'Para cada curso diligencie el campo "N° de estudiantes proyectados".',
                        'En la sección de Otras Actividades, registre las horas asignadas y la descripción detallada de cada actividad (investigación, tutorías, comité curricular, dirección, preparación, etc.).',
                        'Antes de guardar, el sistema totaliza Horas de Clase + Horas de Otras Actividades y bloquea el guardado si la suma excede las 40 horas semanales.',
                    ],
                ),
                (
                    '2. Formato Proyección de Asignación Académica (Individual y General)',
                    'Genere los documentos oficiales exactamente en el formato institucional de la universidad.',
                    [
                        'Reporte individual: desde la lista de Funciones Adicionales descargue el reporte Excel o PDF de un profesor específico.',
                        'Reporte general por coordinación: seleccione la coordinación deseada (o todas) y descargue el Excel o PDF con las 15 columnas oficiales, franja horaria, filas de OTRAS ACTIVIDADES, columna vertical TOTAL HORAS y totales generales al final.',
                    ],
                ),
                (
                    '3. Consulta de Horarios y Reportes por Profesor y Programa',
                    'Verifique la programación académica para validar consistencia de cargas docentes.',
                    [
                        'Ingrese a "Horario por Profesor" para verificar las franjas exactas de cualquier docente y descargar su horario.',
                        'En "Reportes (PDF/Excel)" descargue el Excel multi-hoja con todos los profesores (1 hoja por profesor), los horarios por programa (1 hoja por semestre en Excel y en PDF) y el Informe Ejecutivo PDF.',
                        'Use JARVIS CBSH para identificar rápidamente profesores con margen libre, ej: "Profesores con menos de 24 horas" o "Funciones adicionales".',
                    ],
                ),
            ],
            'reglas': [
                ('Tope Estricto de 40 Horas', 'La suma de Horas Aula (clase) + Horas de Otras Actividades por profesor en un periodo nunca puede superar 40 horas semanales.'),
                ('Filtro por Coordinación', 'El reporte general de Funciones Adicionales puede generarse consolidado para todo el departamento o filtrado por una coordinación específica.'),
                ('Fechas Dinámicas del Periodo', 'Las fechas de inicio y fin en el Formato Proyección de Asignación Académica se toman automáticamente del periodo académico configurado.'),
                ('Separación de Responsabilidades', 'Las modificaciones de bloques horarios o salones deben coordinarse con el Coordinador del área respectiva.'),
            ],
            'faq': [
                ('¿Qué hago si un profesor ya tiene 24 h de clase y requiere 18 h de otras actividades?', 'La suma daría 42 h y el sistema no permitirá guardar. Debe ajustar las horas de otras actividades a máximo 16 h o coordinar un ajuste en su carga de aula.'),
                ('¿Cómo filtro el reporte de Funciones Adicionales para una sola coordinación?', 'En "Reportes (PDF/Excel)" — tarjeta Funciones Adicionales — o en el módulo "Funciones Adicionales", elija la coordinación en el desplegable antes de presionar Excel o PDF.'),
                ('¿Cómo verifico qué profesores todavía tienen horas disponibles?', 'Consulte el Dashboard o pregunte a JARVIS CBSH: "Listado de profesores con horas asignadas inferiores a 24".'),
            ],
        }

    return perfil


def _dibujar_barra_permisos(permisos, width=17.5 * cm):
    """Dibuja una barra proporcional en paleta USB mostrando cobertura de permisos del rol."""
    h = 2.35 * cm
    d = Drawing(width, h)
    total = len(permisos) or 1
    n_full = sum(1 for _, _, lvl, _ in permisos if lvl == 'full')
    n_edit = sum(1 for _, _, lvl, _ in permisos if lvl == 'edit')
    n_view = sum(1 for _, _, lvl, _ in permisos if lvl == 'view')
    n_none = sum(1 for _, _, lvl, _ in permisos if lvl == 'none')

    bar_x = 0.2 * cm
    bar_w = width - 0.4 * cm
    bar_y = 0.95 * cm
    bar_h = 0.78 * cm

    segmentos = [
        (n_full, VERDE_USB, f'Completo ({n_full})'),
        (n_edit, TEAL_PERIODO, f'Edición ({n_edit})'),
        (n_view, VERDE_SUAVE, f'Consulta ({n_view})'),
        (n_none, GRIS_BORDE, f'Restringido ({n_none})'),
    ]

    cur_x = bar_x
    for cnt, col, _ in segmentos:
        if cnt <= 0:
            continue
        seg_w = bar_w * (cnt / total)
        d.add(Rect(cur_x, bar_y, seg_w, bar_h, fillColor=col, strokeWidth=0))
        if seg_w >= 1.5 * cm:
            pct = round((cnt / total) * 100)
            txt_col = colors.white if col in (VERDE_USB, TEAL_PERIODO) else GRIS_TEXTO
            d.add(String(
                cur_x + seg_w / 2, bar_y + 0.27 * cm,
                f'{cnt} ({pct}%)',
                fontName='Helvetica-Bold', fontSize=8, fillColor=txt_col, textAnchor='middle'
            ))
        cur_x += seg_w

    # Leyenda inferior
    leg_y = 0.30 * cm
    leg_x = 0.6 * cm
    step = (width - 1.2 * cm) / 4.0
    for idx, (cnt, col, lbl) in enumerate(segmentos):
        lx = leg_x + idx * step
        d.add(Rect(lx, leg_y, 0.28 * cm, 0.28 * cm, fillColor=col, strokeWidth=0))
        d.add(String(lx + 0.40 * cm, leg_y + 0.04 * cm, lbl, fontName='Helvetica', fontSize=7.5, fillColor=GRIS_TEXTO))
    return d


def generar_manual_usuario_pdf(rol_codigo, buffer=None, firmante='Oscar Valbuena Prada'):
    """
    Construye el Manual de Usuario detallado del rol seleccionado en formato PDF
    usando la misma plantilla institucional de los informes del departamento.
    """
    if buffer is None:
        buffer = io.BytesIO()

    perfil = obtener_definicion_manual_rol(rol_codigo)
    periodo_activo = ConfiguracionSistema.get_periodo_activo()
    hoy = date.today()
    fecha_emision = f"{hoy.day:02d} {MESES_ABR[hoy.month]} {hoy.year}"

    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=2.65 * cm,
        bottomMargin=1.85 * cm,
        title=f"Manual de Usuario — Rol {perfil['nombre']} — CBSH",
        author='Universidad Simón Bolívar — Departamento de Ciencias Básicas, Sociales y Humanas',
    )

    usable_w = letter[0] - 3.6 * cm

    # Tipografía editorial idéntica a informe_pdf.py
    st_eyebrow = ParagraphStyle(
        'MEyebrow', fontName='Helvetica-Bold', fontSize=8.5, leading=11,
        textColor=TEAL_PERIODO, spaceAfter=4,
    )
    st_title = ParagraphStyle(
        'MTitle', fontName='Helvetica-Bold', fontSize=18.5, leading=22,
        textColor=VERDE_USB, spaceAfter=5,
    )
    st_subtitle = ParagraphStyle(
        'MSubtitle', fontName='Helvetica', fontSize=10, leading=14,
        textColor=GRIS_SUB, spaceAfter=10,
    )
    st_sec = ParagraphStyle(
        'MSec', fontName='Helvetica-Bold', fontSize=12.5, leading=16,
        textColor=VERDE_USB, spaceBefore=13, spaceAfter=5, keepWithNext=True,
    )
    st_sub = ParagraphStyle(
        'MSub', fontName='Helvetica-Bold', fontSize=10.2, leading=13.5,
        textColor=GRIS_TEXTO, spaceBefore=8, spaceAfter=3, keepWithNext=True,
    )
    st_body = ParagraphStyle(
        'MBody', fontName='Helvetica', fontSize=9.2, leading=13.5,
        textColor=GRIS_TEXTO, alignment=TA_JUSTIFY, spaceAfter=5,
    )
    st_bullet = ParagraphStyle(
        'MBullet', fontName='Helvetica', fontSize=9.0, leading=13.0,
        textColor=GRIS_TEXTO, leftIndent=14, firstLineIndent=-8, spaceAfter=3.5,
    )
    st_cap = ParagraphStyle(
        'MCap', fontName='Helvetica-Oblique', fontSize=8, leading=10.5,
        textColor=GRIS_MUTED, alignment=TA_CENTER, spaceBefore=3, spaceAfter=8,
    )
    st_th = ParagraphStyle(
        'MTh', fontName='Helvetica-Bold', fontSize=8.3, leading=10.5,
        textColor=VERDE_USB, alignment=TA_LEFT,
    )
    st_td = ParagraphStyle(
        'MTd', fontName='Helvetica', fontSize=8.2, leading=11,
        textColor=GRIS_TEXTO, alignment=TA_LEFT,
    )
    st_td_bold = ParagraphStyle(
        'MTdBold', fontName='Helvetica-Bold', fontSize=8.2, leading=11,
        textColor=GRIS_TEXTO, alignment=TA_LEFT,
    )
    st_box = ParagraphStyle(
        'MBox', fontName='Helvetica', fontSize=8.8, leading=12.8,
        textColor=GRIS_TEXTO, alignment=TA_JUSTIFY,
    )
    st_firma = ParagraphStyle(
        'MFirma', fontName='Helvetica-Bold', fontSize=10, leading=13,
        textColor=GRIS_TEXTO, alignment=TA_LEFT,
    )
    st_firma_sub = ParagraphStyle(
        'MFirmaSub', fontName='Helvetica', fontSize=8.8, leading=12,
        textColor=GRIS_SUB, alignment=TA_LEFT,
    )

    def _tabla_editorial(headers, rows, col_widths):
        data = [[Paragraph(str(h), st_th) for h in headers]]
        for r in rows:
            fila = []
            for idx, val in enumerate(r):
                if isinstance(val, Paragraph):
                    fila.append(val)
                else:
                    st = st_td_bold if idx == 0 else st_td
                    fila.append(Paragraph(str(val), st))
            data.append(fila)
        tbl = Table(data, colWidths=col_widths, repeatRows=1)
        style_cmds = [
            ('BACKGROUND', (0, 0), (-1, 0), VERDE_BG_TH),
            ('LINEABOVE', (0, 0), (-1, 0), 1.1, VERDE_USB),
            ('LINEBELOW', (0, 0), (-1, 0), 0.9, VERDE_USB),
            ('LINEBELOW', (0, -1), (-1, -1), 1.0, VERDE_USB),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ]
        for r_idx in range(1, len(data)):
            if r_idx % 2 == 0:
                style_cmds.append(('BACKGROUND', (0, r_idx), (-1, r_idx), GRIS_ALT))
            if r_idx < len(data) - 1:
                style_cmds.append(('LINEBELOW', (0, r_idx), (-1, r_idx), 0.35, GRIS_BORDE))
        tbl.setStyle(TableStyle(style_cmds))
        return tbl

    def _callout(titulo_caja, texto_caja):
        box = Table(
            [[Paragraph(f'<font color="#09843B"><b>{titulo_caja}:</b></font> {texto_caja}', st_box)]],
            colWidths=[usable_w],
        )
        box.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), VERDE_BG_TH),
            ('LINEBEFORE', (0, 0), (0, -1), 3.0, VERDE_USB),
            ('TOPPADDING', (0, 0), (-1, -1), 7),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
            ('LEFTPADDING', (0, 0), (-1, -1), 10),
            ('RIGHTPADDING', (0, 0), (-1, -1), 10),
        ]))
        return box

    figura_num = [1]  # Figura 1 es la barra de permisos; las ilustraciones comienzan en Figura 2
    st_leg = ParagraphStyle(
        'MLeg', fontName='Helvetica', fontSize=7.8, leading=10.8,
        textColor=GRIS_TEXTO, alignment=TA_LEFT,
    )

    def _bloque_ilustracion(clave, max_w=16.6 * cm, max_h=10.6 * cm):
        spec = CATALOGO_ILUSTRACIONES.get(clave)
        if not spec:
            return None
        img_path = os.path.join(settings.BASE_DIR, 'static', 'img', 'manual', spec['archivo'])
        if not os.path.exists(img_path):
            return None

        with PILImage.open(img_path) as im:
            iw, ih = im.size
        aspect = ih / float(iw or 1)
        w = min(max_w, usable_w)
        h = w * aspect
        if h > max_h:
            h = max_h
            w = h / aspect

        figura_num[0] += 1
        num_fig = figura_num[0]

        img_flow = Image(img_path, width=w, height=h)
        img_flow.hAlign = 'CENTER'

        # Leyenda compacta de insignias numeradas debajo de la captura
        items_leg = [
            f'<font color="#09843B"><b>({n})</b></font> {txt}'
            for n, txt in spec.get('leyenda', [])
        ]
        leg_html = ' &nbsp;·&nbsp; '.join(items_leg)
        leg_tbl = Table(
            [[Paragraph(leg_html, st_leg)]],
            colWidths=[w],
        )
        leg_tbl.hAlign = 'CENTER'
        leg_tbl.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), GRIS_ALT),
            ('LINEBEFORE', (0, 0), (0, -1), 2.5, TEAL_PERIODO),
            ('LINEBELOW', (0, 0), (-1, -1), 0.4, GRIS_BORDE),
            ('TOPPADDING', (0, 0), (-1, -1), 4.5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4.5),
            ('LEFTPADDING', (0, 0), (-1, -1), 7),
            ('RIGHTPADDING', (0, 0), (-1, -1), 7),
        ]))

        return KeepTogether([
            Spacer(1, 0.18 * cm),
            img_flow,
            Spacer(1, 0.12 * cm),
            leg_tbl,
            Paragraph(f"Figura {num_fig}. {spec['titulo']}", st_cap),
        ])

    story = []

    # ---- PORTADILLA INSTITUCIONAL ----
    story.append(Paragraph('MANUAL DE USUARIO DEL SISTEMA · DOCUMENTACIÓN OFICIAL POR ROL', st_eyebrow))
    story.append(Paragraph(f"Manual de Usuario — Rol {perfil['titulo_rol']}", st_title))
    story.append(Paragraph(perfil['subtitulo'], st_subtitle))

    meta_rows = [
        ['Institución', 'Universidad Simón Bolívar — Barranquilla y Cúcuta', 'Periodo activo', periodo_activo],
        ['Dependencia', 'Departamento de Ciencias Básicas, Sociales y Humanas', 'Fecha de emisión', fecha_emision],
        ['Rol documentado', perfil['titulo_rol'], 'Versión del sistema', 'CBSH v2.5 (con JARVIS CBSH)'],
    ]
    meta_tbl = Table(
        [
            [
                Paragraph(f'<b>{r[0]}</b>', st_td_bold),
                Paragraph(r[1], st_td),
                Paragraph(f'<b>{r[2]}</b>', st_td_bold),
                Paragraph(r[3], st_td),
            ]
            for r in meta_rows
        ],
        colWidths=[2.9 * cm, 7.6 * cm, 3.0 * cm, 4.0 * cm],
    )
    meta_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), GRIS_ALT),
        ('LINEABOVE', (0, 0), (-1, 0), 1.0, VERDE_USB),
        ('LINEBELOW', (0, -1), (-1, -1), 1.0, VERDE_USB),
        ('LINEBELOW', (0, 0), (-1, -2), 0.35, GRIS_BORDE),
        ('TOPPADDING', (0, 0), (-1, -1), 4.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    story.append(meta_tbl)
    story.append(Spacer(1, 0.35 * cm))

    # ---- SECCIÓN 1: PROPÓSITO Y PERFIL DEL ROL ----
    story.append(Paragraph('1. Propósito del sistema y perfil del rol', st_sec))
    story.append(Paragraph(perfil['resumen'], st_body))
    story.append(_callout(
        'Principio de operación',
        'Toda la información consultada en pantallas, reportes Excel/PDF y en el asistente JARVIS CBSH se calcula en tiempo real directamente sobre la base de datos institucional, garantizando trazabilidad y control global de cruces entre todas las coordinaciones.'
    ))
    story.append(Spacer(1, 0.2 * cm))

    # ---- SECCIÓN 2: MATRIZ DE PERMISOS Y MÓDULOS ----
    story.append(Paragraph('2. Matriz de permisos y cobertura de módulos', st_sec))
    story.append(Paragraph(
        f"La siguiente tabla detalla el nivel de acceso asignado al rol <b>{perfil['titulo_rol']}</b> en cada módulo de la plataforma:",
        st_body,
    ))

    perm_rows = []
    for mod, estado, lvl, desc in perfil['permisos']:
        color_hex = {
            'full': '#09843B',
            'edit': '#0E7490',
            'view': '#4B5563',
            'none': '#B91C1C',
        }.get(lvl, '#1F2937')
        perm_rows.append([
            mod,
            Paragraph(f'<font color="{color_hex}"><b>{estado}</b></font>', st_td_bold),
            desc,
        ])
    story.append(_tabla_editorial(
        ['Módulo del sistema', 'Nivel de permiso', 'Alcance operativo del rol'],
        perm_rows,
        [4.5 * cm, 3.6 * cm, usable_w - 8.1 * cm],
    ))
    story.append(Spacer(1, 0.25 * cm))
    story.append(KeepTogether([
        _dibujar_barra_permisos(perfil['permisos'], width=usable_w),
        Paragraph(f"Figura 1. Distribución de niveles de acceso del rol {perfil['titulo_rol']} sobre los módulos del sistema.", st_cap),
    ]))

    # ---- SECCIÓN 3: ACCESO, NAVEGACIÓN Y SEGURIDAD ----
    story.append(Paragraph('3. Acceso al sistema, interfaz y seguridad', st_sec))
    for paso in [
        '<b>Inicio de sesión:</b> ingrese con su usuario y contraseña institucional asignados por el Administrador. Si su cuenta requiere cambio de contraseña inicial, el sistema le guiará automáticamente.',
        '<b>Barra superior (Topbar):</b> muestra el título del módulo activo, el botón visible de <b>Manual de Usuario (PDF)</b> (donde puede descargar el manual de su rol o elegir otro), el selector de <b>Modo Claro / Oscuro</b>, su insignia de rol, cambio de contraseña y cierre de sesión.',
        '<b>Menú lateral (Sidebar):</b> agrupa únicamente los módulos habilitados para su rol, más el acceso rápido a Manual de Usuario en la sección de Ayuda.',
        '<b>Botón flotante JARVIS CBSH:</b> ubicado en la esquina inferior derecha de todas las pantallas, disponible por texto y por comando de voz para resolver consultas en tiempo real.',
    ]:
        story.append(Paragraph(f'• {paso}', st_bullet))
    fig_login = _bloque_ilustracion('login', max_w=13.5 * cm, max_h=8.4 * cm)
    if fig_login:
        story.append(fig_login)

    # ---- SECCIÓN 4: GUÍA PASO A PASO DE LOS MÓDULOS DEL ROL ----
    story.append(Paragraph('4. Guía operativa paso a paso por módulo', st_sec))
    story.append(Paragraph(
        f"A continuación se describen los flujos recomendados con capturas ilustrativas reales del sistema para el rol <b>{perfil['titulo_rol']}</b>:",
        st_body,
    ))
    mapa_ilust = ILUSTRACIONES_POR_MODULO.get(perfil['codigo'], {})
    for mod_idx, (sub_tit, intro_txt, pasos) in enumerate(perfil['modulos_guia']):
        bloque = [
            Paragraph(sub_tit, st_sub),
            Paragraph(intro_txt, st_body),
        ]
        for idx, p in enumerate(pasos, start=1):
            bloque.append(Paragraph(f'<b>{idx}.</b> {p}', st_bullet))
        story.append(KeepTogether(bloque[:3]))
        for elem in bloque[3:]:
            story.append(elem)
        for clave_img in mapa_ilust.get(mod_idx, []):
            fig = _bloque_ilustracion(clave_img)
            if fig:
                story.append(fig)

    # ---- SECCIÓN 5: REGLAS DE NEGOCIO Y VALIDACIONES ----
    story.append(Paragraph('5. Reglas institucionales y validaciones automáticas', st_sec))
    story.append(Paragraph(
        'El sistema incorpora controles automáticos para proteger la calidad académica de la programación:',
        st_body,
    ))
    story.append(_tabla_editorial(
        ['Regla / Control', 'Comportamiento del sistema'],
        perfil['reglas'],
        [4.8 * cm, usable_w - 4.8 * cm],
    ))

    # ---- SECCIÓN 6: GUÍA DE JARVIS CBSH ----
    story.append(Paragraph('6. Guía de uso de JARVIS CBSH (Texto, Voz, Hilo y Preguntas Guía)', st_sec))
    story.append(Paragraph(
        'JARVIS CBSH es el asistente inteligente integrado en todas las vistas y roles del sistema. '
        'Responde exclusivamente con datos reales de la base de datos y ofrece herramientas interactivas '
        'para afinar cada búsqueda:',
        st_body,
    ))
    jarvis_rows = [
        ['Consulta por texto o voz', 'Escriba su pregunta o presione el botón del micrófono (Chrome/Edge) para dictarla. Active o silencie la lectura en voz alta desde el icono de altavoz en la cabecera.'],
        ['Hilo conversacional (máx. 3 consultas)', 'JARVIS conserva hasta 3 consultas recientes del mismo hilo para que pueda refinar sin repetir todo (ej. "Profesores disponibles lunes de 8 a 10" → "¿Y el martes?" → "Solo Ciencias Exactas").'],
        ['Preguntas guía de precisión', 'Cuando su consulta es amplia o puede afinarse, JARVIS le formula una pregunta aclaratoria y le muestra botones rápidos sugeridos para llegar a una respuesta cada vez más exacta.'],
        ['Botón Nueva conversación', 'Haga clic en "Nueva conversación" (o diga "Nueva conversación") para reiniciar el hilo a 0/3 consultas e iniciar un tema completamente nuevo.'],
        ['Informe Ejecutivo PDF', 'Pida "Crea un informe ejecutivo en PDF" (general, por coordinación o por programa) para descargarlo con la plantilla institucional.'],
        ['Descarga de Manual PDF', 'Pida "Manual de usuario" o "Manual del rol [nombre]" para descargar directamente la guía PDF correspondiente.'],
    ]
    story.append(_tabla_editorial(
        ['Capacidad de JARVIS CBSH', 'Cómo aprovecharla en su gestión'],
        jarvis_rows,
        [4.8 * cm, usable_w - 4.8 * cm],
    ))
    fig_jarvis = _bloque_ilustracion('jarvis_cbsh')
    if fig_jarvis:
        story.append(fig_jarvis)

    # ---- SECCIÓN 7: PREGUNTAS FRECUENTES ----
    sec7_hdr = Paragraph('7. Preguntas frecuentes y buenas prácticas', st_sec)
    if perfil['faq']:
        q0, a0 = perfil['faq'][0]
        story.append(KeepTogether([
            sec7_hdr,
            Paragraph(f'<b>¿{q0.lstrip("¿")}</b>', st_sub),
            Paragraph(a0, st_body),
        ]))
        for q_faq, a_faq in perfil['faq'][1:]:
            story.append(KeepTogether([
                Paragraph(f'<b>¿{q_faq.lstrip("¿")}</b>', st_sub),
                Paragraph(a_faq, st_body),
            ]))
    else:
        story.append(sec7_hdr)

    # ---- BLOQUE DE FIRMA INSTITUCIONAL ----
    story.append(Spacer(1, 0.55 * cm))
    story.append(KeepTogether([
        HRFlowable(width=7.5 * cm, thickness=0.8, color=VERDE_USB, hAlign='LEFT'),
        Spacer(1, 0.12 * cm),
        Paragraph(firmante, st_firma),
        Paragraph('Jefe de Departamento de Ciencias Básicas, Sociales y Humanas', st_firma_sub),
        Paragraph('Universidad Simón Bolívar · Soporte técnico: Ing. Wilson Castellanos', st_firma_sub),
    ]))

    def _make_canvas(*args, **kwargs):
        return _InformeNumberedCanvas(
            *args,
            periodo_hdr=perfil['nombre'],
            titulo_corto='Manual de usuario — Rol:',
            **kwargs,
        )

    doc.build(story, canvasmaker=_make_canvas)
    return buffer
