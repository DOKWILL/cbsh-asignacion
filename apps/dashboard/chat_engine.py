"""
Motor de consultas en lenguaje natural para JARVIS CBSH.

Consulta directamente la base de datos en tiempo real (cero alucinaciones,
sin depender de APIs externas) para responder preguntas sobre:
- Horarios y clases programadas (generales, por día, franja, curso, programa, área, malla, semestre, profesor o salón)
- Disponibilidad de profesores para asignar un curso o cubrir un día/horario (ordenados por menor carga asignada)
- Profesores con carga horaria menor/mayor/entre X horas (clase, otras actividades, total)
- Disponibilidad y horario de aulas y laboratorios (por día, franja horaria, sede y capacidad)
- Información detallada de cualquier profesor (horario, horas, especialidad, cumpleaños, contacto, otras actividades)
- Directorio de profesores (por área, vinculación, formación, cumpleaños)
- Cursos, programas académicos y mallas curriculares
- Funciones adicionales, otras actividades y estudiantes proyectados
- Cruces de horario activos, bloques sin salón ("Por asignar") y profesores provisionales ("Por contratar")
- Descarga directa de reportes en Excel y PDF
- Resumen general y KPIs del periodo
"""
import re
import unicodedata
from datetime import date, time
from decimal import Decimal

from django.db.models import Q
from django.urls import reverse

from apps.auth_app.models import ConfiguracionSistema
from apps.profesores.models import Profesor
from apps.profesores.unificador import normalizar_nombre, tokens_nombre
from apps.materias.models import Materia, Programa
from apps.espacios.models import EspacioFisico, Sede
from apps.asignaciones.models import Asignacion
from apps.asignaciones.jornadas import toca_franja_noche
from apps.asignaciones.views import detectar_cruces_en_lista, DIAS_SEMANA_ORDEN
from apps.funciones_adicionales.models import FuncionAdicional, ProyeccionAsignacion, MAX_HORAS_SEMANALES


DIAS_TEXTO = {
    'LUNES': ('lunes', 'Lunes'),
    'MARTES': ('martes', 'Martes'),
    'MIERCOLES': ('miercoles', 'Miércoles'),
    'JUEVES': ('jueves', 'Jueves'),
    'VIERNES': ('viernes', 'Viernes'),
    'SABADO': ('sabado', 'Sábado'),
    'DOMINGO': ('domingo', 'Domingo'),
}

WEEKDAY_TO_DIA = {
    0: ('lunes', 'Lunes'),
    1: ('martes', 'Martes'),
    2: ('miercoles', 'Miércoles'),
    3: ('jueves', 'Jueves'),
    4: ('viernes', 'Viernes'),
    5: ('sabado', 'Sábado'),
    6: ('domingo', 'Domingo'),
}

DIA_ORDEN_MAP = {k: i for i, (k, _) in enumerate(DIAS_SEMANA_ORDEN)}

MESES_TEXTO = {
    'ENERO': (1, 'Enero'),
    'FEBRERO': (2, 'Febrero'),
    'MARZO': (3, 'Marzo'),
    'ABRIL': (4, 'Abril'),
    'MAYO': (5, 'Mayo'),
    'JUNIO': (6, 'Junio'),
    'JULIO': (7, 'Julio'),
    'AGOSTO': (8, 'Agosto'),
    'SEPTIEMBRE': (9, 'Septiembre'),
    'SETIEMBRE': (9, 'Septiembre'),
    'OCTUBRE': (10, 'Octubre'),
    'NOVIEMBRE': (11, 'Noviembre'),
    'DICIEMBRE': (12, 'Diciembre'),
}

MESES_NOMBRES = {
    1: 'Enero', 2: 'Febrero', 3: 'Marzo', 4: 'Abril',
    5: 'Mayo', 6: 'Junio', 7: 'Julio', 8: 'Agosto',
    9: 'Septiembre', 10: 'Octubre', 11: 'Noviembre', 12: 'Diciembre',
}

SEMESTRES_PALABRA = {
    'PRIMER': 1, 'PRIMERO': 1,
    'SEGUNDO': 2,
    'TERCER': 3, 'TERCERO': 3,
    'CUARTO': 4,
    'QUINTO': 5,
    'SEXTO': 6,
    'SEPTIMO': 7,
    'OCTAVO': 8,
    'NOVENO': 9,
    'DECIMO': 10,
}


def _fmt_dec(val):
    v = Decimal(val).quantize(Decimal('0.01'))
    return str(int(v)) if v == int(v) else f"{v:.2f}"


def _normalizar_consulta(texto):
    """Normaliza a MAYÚSCULAS sin tildes preservando :, -, <, >, =, . para horas, periodos y operadores."""
    if not texto:
        return ''
    s = unicodedata.normalize('NFKD', str(texto).strip())
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    s = s.upper()
    s = re.sub(r'\bA\s*\.\s*M\.?\b', 'AM', s)
    s = re.sub(r'\bP\s*\.\s*M\.?\b', 'PM', s)
    s = re.sub(r'\bMEDIO\s+DIA\b', 'MEDIODIA', s)
    return re.sub(r'\s+', ' ', s).strip()


def _extraer_periodo(texto_raw_norm, periodo_default):
    m = re.search(r'\b(20\d{2}\s*-\s*[12])\b', texto_raw_norm)
    if m:
        return m.group(1).replace(' ', '')
    if 'TODOS LOS PERIODOS' in texto_raw_norm or 'HISTORICO' in texto_raw_norm:
        return ''
    return periodo_default


def _extraer_dia(texto_norm, tiene_hora_numerica=False):
    if re.search(r'\bHOY\b', texto_norm):
        return WEEKDAY_TO_DIA[date.today().weekday()]
    for clave, par in DIAS_TEXTO.items():
        if re.search(rf'\b{clave}\b', texto_norm):
            return par
    # "mañana de 8 a 10" (sin "en la / de la / por la / jornada") -> día de mañana
    if (
        tiene_hora_numerica
        and re.search(r'\bMANANA\b', texto_norm)
        and not re.search(r'\b(?:LA|JORNADA)\s+MANANA\b', texto_norm)
    ):
        return WEEKDAY_TO_DIA[(date.today().weekday() + 1) % 7]
    return None, None


def _extraer_rango_horario(texto_raw_norm):
    """Extrae (hora_inicio, hora_fin, descripcion, es_numerico) de frases como '8 a 10', '8:00 a 10:00', 'de 2 a 4 pm', 'a las 8', 'tarde', 'noche'."""
    m = re.search(
        r'(?:(?:DE|DESDE|ENTRE)\s+(?:LAS?\s+)?)?'
        r'(?<!\d)(\d{1,2})(?::(\d{2}))?(?:\s*(AM|PM))?'
        r'\s*(?:A\s+(?:LAS?\s+)?|Y\s+(?:LAS?\s+)?|HASTA\s+(?:LAS?\s+)?|-\s*)'
        r'(\d{1,2})(?::(\d{2}))?(?!\d)(?:\s*(AM|PM))?'
        r'(?:\s+DE\s+LA\s+(MANANA|TARDE|NOCHE))?',
        texto_raw_norm,
    )
    if m:
        despues = texto_raw_norm[m.end():m.end() + 20]
        antes = texto_raw_norm[max(0, m.start() - 22):m.start()]
        if not re.search(r'\b(HORA|HORAS|ESTUDIANTE|PERSONA|CAPACIDAD|CREDITO|SEMESTRE|MALLA)\b', despues) and not re.search(
            r'\b(CAPACIDAD|ESTUDIANTES|HORAS|CARGA|CREDITOS|MALLA)\b', antes
        ):
            h1, m1, suf1 = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or '')
            h2, m2, suf2 = int(m.group(4)), int(m.group(5) or 0), (m.group(6) or '')
            parte_dia = m.group(7) or ''

            es_pm_global = (parte_dia in ('TARDE', 'NOCHE')) or (not suf1 and suf2 == 'PM')
            if (suf1 == 'PM' or es_pm_global) and 1 <= h1 <= 11:
                h1 += 12
            if (suf2 == 'PM' or parte_dia in ('TARDE', 'NOCHE')) and 1 <= h2 <= 11:
                h2 += 12
            elif not suf1 and not suf2 and not parte_dia:
                if 1 <= h1 <= 5 and 1 <= h2 <= 9 and h1 < h2:
                    h1 += 12
                    h2 += 12
                elif 10 <= h1 <= 12 and 1 <= h2 <= 6:
                    h2 += 12

            if 6 <= h1 <= 22 and 6 <= h2 <= 23 and 0 <= m1 <= 59 and 0 <= m2 <= 59 and (h1, m1) < (h2, m2):
                hi, hf = time(h1, m1), time(h2, m2)
                return hi, hf, f"{hi.strftime('%H:%M')} - {hf.strftime('%H:%M')}", True

    m_one = re.search(
        r'\bA\s+LAS?\s+(?<!\d)(\d{1,2})(?::(\d{2}))?(?!\d)(?:\s*(AM|PM))?(?:\s+DE\s+LA\s+(MANANA|TARDE|NOCHE))?\b',
        texto_raw_norm,
    )
    if m_one:
        h1, m1, suf1, parte_dia = int(m_one.group(1)), int(m_one.group(2) or 0), (m_one.group(3) or ''), (m_one.group(4) or '')
        if (suf1 == 'PM' or parte_dia in ('TARDE', 'NOCHE')) and 1 <= h1 <= 11:
            h1 += 12
        elif not suf1 and not parte_dia and 1 <= h1 <= 5:
            h1 += 12
        if 6 <= h1 <= 21 and 0 <= m1 <= 59:
            hi, hf = time(h1, m1), time(h1 + 1, m1)
            return hi, hf, f"{hi.strftime('%H:%M')} - {hf.strftime('%H:%M')}", True

    if re.search(r'\b(?:EN\s+LA\s+|DE\s+LA\s+|POR\s+LA\s+|JORNADA\s+)?MANANA\b', texto_raw_norm):
        return time(6, 0), time(12, 0), 'Mañana (06:00 - 12:00)', False
    if re.search(r'\bMEDIODIA\b', texto_raw_norm):
        return time(12, 0), time(14, 0), 'Mediodía (12:00 - 14:00)', False
    if re.search(r'\bTARDE\b', texto_raw_norm):
        return time(14, 0), time(18, 0), 'Tarde (14:00 - 18:00)', False
    if re.search(r'\bNOCHE\b|\bNOCTURN', texto_raw_norm):
        return time(18, 0), time(22, 0), 'Noche (18:00 - 22:00)', False

    return None, None, '', False


def _extraer_area_profesor(texto_norm):
    if 'EXACTA' in texto_norm:
        return Profesor.AREA_CIENCIAS_EXACTAS, 'ÁREA CIENCIAS EXACTAS'
    if 'NATURAL' in texto_norm:
        return Profesor.AREA_CIENCIAS_NATURALES, 'ÁREA CIENCIAS NATURALES'
    if 'LENGUAJE' in texto_norm or 'COMUNICATIV' in texto_norm:
        return Profesor.AREA_LENGUAJE, 'ÁREA DE LENGUAJE Y PROCESOS COMUNICATIVOS'
    if 'VALORES' in texto_norm or 'FORMACION PERSONAL' in texto_norm:
        return Profesor.AREA_FORMACION_PERSONAL, 'ÁREA DE FORMACIÓN PERSONAL VALORES Y AUTODESARROLLO'
    if 'HUMANIDAD' in texto_norm or 'SOCIAL' in texto_norm:
        return Profesor.AREA_HUMANIDADES, 'ÁREA DE HUMANIDADES Y CIENCIAS SOCIALES'
    if 'NTIC' in texto_norm:
        return Profesor.AREA_NTIC, 'ÁREA NTIC'
    return '', ''


def _extraer_vinculacion(texto_norm):
    if 'TC PLANTA' in texto_norm or 'TIEMPO COMPLETO PLANTA' in texto_norm:
        return Profesor.VINC_TC_PLANTA, 'TC Planta'
    if 'MT PLANTA' in texto_norm or 'MEDIO TIEMPO PLANTA' in texto_norm:
        return Profesor.VINC_MT_PLANTA, 'MT Planta'
    if 'CATEDRA' in texto_norm:
        return Profesor.VINC_CATEDRA, 'Cátedra'
    if re.search(r'\bTC\b|TIEMPO COMPLETO', texto_norm):
        return Profesor.VINC_TC, 'TC'
    if re.search(r'\bMT\b|MEDIO TIEMPO', texto_norm):
        return Profesor.VINC_MT, 'MT'
    return '', ''


def _extraer_formacion(texto_norm):
    if re.search(r'\bDOCTOR(?:ADO|A|ES)?\b|\bPHD\b', texto_norm):
        return Profesor.FORM_DOCTOR, 'Doctor(a)'
    if re.search(r'\bMAGISTER\b|\bMAESTRIA\b', texto_norm):
        return Profesor.FORM_MAGISTER, 'Magíster'
    if re.search(r'\bESPECIALISTA\b|\bESPECIALIZACION\b', texto_norm):
        return Profesor.FORM_ESPECIALISTA, 'Especialista'
    if re.search(r'\bENFERMERO\b|\bENFERMERA\b', texto_norm):
        return Profesor.FORM_ENFERMERO, 'Enfermero(a) profesional'
    return '', ''


def _extraer_mes(texto_norm):
    for clave, par in MESES_TEXTO.items():
        if re.search(rf'\b{clave}\b', texto_norm):
            return par
    if re.search(r'\bESTE\s+MES\b|\bMES\s+ACTUAL\b', texto_norm):
        m = date.today().month
        return m, MESES_NOMBRES[m]
    if re.search(r'\bPROXIMO\s+MES\b|\bMES\s+SIGUIENTE\b', texto_norm):
        m = (date.today().month % 12) + 1
        return m, MESES_NOMBRES[m]
    return None, ''


def _extraer_malla(texto_norm):
    m = re.search(r'\bMALLA\s+(\d{1,3})\b', texto_norm)
    if m:
        return m.group(1)
    return ''


def _extraer_semestre(texto_norm):
    m = re.search(r'\b(?:SEMESTRE|SEM)\s+(\d{1,2})\b', texto_norm)
    if m:
        val = int(m.group(1))
        if 1 <= val <= 10:
            return val
    for pal, num in SEMESTRES_PALABRA.items():
        if re.search(rf'\b{pal}\s+SEMESTRE\b', texto_norm):
            return num
    return None


def _extraer_filtro_horas(texto_raw_norm):
    """Detecta comparadores numéricos de horas: ('lt', 24), ('lte', 24), ('gt', 20), ('between', (10, 20)), ('eq', 40), ('zero', 0)."""
    m_bet = re.search(r'ENTRE\s+(\d+(?:\.\d+)?)\s+Y\s+(\d+(?:\.\d+)?)\s*(?:HORAS|HORA|H\b)', texto_raw_norm)
    if not m_bet and re.search(r'\b(?:HORAS|CARGA)\b', texto_raw_norm):
        m_bet = re.search(r'(?:HORAS|CARGA)\s+(?:DE\s+)?ENTRE\s+(\d+(?:\.\d+)?)\s+Y\s+(\d+(?:\.\d+)?)', texto_raw_norm)
    if m_bet:
        return 'between', (Decimal(m_bet.group(1)), Decimal(m_bet.group(2)))

    m_lte = re.search(
        r'(?:MENOR(?:ES)?\s+O\s+IGUAL(?:ES)?\s+A|INFERIOR(?:ES)?\s+O\s+IGUAL(?:ES)?\s+A|MAXIMO|COMO\s+MAXIMO|<=)\s*(\d+(?:\.\d+)?)',
        texto_raw_norm,
    )
    if not m_lte:
        m_lte = re.search(r'HASTA\s+(\d+(?:\.\d+)?)\s*(?:HORAS|HORA|H\b)', texto_raw_norm)
    if m_lte:
        return 'lte', Decimal(m_lte.group(1))

    m_lt = re.search(
        r'(?:MENOS\s+DE|MENOR(?:ES)?\s+(?:A|DE|QUE)|INFERIOR(?:ES)?\s+(?:A|DE|QUE)|POR\s+DEBAJO\s+DE|DEBAJO\s+DE|<)\s*(\d+(?:\.\d+)?)',
        texto_raw_norm,
    )
    if m_lt:
        return 'lt', Decimal(m_lt.group(1))

    m_gte = re.search(
        r'(?:MAYOR(?:ES)?\s+O\s+IGUAL(?:ES)?\s+A|MINIMO|AL\s+MENOS|>=)\s*(\d+(?:\.\d+)?)',
        texto_raw_norm,
    )
    if not m_gte:
        m_gte = re.search(r'DESDE\s+(\d+(?:\.\d+)?)\s*(?:HORAS|HORA|H\b)', texto_raw_norm)
    if m_gte:
        return 'gte', Decimal(m_gte.group(1))

    m_gt = re.search(
        r'(?:MAS\s+DE|MAYOR(?:ES)?\s+(?:A|DE|QUE)|SUPERIOR(?:ES)?\s+(?:A|DE|QUE)|POR\s+ENCIMA\s+DE|ENCIMA\s+DE|>)\s*(\d+(?:\.\d+)?)',
        texto_raw_norm,
    )
    if m_gt:
        return 'gt', Decimal(m_gt.group(1))

    if re.search(r'SIN\s+(?:ASIGNACION|ASIGNACIONES|CURSOS|HORAS)|CERO\s+HORAS|\b0\s+HORAS\b', texto_raw_norm):
        return 'zero', Decimal('0')

    m_eq = re.search(r'(?:CON|IGUAL\s+A|TIENEN|TENGAN)\s+(\d+(?:\.\d+)?)\s*(?:HORAS|H\b)', texto_raw_norm)
    if m_eq:
        return 'eq', Decimal(m_eq.group(1))

    return None, None


def _cargar_metricas_profesores(periodo, area='', vinculacion='', formacion=''):
    """Retorna lista de diccionarios con horas aula, otras actividades, total y asignaciones de cada profesor activo."""
    profs_qs = Profesor.objects.filter(activo=True).order_by('nombres')
    if area:
        profs_qs = profs_qs.filter(area=area)
    if vinculacion:
        profs_qs = profs_qs.filter(tipo_vinculacion=vinculacion)
    if formacion:
        profs_qs = profs_qs.filter(nivel_formacion=formacion)

    asigs_qs = Asignacion.objects.filter(activa=True).select_related(
        'materia', 'materia__programa', 'espacio', 'espacio__sede', 'profesor'
    ).prefetch_related('materias_fusionadas__programa')
    if periodo:
        asigs_qs = asigs_qs.filter(periodo=periodo)

    asigs_por_prof = {}
    for a in asigs_qs:
        asigs_por_prof.setdefault(a.profesor_id, []).append(a)

    funcs_qs = FuncionAdicional.objects.all()
    if periodo:
        funcs_qs = funcs_qs.filter(periodo=periodo)
    otras_por_prof = {}
    desc_por_prof = {}
    for f in funcs_qs:
        otras_por_prof[f.profesor_id] = otras_por_prof.get(f.profesor_id, Decimal('0.00')) + f.horas_otras_actividades
        if f.descripcion_actividad:
            desc_por_prof[f.profesor_id] = f.descripcion_actividad

    filas = []
    for p in profs_qs:
        asigs = asigs_por_prof.get(p.pk, [])
        h_clase = sum((a.horas_academicas() for a in asigs), Decimal('0.00')).quantize(Decimal('0.01'))
        h_otras = otras_por_prof.get(p.pk, Decimal('0.00')).quantize(Decimal('0.01'))
        h_total = (h_clase + h_otras).quantize(Decimal('0.01'))
        h_disp_40 = max(Decimal('0.00'), (MAX_HORAS_SEMANALES - h_total).quantize(Decimal('0.01')))
        filas.append({
            'profesor': p,
            'asignaciones': asigs,
            'bloques': len(asigs),
            'horas_clase': h_clase,
            'horas_otras': h_otras,
            'total_horas': h_total,
            'disponible_40': h_disp_40,
            'descripcion_otras': desc_por_prof.get(p.pk, ''),
        })
    return filas


def _buscar_profesor_en_pregunta(texto_norm):
    """Detecta si el usuario preguntó por un profesor específico por nombre, apellido o cédula."""
    tokens_q = set(tokens_nombre(texto_norm))
    if not tokens_q:
        return None

    for m_doc in re.findall(r'\b\d{6,12}\b', texto_norm):
        p = Profesor.objects.filter(identificacion=m_doc).first()
        if p:
            return p

    ruido = {
        'PROFESOR', 'PROFESORES', 'DOCENTE', 'DOCENTES', 'HORARIO', 'HORARIOS', 'HORA', 'HORAS',
        'CURSO', 'CURSOS', 'MATERIA', 'MATERIAS', 'CLASE', 'CLASES', 'AULA', 'AULAS', 'SALON',
        'SALONES', 'LABORATORIO', 'LABORATORIOS', 'ESPACIO', 'ESPACIOS', 'SEDE', 'SEDES',
        'DISPONIBLE', 'DISPONIBLES', 'DISPONIBILIDAD', 'LIBRE', 'LIBRES', 'ASIGNACION', 'ASIGNACIONES',
        'ASIGNADAS', 'ASIGNADO', 'ASIGNAR', 'ASIGNARLE', 'ASIGNARLES', 'CUANTAS', 'CUANTOS', 'TIENE',
        'TIENEN', 'MOSTRAR', 'MUESTRA', 'MUESTRAME', 'LISTADO', 'LISTA', 'DIME', 'VER', 'BUSCAR',
        'BUSCO', 'NECESITO', 'QUE', 'QUIEN', 'QUIENES', 'CUAL', 'CUALES', 'CUANDO', 'DONDE', 'PARA',
        'CON', 'SIN', 'POR', 'NUEVO', 'CONTRATAR', 'INFERIOR', 'INFERIORES', 'MENOR', 'MENORES',
        'MENOS', 'MAYOR', 'MAYORES', 'MAS', 'SUPERIOR', 'SUPERIORES', 'PERIODO', 'PERIODOS',
        'CIENCIAS', 'EXACTAS', 'NATURALES', 'HUMANIDADES', 'LENGUAJE', 'VALORES', 'NTIC',
        'CALCULO', 'FISICA', 'ESTADISTICA', 'ALGEBRA', 'LOGICA', 'BIOFISICA', 'BIOESTADISTICA',
        'MATEMATICAS', 'MATEMATICO', 'PENSAMIENTO', 'PROGRAMACION', 'BIOLOGIA', 'QUIMICA',
        'INTEGRAL', 'DIFERENCIAL', 'LINEAL', 'GENERAL', 'BASICA', 'BASICAS', 'APLICADA',
        'INGENIERIA', 'SISTEMAS', 'INDUSTRIAL', 'MEDICINA', 'PSICOLOGIA', 'DERECHO', 'ENFERMERIA',
        'FISIOTERAPIA', 'ADMINISTRACION', 'EMPRESAS', 'CONTADURIA', 'PUBLICA', 'COMERCIO',
        'NEGOCIOS', 'INTERNACIONALES', 'MARKETING', 'DIGITALES', 'MULTIMEDIA', 'BIOMEDICA',
        'MICROBIOLOGIA', 'INSTRUMENTACION', 'QUIRURGICA', 'TRABAJO', 'SOCIAL', 'DATOS',
        'INTELIGENCIA', 'ARTIFICIAL', 'CODIGO', 'CODIGOS',
        'TOTAL', 'OTRAS', 'ACTIVIDADES', 'FUNCIONES', 'ADICIONALES', 'PROYECTADOS',
        'ESTUDIANTES', 'CRUCES', 'CRUCE', 'RESUMEN', 'SISTEMA', 'DATOS', 'MALLA', 'SEMESTRE',
        'PROGRAMA', 'PROGRAMAS', 'REPORTE', 'REPORTES', 'EXCEL', 'PDF', 'DESCARGAR', 'DESCARGA',
        'CUMPLEANOS', 'CUMPLE', 'ANOS', 'ESPECIALIDAD', 'DOCTORADO', 'MAESTRIA', 'MAGISTER',
        'ESPECIALISTA', 'VINCULACION', 'CATEDRA', 'PLANTA', 'TIEMPO', 'COMPLETO', 'MEDIO',
        'LUNES', 'MARTES', 'MIERCOLES', 'JUEVES', 'VIERNES', 'SABADO', 'DOMINGO', 'HOY',
        'MANANA', 'MEDIODIA', 'TARDE', 'NOCHE', 'ENERO', 'FEBRERO', 'MARZO', 'ABRIL', 'MAYO',
        'JUNIO', 'JULIO', 'AGOSTO', 'SEPTIEMBRE', 'OCTUBRE', 'NOVIEMBRE', 'DICIEMBRE',
        'TODOS', 'TODAS', 'ACTUAL', 'ACTUALMENTE', 'MOMENTO', 'HASTA', 'CANTIDAD', 'CARGA',
        'HORARIA', 'PUEDE', 'PUEDEN', 'PUEDO', 'DICTAR', 'DICTA', 'DAR', 'ORIENTAR', 'ORIENTA',
    }
    tokens_utiles = tokens_q - ruido
    if not tokens_utiles:
        return None

    es_plural = bool(re.search(r'\b(PROFESORES|DOCENTES)\b', texto_norm))
    mejor = None
    mejor_hits = 0
    empate = False
    for p in Profesor.objects.all():
        ptoks = set(tokens_nombre(p.nombres))
        hits = len(tokens_utiles & ptoks)
        if hits == 0:
            continue
        if hits >= 2 or (hits == 1 and not es_plural and any(len(t) >= 5 for t in (tokens_utiles & ptoks))):
            if hits > mejor_hits:
                mejor = p
                mejor_hits = hits
                empate = False
            elif hits == mejor_hits:
                empate = True

    if mejor and (mejor_hits >= 2 or not empate):
        return mejor
    return None


def _buscar_espacio_en_pregunta(texto_norm):
    """Detecta si el usuario preguntó por un aula o laboratorio específico (ej. 'Aula 101', 'Salón 101', 'Lab Química')."""
    espacios = list(EspacioFisico.objects.select_related('sede').filter(activo=True))
    mejor = None
    mejor_len = 0
    for e in espacios:
        e_norm = normalizar_nombre(e.nombre)
        if len(e_norm) >= 4 and re.search(rf'\b{re.escape(e_norm)}\b', texto_norm):
            if len(e_norm) > mejor_len:
                mejor = e
                mejor_len = len(e_norm)
    if mejor:
        return mejor

    # Permitir sinónimos "SALON 101" -> "AULA 101" o "LABORATORIO QUIMICA" -> "LAB QUIMICA"
    if re.search(r'\b(AULA|SALON|LABORATORIO|LAB|ESPACIO)\b', texto_norm):
        m_num = re.search(r'\b(?:AULA|SALON|LABORATORIO|LAB|ESPACIO)\s+([A-Z0-9]{2,10})\b', texto_norm)
        if m_num:
            cod = m_num.group(1)
            for e in espacios:
                e_norm = normalizar_nombre(e.nombre)
                if re.search(rf'\b{re.escape(cod)}\b', e_norm):
                    return e
    return None


def _buscar_programa_en_pregunta(texto_norm):
    """Detecta si el usuario mencionó un programa académico específico (ej. 'Ingeniería de Sistemas', 'Medicina', 'ISI')."""
    q_toks = set(tokens_nombre(texto_norm))
    stop_prog = {
        'INGENIERIA', 'CIENCIAS', 'PROGRAMA', 'PROGRAMAS', 'CURSO', 'CURSOS',
        'CODIGO', 'CODIGOS', 'MALLA', 'SEMESTRE', 'BASICAS', 'TODOS', 'TODAS',
    }
    mejor = None
    mejor_score = (0, 0, 0)
    for prog in Programa.objects.filter(activo=True):
        p_norm = normalizar_nombre(prog.nombre)
        if not p_norm:
            continue
        p_cod = normalizar_nombre(prog.codigo)

        # 1. Coincidencia exacta por nombre completo del programa
        if re.search(rf'\b{re.escape(p_norm)}\b', texto_norm):
            sc = (3, len(p_norm), -len(tokens_nombre(prog.nombre)))
            if sc > mejor_score:
                mejor = prog
                mejor_score = sc
            continue

        # 2. Coincidencia exacta por código de programa (>= 3 caracteres)
        if len(p_cod) >= 3 and re.search(rf'\b{re.escape(p_cod)}\b', texto_norm):
            sc = (2, len(p_cod), -len(tokens_nombre(prog.nombre)))
            if sc > mejor_score:
                mejor = prog
                mejor_score = sc
            continue

        # 3. Coincidencia por tokens distintivos del programa
        p_toks = [t for t in tokens_nombre(prog.nombre) if len(t) >= 4 and t not in stop_prog]
        if not p_toks:
            continue
        hits = sum(1 for t in p_toks if t in q_toks)
        if hits == len(p_toks):
            sc = (2, hits, -len(p_toks))
            if sc > mejor_score:
                mejor = prog
                mejor_score = sc
        elif hits >= 1 and (
            (hits / len(p_toks)) >= 0.5
            or any(len(t) >= 7 for t in p_toks if t in q_toks)
        ):
            # Ej. "Ingeniería de Datos", "Comercio", "Marketing", "Instrumentación", "Administración"
            if hits >= 2 or any(len(t) >= 6 for t in p_toks if t in q_toks):
                sc = (1, hits, -len(p_toks))
                if sc > mejor_score:
                    mejor = prog
                    mejor_score = sc
    return mejor


def _buscar_cursos_en_pregunta(texto_norm, programa_filtrar=None):
    """Busca cursos mencionados por código o nombre dentro de la pregunta."""
    base_qs = Materia.objects.select_related('programa').filter(activo=True)
    if programa_filtrar is not None:
        base_qs = base_qs.filter(programa=programa_filtrar)

    cods_encontrados = []
    for tok in re.findall(r'\b[A-Z]{0,4}\d{3,6}\b', texto_norm):
        if re.match(r'^20\d{2}$', tok):
            continue
        ms = list(base_qs.filter(codigo__iexact=tok))
        if not ms and programa_filtrar is not None:
            ms = list(Materia.objects.select_related('programa').filter(activo=True, codigo__iexact=tok))
        cods_encontrados.extend(ms)
    if cods_encontrados:
        # Eliminar duplicados manteniendo orden
        vistos = set()
        unicos = []
        for m in cods_encontrados:
            if m.pk not in vistos:
                vistos.add(m.pk)
                unicos.append(m)
        return unicos

    ruido = {
        'PROFESOR', 'PROFESORES', 'DOCENTE', 'DOCENTES', 'HORARIO', 'HORARIOS', 'HORA', 'HORAS',
        'CURSO', 'CURSOS', 'MATERIA', 'MATERIAS', 'CLASE', 'CLASES', 'CODIGO', 'CODIGOS',
        'DISPONIBLE', 'DISPONIBLES', 'DISPONIBILIDAD', 'PUEDE', 'PUEDEN', 'PUEDO', 'PUEDA',
        'PUEDAN', 'DAR', 'DICTAR', 'DICTA', 'ORIENTA', 'ORIENTAN', 'ORIENTAR', 'IMPARTIR',
        'CUBRIR', 'TOMAR', 'ASUMIR', 'RECIBIR', 'ASIGNAR', 'ASIGNARLE', 'ASIGNARLES', 'ASIGNADO',
        'ASIGNADA', 'ASIGNADOS', 'ASIGNADAS', 'ASIGNACION', 'ASIGNACIONES', 'QUE', 'QUIEN',
        'QUIENES', 'CUAL', 'CUALES', 'TIENE', 'TIENEN', 'ESTA', 'ESTAN', 'PARA', 'CON', 'SIN',
        'POR', 'LUNES', 'MARTES', 'MIERCOLES', 'JUEVES', 'VIERNES', 'SABADO', 'DOMINGO', 'HOY',
        'MANANA', 'MEDIODIA', 'TARDE', 'NOCHE', 'AULA', 'AULAS', 'SALON', 'SALONES', 'ESPACIO',
        'ESPACIOS', 'PERIODO', 'PROGRAMA', 'PROGRAMAS', 'MALLA', 'SEMESTRE', 'MUESTRA',
        'MUESTRAME', 'MOSTRAR', 'LISTA', 'LISTADO', 'QUIERO', 'SABER', 'VER', 'BUSCO', 'BUSCAR',
        'NECESITO', 'HASTA', 'MOMENTO', 'CANTIDAD', 'LIBRE', 'LIBRES', 'FRANJA', 'SEMANA',
        'CUPO', 'ACTUAL', 'ACTUALMENTE', 'MENOS', 'MENOR', 'MENORES', 'INFERIOR', 'INFERIORES',
        'MAYOR', 'MAYORES', 'SUPERIOR', 'SUPERIORES', 'EXACTAS', 'NATURALES', 'CIENCIAS',
        'TODOS', 'TODAS', 'REPORTE', 'REPORTES', 'EXCEL', 'DESCARGAR', 'FUNCIONES', 'ADICIONALES',
        'ACTIVIDADES', 'OTRAS', 'CUMPLEANOS', 'INGENIERIA',
    }
    if programa_filtrar is not None:
        ruido = ruido | set(tokens_nombre(programa_filtrar.nombre)) | {normalizar_nombre(programa_filtrar.codigo)}

    q_toks = [t for t in tokens_nombre(texto_norm) if t not in ruido and len(t) >= 4]
    if not q_toks:
        return []

    matches = []
    for m in base_qs.order_by('programa__nombre', 'tipo_malla', 'codigo', 'nombre'):
        m_norm = normalizar_nombre(m.nombre)
        m_toks = set(tokens_nombre(m.nombre))
        exact_hits = sum(1 for t in q_toks if t in m_toks)
        sub_hits = sum(1 for t in q_toks if t in m_norm)
        if exact_hits > 0 or sub_hits > 0:
            matches.append((exact_hits, sub_hits, -len(m_toks), m))
    if not matches:
        return []
    best_key = max((e, s) for e, s, _, _ in matches)
    matches.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    return [m for e, s, _, m in matches if (e, s) == best_key]


def _ordenar_asignaciones_crono(asigs):
    return sorted(
        asigs,
        key=lambda a: (DIA_ORDEN_MAP.get(a.dia_semana, 99), a.hora_inicio, a.profesor.nombres),
    )


def responder_pregunta_chat(pregunta_raw, periodo_ui='', usuario=None):
    """
    Procesa una pregunta en lenguaje natural para JARVIS CBSH y retorna un dict estructurado:
      {
        'titulo': '...',
        'respuesta': 'Texto resumen',
        'periodo': '2027-1' o 'Todos',
        'columnas': [...],
        'filas': [[...], ...],
        'enlaces': [{'texto': '...', 'url': '...'}],
        'nota': '...',
      }
    """
    pregunta = (pregunta_raw or '').strip()
    periodo_activo = ConfiguracionSistema.get_periodo_activo()
    periodo_base = periodo_ui if periodo_ui is not None else periodo_activo
    puede_asignar = bool(getattr(usuario, 'puede_asignar', True)) if usuario is not None else True
    puede_editar_func = bool(getattr(usuario, 'puede_editar_funciones_adicionales', True)) if usuario is not None else True

    if not pregunta:
        return {
            'titulo': 'JARVIS CBSH',
            'respuesta': 'Escribe o dicta una pregunta sobre horarios, profesores disponibles, horas asignadas, aulas, cursos, programas, cumpleaños o cruces.',
            'periodo': periodo_base or 'Todos',
            'columnas': [],
            'filas': [],
            'enlaces': [],
            'nota': '',
        }

    q_raw_norm = _normalizar_consulta(pregunta)
    q_norm = normalizar_nombre(pregunta)
    periodo = _extraer_periodo(q_raw_norm, periodo_base)
    periodo_lbl = periodo or 'Todos los periodos'
    h_ini, h_fin, horario_lbl, tiene_hora_num = _extraer_rango_horario(q_raw_norm)
    dia_key, dia_lbl = _extraer_dia(q_norm, tiene_hora_numerica=tiene_hora_num)
    area_cod, area_lbl = _extraer_area_profesor(q_norm)
    vinc_cod, vinc_lbl = _extraer_vinculacion(q_norm)
    form_cod, form_lbl = _extraer_formacion(q_norm)
    mes_num, mes_lbl = _extraer_mes(q_norm)
    malla_num = _extraer_malla(q_norm)
    semestre_num = _extraer_semestre(q_norm)
    op_horas, val_horas = _extraer_filtro_horas(q_raw_norm)

    # Intenciones clave
    es_por_asignar_espacio = bool(
        re.search(r'SIN\s+(?:AULA|SALON|ESPACIO)|POR\s+ASIGNAR|ASIGNAR\s+(?:UN\s+|EL\s+)?(?:AULA|SALON|ESPACIO)', q_norm)
    )
    menciona_profesor = bool(re.search(r'\b(PROFESOR|PROFESORES|DOCENTE|DOCENTES)\b', q_norm))
    habla_de_espacios = bool(re.search(r'\b(AULA|AULAS|SALON|SALONES|LABORATORIO|LABORATORIOS|LAB|LABS|ESPACIO|ESPACIOS)\b', q_norm))
    pide_horarios = bool(
        re.search(
            r'\b(HORARIO|HORARIOS|CLASE|CLASES|ASIGNACION|ASIGNACIONES|PROGRAMACION)\b|'
            r'\bQUIEN(?:ES)?\s+(?:DICTA|DICTAN|DA|DAN|ORIENTA|ORIENTAN|TIENE\s+CLASE|TIENEN\s+CLASE)\b',
            q_norm,
        )
    )
    pide_profesores_asignar = (not es_por_asignar_espacio) and bool(
        re.search(
            r'(?:'
            r'SE\s+LES?\s+PUED[AE]\s+ASIGNAR|'
            r'SE\s+PUED[AE]\s+ASIGNAR|'
            r'PUED[AEO]N?\s+(?:DAR|DICTAR|ORIENTAR|ASUMIR|ASIGNAR|ASIGNARLE|ASIGNARLES|IMPARTIR|CUBRIR|TOMAR|RECIBIR)|'
            r'\bASIGNAR(?:LE|LES)\b|'
            r'(?:PARA|A\s+QUIEN(?:ES)?|A\s+QUE\s+(?:PROFESOR(?:ES)?|DOCENTE(?:S)?))\s+(?:SE\s+LES?\s+PUED[AE]\s+|LE\s+PUED[EO]\s+|LES\s+PUED[EO]\s+|PUED[EO]\s+)?ASIGNAR|'
            r'ASIGNAR\s+(?:UN\s+|EL\s+|LA\s+|ESTE\s+)?(?:CURSO|CLASE|MATERIA|BLOQUE)\b|'
            r'DISPONIBILIDAD\s+(?:DE\s+(?:PROFESOR|DOCENTE)|PARA\s+(?:DAR|DICTAR|ORIENTAR|ASIGNAR|IMPARTIR|CUBRIR|UN\s+CURSO|EL\s+CURSO))|'
            r'(?:PROFESOR(?:ES)?|DOCENTE(?:S)?)\s+(?:CON\s+DISPONIBILIDAD|DISPONIBLE(?:S)?|LIBRE(?:S)?|SIN\s+CLASE|PARA\s+(?:DAR|DICTAR|ORIENTAR|ASIGNAR|IMPARTIR|CUBRIR|UN\s+CURSO|EL\s+CURSO))|'
            r'(?:QUIEN|QUIENES)\s+(?:PUEDE|PUEDEN|ESTA|ESTAN|TIENE|TIENEN)\s+(?:DISPONIB|LIBRE|DAR|DICTAR|ORIENTAR|ASIGNAR|ASUMIR|CUBRIR|IMPARTIR|TOMAR)|'
            r'(?:BUSCO|NECESITO|SUGIERE|RECOMIENDA)\s+(?:UN\s+|UNA\s+)?(?:PROFESOR|DOCENTE)'
            r')',
            q_norm,
        )
    )

    # Entidades específicas mencionadas
    prof_encontrado = _buscar_profesor_en_pregunta(q_norm)
    espacio_encontrado = _buscar_espacio_en_pregunta(q_norm)
    programa_encontrado = _buscar_programa_en_pregunta(q_norm)

    # =========================================================================
    # 0. GENERAR INFORME EJECUTIVO EN PDF (PLANTILLA INSTITUCIONAL)
    # =========================================================================
    pide_informe_pdf = bool(
        re.search(
            r'\b(INFORME|INFORMES)\b|'
            r'(?:CREA|CREAR|GENERA|GENERAR|ELABORA|ELABORAR|HAZ|HAZME|HACER|PREPARA|PREPARAR|REDACTA|REDACTAR|ARMA|ARMAR|DESCARGA|DESCARGAR)\s+'
            r'(?:UN\s+|EL\s+)?(?:INFORME|DOCUMENTO\s+EJECUTIVO|REPORTE\s+EJECUTIVO)',
            q_norm,
        )
    )
    if pide_informe_pdf:
        from urllib.parse import urlencode
        from .informe_pdf import construir_contexto_informe

        coord_inf = ''
        if re.search(r'\bEXACTAS\b', q_norm):
            coord_inf = Asignacion.AREA_EXACTAS
        elif re.search(r'\bNATURALES\b', q_norm):
            coord_inf = Asignacion.AREA_NATURALES
        elif re.search(r'\bLABORATORIOS?\b', q_norm) and not re.search(r'\bAULAS?\s+Y\s+LABORATORIOS?\b', q_norm):
            coord_inf = Asignacion.AREA_LABORATORIOS

        ctx_inf = construir_contexto_informe(
            periodo=periodo,
            coordinacion=coord_inf,
            programa_id=programa_encontrado.pk if programa_encontrado else None,
        )
        qs_params = {}
        if periodo:
            qs_params['periodo'] = periodo
        if coord_inf:
            qs_params['coordinacion'] = coord_inf
        if programa_encontrado:
            qs_params['programa'] = str(programa_encontrado.pk)
        pdf_url = reverse('dashboard:informe_pdf') + (f'?{urlencode(qs_params)}' if qs_params else '')

        filas_inf = [
            ['Alcance del informe', ctx_inf['alcance_txt']],
            ['Bloques asignados', f"{ctx_inf['total_bloques']} ({ctx_inf['total_cursos_asig']} cursos · {ctx_inf['total_programas_asig']} programas)"],
            ['Profesores con carga', f"{ctx_inf['total_profs_con_carga']} de {ctx_inf['total_profesores_cat']} activos ({ctx_inf['total_menor_24']} con < 24 h aula)"],
            ['Horas Aula / Otras Act.', f"{_fmt_dec(ctx_inf['total_horas_aula'])} h aula · {_fmt_dec(ctx_inf['total_horas_otras'])} h otras · Total: {_fmt_dec(ctx_inf['total_horas_global'])} h"],
            ['Cursos fusionados', f"{ctx_inf['total_fusionadas']} bloque(s) fusionado(s)"],
            ['Estudiantes proyectados', str(ctx_inf['total_estudiantes'])],
            ['Espacios físicos', f"{ctx_inf['asig_aulas']} aulas · {ctx_inf['asig_labs']} labs · {ctx_inf['asig_sin_salon']} sin salón"],
            ['Cruces de horario activos', str(ctx_inf['total_cruces'])],
        ]
        secciones_txt = (
            'Incluye plantilla institucional completa de Universidad Simón Bolívar (encabezado con escudo, numeración Página X de Y, '
            '8 secciones ejecutivas, 6 tablas consolidadas, 5 gráficas vectoriales, conclusiones, recomendaciones y bloque de firma).'
        )
        return {
            'titulo': f"Informe Ejecutivo PDF Listo — {ctx_inf['periodo_lbl']}",
            'respuesta': (
                f"He preparado el Informe de Asignación Académica ({ctx_inf['alcance_txt']}) "
                f"con los datos en tiempo real del periodo {ctx_inf['periodo_lbl']}. "
                f"Haz clic en el botón de abajo para descargarlo en formato PDF."
            ),
            'periodo': ctx_inf['periodo_lbl'],
            'columnas': ['Indicador del Informe', 'Resultado'],
            'filas': filas_inf,
            'enlaces': [
                {'texto': 'Descargar Informe Ejecutivo PDF', 'url': pdf_url, 'estilo': 'pdf'},
                {'texto': 'Ver Dashboard Analítico', 'url': reverse('dashboard:index')},
            ],
            'nota': secciones_txt + ' También puedes pedirlo filtrado, ej: "Crear informe de Ciencias Exactas" o "Crear informe de Ingeniería de Sistemas".',
        }

    # =========================================================================
    # 1. CRUCES DE HORARIO
    # =========================================================================
    if re.search(r'\bCRUCE|CRUCES|SOLAPAM|CONFLICTO', q_norm):
        qs = Asignacion.objects.filter(activa=True).select_related('profesor', 'materia', 'espacio', 'espacio__sede')
        if periodo:
            qs = qs.filter(periodo=periodo)
        cruces, _ = detectar_cruces_en_lista(list(qs))
        if not cruces:
            return {
                'titulo': f'Control de Cruces ({periodo_lbl})',
                'respuesta': f'¡Excelente! No existen cruces de horario (ni de profesor ni de espacio físico) en {periodo_lbl}.',
                'periodo': periodo_lbl,
                'columnas': [],
                'filas': [],
                'enlaces': (
                    [{'texto': 'Ir a Asignaciones', 'url': reverse('asignaciones:lista')}]
                    if puede_asignar else [{'texto': 'Ver Horarios', 'url': reverse('asignaciones:horario_docentes')}]
                ),
                'nota': '',
            }
        filas = []
        for c in cruces[:30]:
            if c['tipo'] == 'profesor':
                filas.append(['Profesor', c['profesor'], c['dia'], f"{c['materia1']} ({c['horario1']})", f"{c['materia2']} ({c['horario2']})"])
            elif c['tipo'] == 'curso':
                filas.append(['Curso', f"{c['curso']} (Grp {c['grupo']})", c['dia'], f"{c['profesor1']} ({c['horario1']})", f"{c['profesor2']} ({c['horario2']})"])
            else:
                filas.append(['Espacio', c['espacio'], c['dia'], f"{c['materia1']} ({c['horario1']})", f"{c['materia2']} ({c['horario2']})"])
        return {
            'titulo': f'Cruces Detectados ({len(cruces)}) — {periodo_lbl}',
            'respuesta': f'Se detectaron {len(cruces)} cruce(s) activo(s) en {periodo_lbl}:',
            'periodo': periodo_lbl,
            'columnas': ['Tipo', 'Afectado', 'Día', 'Bloque 1', 'Bloque 2'],
            'filas': filas,
            'enlaces': (
                [{'texto': 'Revisar en Asignaciones', 'url': reverse('asignaciones:lista')}]
                if puede_asignar else [{'texto': 'Ver Reportes', 'url': reverse('reportes:panel')}]
            ),
            'nota': '',
        }

    # =========================================================================
    # 2. CLASES SIN AULA / POR ASIGNAR
    # =========================================================================
    if (
        re.search(r'SIN\s+(?:AULA|SALON|ESPACIO)|POR\s+ASIGNAR|PENDIENTE(?:S)?\s+(?:DE\s+)?(?:AULA|SALON)', q_norm)
        and not pide_profesores_asignar
    ):
        qs = Asignacion.objects.filter(activa=True, espacio__isnull=True).select_related('profesor', 'materia')
        if periodo:
            qs = qs.filter(periodo=periodo)
        if dia_key:
            qs = qs.filter(dia_semana=dia_key)
        asigs = _ordenar_asignaciones_crono(list(qs))
        filas = [
            [
                {'texto': a.profesor.nombres, 'url': reverse('asignaciones:horario_docente_detalle', args=[a.profesor_id])},
                f"{a.materia.codigo} - {a.materia.nombre}",
                a.grupo or '-',
                a.horario_display(),
                (
                    {'texto': 'Asignar salón', 'url': reverse('asignaciones:editar', args=[a.pk])}
                    if puede_asignar else 'Pendiente'
                ),
            ]
            for a in asigs[:40]
        ]
        enlaces_sin_salon = (
            [{'texto': 'Ver todos en Asignaciones', 'url': f"{reverse('asignaciones:lista')}?tipo_espacio=por_asignar&periodo={periodo}"}]
            if puede_asignar else [{'texto': 'Ver en Reportes', 'url': reverse('reportes:panel')}]
        )
        return {
            'titulo': f'Bloques sin Salón (Por asignar) — {periodo_lbl}',
            'respuesta': f'Hay {len(asigs)} bloque(s) de clase pendientes por asignar salón en {periodo_lbl}.',
            'periodo': periodo_lbl,
            'columnas': ['Profesor', 'Curso', 'Grupo', 'Horario', 'Acción'],
            'filas': filas,
            'enlaces': enlaces_sin_salon,
            'nota': 'Mostrando hasta 40 bloques.' if len(asigs) > 40 else '',
        }

    # =========================================================================
    # 3. PROFESORES POR CONTRATAR (PROVISIONALES)
    # =========================================================================
    if re.search(r'POR\s+CONTRATAR|PROVISIONAL|PROFESOR\s+NUEVO', q_norm):
        provs = Profesor.objects.filter(es_por_contratar=True).order_by('nombres')
        metricas = {m['profesor'].pk: m for m in _cargar_metricas_profesores(periodo)}
        filas = []
        for p in provs:
            m = metricas.get(p.pk)
            filas.append([
                p.nombres,
                p.identificacion,
                p.get_area_display(),
                f"{_fmt_dec(m['horas_clase'])} h" if m else '0 h',
                f"{_fmt_dec(m['total_horas'])} / 40 h" if m else '0 / 40 h',
                {'texto': 'Editar / Reemplazar', 'url': reverse('profesores:editar', args=[p.pk])},
            ])
        return {
            'titulo': f'Profesores Provisionales (Por contratar) — {periodo_lbl}',
            'respuesta': f'Se encontraron {len(filas)} profesor(es) provisional(es) por contratar.',
            'periodo': periodo_lbl,
            'columnas': ['Nombre provisional', 'ID Temp.', 'Área', 'Horas Clase', 'Total / 40 h', 'Acción'],
            'filas': filas,
            'enlaces': [{'texto': 'Ir a Profesores', 'url': f"{reverse('profesores:lista')}?provisionales=1"}],
            'nota': '',
        }

    # =========================================================================
    # 4. CONSULTA POR UN PROFESOR ESPECÍFICO (HORARIO, HORAS, DISPONIBILIDAD, DATOS)
    # =========================================================================
    if prof_encontrado and not re.search(r'\b(PROFESORES|DOCENTES)\b', q_norm):
        metricas = _cargar_metricas_profesores(periodo)
        info = next((m for m in metricas if m['profesor'].pk == prof_encontrado.pk), None)
        asigs_all = _ordenar_asignaciones_crono(info['asignaciones'] if info else [])

        # Si consultó por un día/franja puntual, verificar disponibilidad o filtrar el horario
        consulta_disp_prof = bool(re.search(r'DISPONIBIL|DISPONIBLE|LIBRE|PUEDE\s+(?:DAR|DICTAR|ORIENTAR|ASIGNAR)', q_norm))
        mensaje_disp = ''
        asigs_mostrar = asigs_all
        if dia_key and h_ini and h_fin:
            cruces_franja = [
                a for a in asigs_all
                if a.dia_semana == dia_key and a.hora_inicio < h_fin and a.hora_fin > h_ini
            ]
            if consulta_disp_prof and prof_encontrado.nivel_formacion == Profesor.FORM_DOCTOR and toca_franja_noche(h_ini, h_fin):
                mensaje_disp = (
                    f"NO está disponible en la jornada Noche ({horario_lbl}): "
                    f"el profesor tiene título de Doctor(a) y no está permitido asignarle cursos en la noche.\n"
                )
            elif cruces_franja:
                c0 = cruces_franja[0]
                mensaje_disp = (
                    f"NO está disponible el {dia_lbl} ({horario_lbl}): tiene clase de "
                    f"{c0.materia.codigo} - {c0.materia.nombre} ({c0.horario_display()}).\n"
                )
            else:
                mensaje_disp = f"SÍ está disponible el {dia_lbl} ({horario_lbl}).\n"
            if not consulta_disp_prof:
                asigs_mostrar = cruces_franja
        elif dia_key:
            asigs_dia = [a for a in asigs_all if a.dia_semana == dia_key]
            if consulta_disp_prof:
                if asigs_dia:
                    mensaje_disp = f"El {dia_lbl} tiene {len(asigs_dia)} bloque(s) asignado(s).\n"
                else:
                    mensaje_disp = f"SÍ está totalmente libre el {dia_lbl} (0 clases).\n"
            asigs_mostrar = asigs_dia

        filas = [
            [
                a.horario_display(),
                f"{a.materia.codigo} - {a.materia.nombre}",
                a.grupo or '-',
                a.materia.programa.nombre if a.materia.programa else '-',
                a.espacio_display,
                f"{_fmt_dec(a.horas_academicas())} h",
            ]
            for a in asigs_mostrar
        ]
        hc = _fmt_dec(info['horas_clase']) if info else '0'
        ho = _fmt_dec(info['horas_otras']) if info else '0'
        ht = _fmt_dec(info['total_horas']) if info else '0'
        hd = _fmt_dec(info['disponible_40']) if info else '40'
        cumple_txt = prof_encontrado.fecha_cumpleanos.strftime('%d/%m/%Y') if prof_encontrado.fecha_cumpleanos else 'No registrada'
        esp_txt = prof_encontrado.especialidad or 'Sin especialidad registrada'
        contacto = ' · '.join(x for x in [prof_encontrado.documento_completo, prof_encontrado.correo, prof_encontrado.telefono] if x)
        nota_otras = f"Otras actividades: {info['descripcion_otras'].replace(chr(10), ' | ')}" if (info and info['descripcion_otras']) else ''

        return {
            'titulo': f'{prof_encontrado.nombres} — {periodo_lbl}',
            'respuesta': (
                f"{mensaje_disp}"
                f"{contacto}\n"
                f"Área: {prof_encontrado.get_area_display()} | Vinculación: {prof_encontrado.get_tipo_vinculacion_display()} | Especialidad: {esp_txt} | Cumpleaños: {cumple_txt}\n"
                f"Carga ({periodo_lbl}): {hc} h clase + {ho} h otras actividades = {ht} / 40 h (Disponible: {hd} h)."
            ),
            'periodo': periodo_lbl,
            'columnas': ['Horario', 'Curso', 'Grupo', 'Programa', 'Salón', 'Horas'],
            'filas': filas,
            'enlaces': [
                {'texto': 'Ver Horario Semanal', 'url': f"{reverse('asignaciones:horario_docente_detalle', args=[prof_encontrado.pk])}?periodo={periodo}"},
                (
                    {'texto': 'Funciones Adicionales', 'url': f"{reverse('funciones_adicionales:gestionar_profesor', args=[prof_encontrado.pk])}?periodo={periodo}"}
                    if puede_editar_func else
                    {'texto': 'Reporte Funciones Adic.', 'url': f"{reverse('funciones_adicionales:reporte_profesor', args=[prof_encontrado.pk])}?periodo={periodo}"}
                ),
            ],
            'nota': nota_otras,
        }

    # =========================================================================
    # 5. CONSULTA POR UN AULA O LABORATORIO ESPECÍFICO (HORARIO O DISPONIBILIDAD)
    # =========================================================================
    if espacio_encontrado and not pide_profesores_asignar:
        qs_esp = Asignacion.objects.filter(activa=True, espacio=espacio_encontrado).select_related(
            'profesor', 'materia', 'materia__programa'
        )
        if periodo:
            qs_esp = qs_esp.filter(periodo=periodo)
        asigs_esp = _ordenar_asignaciones_crono(list(qs_esp))

        mensaje_esp = ''
        asigs_mostrar = asigs_esp
        if dia_key and h_ini and h_fin:
            occ = [a for a in asigs_esp if a.dia_semana == dia_key and a.hora_inicio < h_fin and a.hora_fin > h_ini]
            if occ:
                c0 = occ[0]
                mensaje_esp = f"NO está disponible el {dia_lbl} ({horario_lbl}): ocupado por {c0.materia.nombre} ({c0.profesor.nombres}).\n"
            else:
                mensaje_esp = f"SÍ está disponible el {dia_lbl} ({horario_lbl}).\n"
            asigs_mostrar = occ if occ else asigs_esp
        elif dia_key:
            asigs_mostrar = [a for a in asigs_esp if a.dia_semana == dia_key]

        filas = [
            [
                a.horario_display(),
                f"{a.materia.codigo} - {a.materia.nombre}",
                a.grupo or '-',
                {'texto': a.profesor.nombres, 'url': reverse('asignaciones:horario_docente_detalle', args=[a.profesor_id])},
                a.materia.programa.nombre if a.materia.programa else '-',
                f"{_fmt_dec(a.horas_academicas())} h",
            ]
            for a in asigs_mostrar[:50]
        ]
        return {
            'titulo': f'Horario de {espacio_encontrado.nombre} ({espacio_encontrado.sede.nombre}) — {periodo_lbl}',
            'respuesta': (
                f"{mensaje_esp}"
                f"{espacio_encontrado.get_tipo_display()} · Capacidad: {espacio_encontrado.capacidad} personas · "
                f"{len(asigs_mostrar)} bloque(s) programado(s) en {periodo_lbl}."
            ),
            'periodo': periodo_lbl,
            'columnas': ['Horario', 'Curso', 'Grupo', 'Profesor', 'Programa', 'Horas'],
            'filas': filas,
            'enlaces': [
                {'texto': f'Abrir Matriz de {espacio_encontrado.nombre}', 'url': f"{reverse('asignaciones:horario_espacio_detalle', args=[espacio_encontrado.pk])}?periodo={periodo}"},
            ],
            'nota': '',
        }

    # =========================================================================
    # 6. DISPONIBILIDAD DE PROFESORES (PARA ASIGNAR UN CURSO O EN UN HORARIO)
    # =========================================================================
    pide_disp_espacio = habla_de_espacios and not re.search(r'\bHORAS\s+AULA\b', q_norm) and not pide_profesores_asignar and not menciona_profesor
    if (
        pide_profesores_asignar
        or (
            not pide_disp_espacio
            and re.search(r'DISPONIBIL|DISPONIBLE|LIBRE(?:S)?|QUIEN(?:ES)?\s+PUEDE|CUPO', q_norm)
        )
    ):
        metricas = _cargar_metricas_profesores(periodo, area=area_cod, vinculacion=vinc_cod, formacion=form_cod)
        cursos_rel = _buscar_cursos_en_pregunta(q_norm)

        m_req = re.search(r'(?:CURSO|CLASE|MATERIA|BLOQUE)\s+DE\s+(\d+(?:\.\d+)?)\s*(?:HORAS|HORA|H\b)', q_raw_norm)
        if not m_req:
            m_req = re.search(r'(?:REQUIERE|MINIMO|AL\s+MENOS)\s+(\d+(?:\.\d+)?)\s*(?:HORAS|HORA|H\b)', q_raw_norm)
        horas_req = Decimal(m_req.group(1)) if m_req else Decimal('0.00')

        def _cumple_filtro_horas_disp(m_item):
            if op_horas is None:
                return True
            val = m_item['total_horas'] if ('TOTAL' in q_norm or '40' in q_norm) else m_item['horas_clase']
            if op_horas == 'lt':
                return val < val_horas
            if op_horas == 'lte':
                return val <= val_horas
            if op_horas == 'gt':
                return val > val_horas
            if op_horas == 'gte':
                return val >= val_horas
            if op_horas == 'eq':
                return val == val_horas
            if op_horas == 'zero':
                return val == Decimal('0.00')
            if op_horas == 'between':
                return val_horas[0] <= val <= val_horas[1]
            return True

        es_franja_noche = bool(h_ini and h_fin and toca_franja_noche(h_ini, h_fin))
        doctores_excluidos_noche = 0
        disponibles = []
        for m in metricas:
            # Regla institucional: profesores con título de Doctor(a) no pueden asignarse en jornada Noche
            if es_franja_noche and m['profesor'].nivel_formacion == Profesor.FORM_DOCTOR:
                doctores_excluidos_noche += 1
                continue

            ocupado_en_franja = False
            if dia_key and h_ini and h_fin:
                for a in m['asignaciones']:
                    if a.dia_semana == dia_key and a.hora_inicio < h_fin and a.hora_fin > h_ini:
                        ocupado_en_franja = True
                        break
            elif dia_key:
                ocupado_en_franja = any(a.dia_semana == dia_key for a in m['asignaciones'])
            elif h_ini and h_fin:
                ocupado_en_franja = any(a.hora_inicio < h_fin and a.hora_fin > h_ini for a in m['asignaciones'])

            if ocupado_en_franja:
                continue

            margen_clase = (MAX_HORAS_SEMANALES - m['horas_clase']).quantize(Decimal('0.01'))
            if horas_req > Decimal('0.00'):
                if margen_clase < horas_req:
                    continue
            elif m['horas_clase'] >= MAX_HORAS_SEMANALES:
                continue

            if not _cumple_filtro_horas_disp(m):
                continue

            disponibles.append(m)

        # Ordenar estrictamente de menor a mayor horas de clase asignadas hasta el momento
        disponibles.sort(key=lambda m: (m['horas_clase'], m['total_horas'], m['profesor'].nombres))

        filas = []
        for m in disponibles[:60]:
            perfil = m['profesor'].especialidad or m['profesor'].get_tipo_vinculacion_display()
            filas.append([
                {'texto': m['profesor'].nombres, 'url': reverse('asignaciones:horario_docente_detalle', args=[m['profesor'].pk])},
                m['profesor'].get_area_display().replace('ÁREA ', ''),
                f"{_fmt_dec(m['horas_clase'])} h",
                f"{_fmt_dec(m['horas_otras'])} h",
                f"{_fmt_dec(m['total_horas'])} / 40 h",
                f"{_fmt_dec(m['disponible_40'])} h",
                perfil,
            ])

        partes_ctx = []
        if dia_lbl and horario_lbl:
            partes_ctx.append(f'{dia_lbl} {horario_lbl}')
        elif dia_lbl:
            partes_ctx.append(dia_lbl)
        elif horario_lbl:
            partes_ctx.append(horario_lbl)
        if cursos_rel:
            partes_ctx.append(f'para asignar "{cursos_rel[0].nombre}"')
        if horas_req >= Decimal('1'):
            partes_ctx.append(f'curso de {_fmt_dec(horas_req)} h')
        if area_lbl:
            partes_ctx.append(area_lbl)
        if vinc_lbl:
            partes_ctx.append(vinc_lbl)
        ctx_txt = ' (' + ', '.join(partes_ctx) + ')' if partes_ctx else ''

        if not disponibles:
            nota_extra = 'No hay profesores libres en la franja consultada con los criterios indicados.'
        elif dia_lbl and horario_lbl:
            nota_extra = (
                f'Mostrando profesores libres el {dia_lbl} ({horario_lbl}), ordenados de menor a mayor '
                f'horas de clase asignadas hasta el momento. Si un profesor muestra 40 / 40 h por Otras Actividades, '
                f'puedes ajustarle dichas horas en Funciones Adicionales.'
            )
        elif dia_lbl:
            nota_extra = (
                f'Mostrando profesores sin clases asignadas el {dia_lbl}. '
                f'Para una franja específica, indícala en tu pregunta (ej: "{dia_lbl.lower()} de 8 a 10").'
            )
        else:
            nota_extra = (
                'No indicaste día ni horario; se muestran profesores disponibles ordenados de menor a mayor '
                'horas de clase asignadas. Puedes precisar día y hora (ej: "el lunes de 8 a 10").'
            )
        if doctores_excluidos_noche > 0:
            nota_extra += f' Se excluyeron {doctores_excluidos_noche} profesor(es) con título de Doctor(a) por restricción de jornada Noche.'
        if len(disponibles) > 60:
            nota_extra = f'Mostrando los primeros 60 de {len(disponibles)} profesores disponibles. ' + nota_extra

        enlaces_disp = (
            [{'texto': 'Nueva Asignación', 'url': reverse('asignaciones:crear')}]
            if puede_asignar else [{'texto': 'Ver Horarios por Profesor', 'url': reverse('asignaciones:horario_docentes')}]
        )

        return {
            'titulo': f'Profesores Disponibles ({len(disponibles)}) — {periodo_lbl}',
            'respuesta': (
                f'Hay {len(disponibles)} profesor(es) disponible(s) en {periodo_lbl}{ctx_txt}, '
                f'con la cantidad de horas que tienen asignadas hasta el momento:'
            ),
            'periodo': periodo_lbl,
            'columnas': ['Profesor', 'Área', 'Horas Asignadas', 'Otras Act.', 'Total / 40 h', 'Disp. 40h', 'Especialidad'],
            'filas': filas,
            'enlaces': enlaces_disp,
            'nota': nota_extra,
        }

    # =========================================================================
    # 7. DISPONIBILIDAD Y LISTADO DE AULAS Y LABORATORIOS
    # =========================================================================
    es_horario_de_labs = bool(re.search(r'(?:HORARIOS?|CLASES?)\s+(?:DE\s+|EN\s+)?LABORATORIO', q_norm))
    if habla_de_espacios and not re.search(r'\bHORAS\s+AULA\b', q_norm) and not es_horario_de_labs:
        espacios_qs = EspacioFisico.objects.filter(activo=True).select_related('sede').order_by('sede__nombre', 'tipo', 'nombre')
        if re.search(r'\bLABORATORIO|\bLABS?\b', q_norm) and not re.search(r'\bAULA|\bSALON', q_norm):
            espacios_qs = espacios_qs.filter(tipo=EspacioFisico.TIPO_LABORATORIO)
        elif re.search(r'\bAULA|\bSALON', q_norm) and not re.search(r'\bLABORATORIO|\bLABS?\b', q_norm):
            espacios_qs = espacios_qs.filter(tipo=EspacioFisico.TIPO_AULA)

        m_cap = re.search(
            r'(?:CAPACIDAD(?:\s+MINIMA|\s+MAYOR(?:\s+A|\s+DE)?|\s+DE|\s*>=)?|PARA)\s+(\d+)\s*(?:ESTUDIANTE|PERSONA|ALUMNO|PUESTO)?',
            q_raw_norm,
        )
        cap_min = int(m_cap.group(1)) if m_cap else None
        if cap_min is not None:
            espacios_qs = espacios_qs.filter(capacidad__gte=cap_min)

        for s in Sede.objects.filter(activa=True):
            if normalizar_nombre(s.nombre) in q_norm:
                espacios_qs = espacios_qs.filter(sede=s)
                break

        espacios = list(espacios_qs)
        if dia_key and h_ini and h_fin:
            occ_qs = Asignacion.objects.filter(
                activa=True,
                espacio__isnull=False,
                dia_semana=dia_key,
                hora_inicio__lt=h_fin,
                hora_fin__gt=h_ini,
            )
            if periodo:
                occ_qs = occ_qs.filter(periodo=periodo)
            ocupados_ids = set(occ_qs.values_list('espacio_id', flat=True))
            espacios = [e for e in espacios if e.pk not in ocupados_ids]

        filas = [
            [
                e.nombre,
                e.get_tipo_display(),
                e.sede.nombre,
                str(e.capacidad),
                {'texto': 'Ver horario', 'url': reverse('asignaciones:horario_espacio_detalle', args=[e.pk])},
            ]
            for e in espacios[:40]
        ]
        detalles = []
        if dia_lbl and horario_lbl:
            detalles.append(f"libres el {dia_lbl} ({horario_lbl})")
        if cap_min is not None:
            detalles.append(f"con capacidad ≥ {cap_min}")
        detalle_txt = ' ' + ' y '.join(detalles) if detalles else ''

        enlaces_esp = (
            [{'texto': 'Abrir Horario Aulas y Labs', 'url': reverse('asignaciones:horario_espacios')}]
            if puede_asignar else [{'texto': 'Ver Reportes', 'url': reverse('reportes:panel')}]
        )
        return {
            'titulo': f'Aulas y Laboratorios Disponibles ({len(espacios)}) — {periodo_lbl}',
            'respuesta': f'Encontré {len(espacios)} espacio(s) físico(s){detalle_txt} en {periodo_lbl}.',
            'periodo': periodo_lbl,
            'columnas': ['Espacio', 'Tipo', 'Sede', 'Capacidad', 'Horario'],
            'filas': filas,
            'enlaces': enlaces_esp,
            'nota': 'Puedes consultar el horario de un salón específico, ej: "Horario del Aula 201", o disponibilidad: "Aulas disponibles el lunes de 8 a 10 para 40 estudiantes".',
        }

    # =========================================================================
    # 8. CUMPLEAÑOS DE PROFESORES
    # =========================================================================
    if re.search(r'CUMPLEAN|CUMPLE\s+ANOS|FECHA\s+DE\s+NACIMIENTO', q_norm):
        profs_qs = Profesor.objects.filter(activo=True, fecha_cumpleanos__isnull=False)
        if area_cod:
            profs_qs = profs_qs.filter(area=area_cod)
        hoy = date.today()
        filtro_lbl = ''
        if re.search(r'\bHOY\b', q_norm):
            profs_qs = profs_qs.filter(fecha_cumpleanos__month=hoy.month, fecha_cumpleanos__day=hoy.day)
            filtro_lbl = f'hoy ({hoy.strftime("%d/%m")})'
        elif mes_num:
            profs_qs = profs_qs.filter(fecha_cumpleanos__month=mes_num)
            filtro_lbl = f'en {mes_lbl}'

        profs_list = sorted(profs_qs, key=lambda p: (p.fecha_cumpleanos.month, p.fecha_cumpleanos.day, p.nombres))
        filas = [
            [
                {'texto': p.nombres, 'url': reverse('asignaciones:horario_docente_detalle', args=[p.pk])},
                f"{p.fecha_cumpleanos.day:02d} de {MESES_NOMBRES[p.fecha_cumpleanos.month]}",
                p.fecha_cumpleanos.strftime('%d/%m/%Y'),
                p.get_area_display().replace('ÁREA ', ''),
                p.correo or '-',
            ]
            for p in profs_list[:60]
        ]
        ctx_c = f' {filtro_lbl}' if filtro_lbl else ''
        return {
            'titulo': f'Cumpleaños de Profesores ({len(profs_list)}){ctx_c}',
            'respuesta': (
                f'Se encontraron {len(profs_list)} profesor(es) con fecha de cumpleaños registrada{ctx_c}.'
                if profs_list else f'No hay profesores con fecha de cumpleaños registrada{ctx_c}.'
            ),
            'periodo': periodo_lbl,
            'columnas': ['Profesor', 'Día y Mes', 'Fecha', 'Área', 'Correo'],
            'filas': filas,
            'enlaces': [{'texto': 'Ir a Profesores', 'url': reverse('profesores:lista')}],
            'nota': 'Puedes preguntar por un mes específico, ej: "Cumpleaños de profesores en mayo" o "Cumpleaños este mes".',
        }

    # =========================================================================
    # 9. PROFESORES FILTRADOS POR CANTIDAD DE HORAS (< 24, > 20, SIN HORAS, ETC.)
    # =========================================================================
    pide_listado_horas = (
        op_horas is not None
        or re.search(r'CARGA\s+HORARIA|CANTIDAD\s+DE\s+HORA|HORAS\s+ASIGNADAS|RANKING\s+DE\s+HORAS', q_norm)
    )
    if pide_listado_horas:
        metricas = _cargar_metricas_profesores(periodo, area=area_cod, vinculacion=vinc_cod, formacion=form_cod)

        if 'TOTAL' in q_norm or '40' in q_norm:
            campo = 'total_horas'
            campo_lbl = 'Total Horas (Clase + Otras)'
        elif 'OTRAS ACTIVIDAD' in q_norm:
            campo = 'horas_otras'
            campo_lbl = 'Horas Otras Actividades'
        else:
            campo = 'horas_clase'
            campo_lbl = 'Horas de Clase (Aula)'

        def _cumple(val):
            if op_horas == 'lt':
                return val < val_horas
            if op_horas == 'lte':
                return val <= val_horas
            if op_horas == 'gt':
                return val > val_horas
            if op_horas == 'gte':
                return val >= val_horas
            if op_horas == 'eq':
                return val == val_horas
            if op_horas == 'zero':
                return val == Decimal('0.00')
            if op_horas == 'between':
                return val_horas[0] <= val <= val_horas[1]
            return True

        filtrados = [m for m in metricas if _cumple(m[campo])]
        filtrados.sort(key=lambda m: (m[campo], m['profesor'].nombres))

        cond_txt = {
            'lt': f'{campo_lbl} inferiores a {_fmt_dec(val_horas)} h',
            'lte': f'{campo_lbl} menores o iguales a {_fmt_dec(val_horas)} h',
            'gt': f'{campo_lbl} superiores a {_fmt_dec(val_horas)} h',
            'gte': f'{campo_lbl} mayores o iguales a {_fmt_dec(val_horas)} h',
            'eq': f'{campo_lbl} iguales a {_fmt_dec(val_horas)} h',
            'zero': f'sin {campo_lbl.lower()} (0 h)',
            'between': f'{campo_lbl} entre {_fmt_dec(val_horas[0])} h y {_fmt_dec(val_horas[1])} h' if op_horas == 'between' else '',
        }.get(op_horas, f'resumen de {campo_lbl}')

        filas = [
            [
                {'texto': m['profesor'].nombres, 'url': reverse('asignaciones:horario_docente_detalle', args=[m['profesor'].pk])},
                m['profesor'].get_area_display().replace('ÁREA ', ''),
                str(m['bloques']),
                f"{_fmt_dec(m['horas_clase'])} h",
                f"{_fmt_dec(m['horas_otras'])} h",
                f"{_fmt_dec(m['total_horas'])} / 40 h",
                f"{_fmt_dec(m['disponible_40'])} h",
            ]
            for m in filtrados[:60]
        ]

        extra_filtros = ' · '.join(x for x in [area_lbl, vinc_lbl, form_lbl] if x)
        extra_txt = f" ({extra_filtros})" if extra_filtros else ''

        return {
            'titulo': f'Profesores con {cond_txt} ({len(filtrados)})',
            'respuesta': f'En {periodo_lbl}{extra_txt}, hay {len(filtrados)} profesor(es) con {cond_txt}:',
            'periodo': periodo_lbl,
            'columnas': ['Profesor', 'Área', 'Bloques', 'Horas Clase', 'Otras Act.', 'Total / 40 h', 'Libre (40h)'],
            'filas': filas,
            'enlaces': [
                {'texto': 'Ir a Funciones Adicionales', 'url': f"{reverse('funciones_adicionales:lista')}?periodo={periodo}"},
                {'texto': 'Descargar Excel Horarios', 'url': f"{reverse('reportes:todos_profesores_excel')}?periodo={periodo}"},
            ],
            'nota': f'Mostrando los primeros 60 de {len(filtrados)} profesores.' if len(filtrados) > 60 else '',
        }

    # =========================================================================
    # 10. FUNCIONES ADICIONALES / OTRAS ACTIVIDADES / ESTUDIANTES PROYECTADOS
    # =========================================================================
    if re.search(r'FUNCION(?:ES)?\s+ADICIONAL|OTRAS\s+ACTIVIDAD|ESTUDIANTES?\s+PROYECTAD', q_norm):
        metricas = _cargar_metricas_profesores(periodo, area=area_cod, vinculacion=vinc_cod, formacion=form_cod)
        proys_qs = ProyeccionAsignacion.objects.select_related('asignacion')
        if periodo:
            proys_qs = proys_qs.filter(asignacion__periodo=periodo)
        est_por_prof = {}
        for pr in proys_qs:
            pid = pr.asignacion.profesor_id
            est_por_prof[pid] = est_por_prof.get(pid, 0) + (pr.estudiantes_proyectados or 0)

        con_datos = [
            m for m in metricas
            if m['horas_otras'] > 0 or m['horas_clase'] > 0 or est_por_prof.get(m['profesor'].pk, 0) > 0
        ]
        con_datos.sort(key=lambda m: (-m['horas_otras'], m['profesor'].nombres))
        tot_clase = sum((m['horas_clase'] for m in con_datos), Decimal('0.00'))
        tot_otras = sum((m['horas_otras'] for m in con_datos), Decimal('0.00'))
        tot_est = sum(est_por_prof.get(m['profesor'].pk, 0) for m in con_datos)

        filas = [
            [
                {'texto': m['profesor'].nombres, 'url': reverse('funciones_adicionales:reporte_profesor', args=[m['profesor'].pk])},
                f"{_fmt_dec(m['horas_clase'])} h",
                f"{_fmt_dec(m['horas_otras'])} h",
                f"{_fmt_dec(m['total_horas'])} / 40 h",
                str(est_por_prof.get(m['profesor'].pk, 0)),
                (m['descripcion_otras'].replace('\n', ' | ')[:75] or '-'),
            ]
            for m in con_datos[:50]
        ]
        return {
            'titulo': f'Funciones Adicionales ({len(con_datos)} profesores) — {periodo_lbl}',
            'respuesta': (
                f'Totales en {periodo_lbl}: {_fmt_dec(tot_clase)} h aula + {_fmt_dec(tot_otras)} h otras actividades '
                f'= {_fmt_dec(tot_clase + tot_otras)} h | {tot_est} estudiantes proyectados.'
            ),
            'periodo': periodo_lbl,
            'columnas': ['Profesor', 'H. Aula', 'Otras Act.', 'Total / 40 h', 'Est. Proy.', 'Actividades'],
            'filas': filas,
            'enlaces': [
                {'texto': 'Abrir Funciones Adicionales', 'url': f"{reverse('funciones_adicionales:lista')}?periodo={periodo}"},
                {'texto': 'Descargar Excel General', 'url': f"{reverse('funciones_adicionales:general_excel')}?periodo={periodo}"},
            ],
            'nota': f'Mostrando los primeros 50 de {len(con_datos)} profesores.' if len(con_datos) > 50 else '',
        }

    # =========================================================================
    # 11. HORARIOS / CLASES / ASIGNACIONES (POR DÍA, FRANJA, CURSO, PROGRAMA, ÁREA, MALLA, SEMESTRE O GENERAL)
    # =========================================================================
    cursos_encontrados = _buscar_cursos_en_pregunta(q_norm, programa_filtrar=programa_encontrado)
    if pide_horarios or (dia_key and not menciona_profesor) or (h_ini and h_fin and not menciona_profesor):
        asigs_qs = Asignacion.objects.filter(activa=True).select_related(
            'profesor', 'materia', 'materia__programa', 'espacio', 'espacio__sede'
        ).prefetch_related('materias_fusionadas__programa')
        if periodo:
            asigs_qs = asigs_qs.filter(periodo=periodo)

        filtros_desc = []
        if cursos_encontrados:
            asigs_qs = asigs_qs.filter(
                Q(materia__in=cursos_encontrados) | Q(materias_fusionadas__in=cursos_encontrados)
            ).distinct()
            filtros_desc.append(f'curso "{cursos_encontrados[0].nombre}"')
        if programa_encontrado:
            asigs_qs = asigs_qs.filter(
                Q(materia__programa=programa_encontrado) | Q(materias_fusionadas__programa=programa_encontrado)
            ).distinct()
            filtros_desc.append(programa_encontrado.nombre)
        if dia_key:
            asigs_qs = asigs_qs.filter(dia_semana=dia_key)
            filtros_desc.append(dia_lbl)
        if h_ini and h_fin:
            asigs_qs = asigs_qs.filter(hora_inicio__lt=h_fin, hora_fin__gt=h_ini)
            filtros_desc.append(horario_lbl)
        if es_horario_de_labs:
            asigs_qs = asigs_qs.filter(
                Q(area_coordinacion=Asignacion.AREA_LABORATORIOS) | Q(espacio__tipo=EspacioFisico.TIPO_LABORATORIO)
            )
            filtros_desc.append('Laboratorios')
        elif area_cod:
            if area_cod == Profesor.AREA_CIENCIAS_EXACTAS:
                asigs_qs = asigs_qs.filter(
                    Q(area_coordinacion=Asignacion.AREA_EXACTAS) | Q(profesor__area=area_cod)
                )
            elif area_cod == Profesor.AREA_CIENCIAS_NATURALES:
                asigs_qs = asigs_qs.filter(
                    Q(area_coordinacion=Asignacion.AREA_NATURALES) | Q(profesor__area=area_cod)
                )
            else:
                asigs_qs = asigs_qs.filter(profesor__area=area_cod)
            filtros_desc.append(area_lbl)
        if malla_num:
            asigs_qs = asigs_qs.filter(materia__tipo_malla__icontains=malla_num)
            filtros_desc.append(f'Malla {malla_num}')
        if semestre_num:
            asigs_qs = asigs_qs.filter(materia__semestre=semestre_num)
            filtros_desc.append(f'Semestre {semestre_num}')

        asigs_list = _ordenar_asignaciones_crono(list(asigs_qs))
        tot_h = sum((a.horas_academicas() for a in asigs_list), Decimal('0.00')).quantize(Decimal('0.01'))
        ctx_h = ' (' + ', '.join(filtros_desc) + ')' if filtros_desc else ''

        filas = []
        for a in asigs_list[:50]:
            if programa_encontrado:
                ip = a.info_para_programa(programa_encontrado.pk)
                cur_loc = ip['curso_local']
                curso_txt = f"{cur_loc.codigo} - {cur_loc.nombre}"
                prog_txt = ip['fusion_con_texto'] if ip['es_fusionado'] else programa_encontrado.nombre
            else:
                curso_txt = f"{a.materia.codigo} - {a.materia.nombre}"
                prog_txt = (
                    f"{a.materia.programa.nombre} ({a.etiqueta_fusion})"
                    if (a.es_fusionado and a.materia.programa)
                    else (a.etiqueta_fusion or (a.materia.programa.nombre if a.materia.programa else '-'))
                )
            filas.append([
                a.horario_display(),
                curso_txt,
                a.grupo or '-',
                {'texto': a.profesor.nombres, 'url': reverse('asignaciones:horario_docente_detalle', args=[a.profesor_id])},
                prog_txt,
                a.espacio_display,
                f"{_fmt_dec(a.horas_academicas())} h",
            ])

        enlaces_hor = [
            {'texto': 'Horarios por Profesor', 'url': f"{reverse('asignaciones:horario_docentes')}?periodo={periodo}"},
            {'texto': 'Horarios por Programa', 'url': f"{reverse('asignaciones:horario_programas')}?periodo={periodo}"},
            {'texto': 'Descargar Excel Horarios', 'url': f"{reverse('reportes:todos_profesores_excel')}?periodo={periodo}"},
        ]
        if programa_encontrado:
            enlaces_hor.insert(0, {
                'texto': f'Horario de {programa_encontrado.nombre}',
                'url': f"{reverse('asignaciones:horario_programa_detalle', args=[programa_encontrado.pk])}?periodo={periodo}",
            })
        elif puede_asignar:
            enlaces_hor.insert(0, {'texto': 'Ir a Asignaciones', 'url': f"{reverse('asignaciones:lista')}?periodo={periodo}"})

        return {
            'titulo': f'Horarios Programados ({len(asigs_list)} bloques) — {periodo_lbl}',
            'respuesta': (
                f'Encontré {len(asigs_list)} bloque(s) de horario ({_fmt_dec(tot_h)} h) en {periodo_lbl}{ctx_h}:'
                if asigs_list else f'No se encontraron bloques de horario en {periodo_lbl}{ctx_h}.'
            ),
            'periodo': periodo_lbl,
            'columnas': ['Día y Horario', 'Curso', 'Grupo', 'Profesor', 'Programa', 'Salón', 'Horas'],
            'filas': filas,
            'enlaces': enlaces_hor,
            'nota': (
                f'Mostrando los primeros 50 de {len(asigs_list)} bloques. Puedes filtrar por día, hora, profesor, curso, programa o área.'
                if len(asigs_list) > 50 else
                'Puedes consultar también "Horario de [nombre del profesor]", "Horario del Aula 201" o "Horarios del lunes de 8 a 10".'
            ),
        }

    # =========================================================================
    # 12. REPORTES / DESCARGAS (EXCEL / PDF)
    # =========================================================================
    if re.search(r'\b(REPORTE|REPORTES|DESCARGA|DESCARGAR|EXPORTAR|EXCEL|PDF)\b', q_norm):
        filas = [
            ['Horarios de Todos los Profesores (1 hoja por profesor)', 'Excel (.xlsx)', {'texto': 'Descargar Excel', 'url': f"{reverse('reportes:todos_profesores_excel')}?periodo={periodo}"}],
            ['Consolidado de Profesores', 'Excel (.xlsx)', {'texto': 'Descargar Excel', 'url': reverse('reportes:profesores_excel')}],
            ['Consolidado de Profesores', 'PDF (.pdf)', {'texto': 'Descargar PDF', 'url': reverse('reportes:profesores_pdf')}],
            ['Reporte General de Asignaciones', 'Excel (.xlsx)', {'texto': 'Descargar Excel', 'url': f"{reverse('reportes:general_excel')}?periodo={periodo}"}],
            ['Reporte General de Asignaciones', 'PDF (.pdf)', {'texto': 'Descargar PDF', 'url': f"{reverse('reportes:general_pdf')}?periodo={periodo}"}],
            ['Funciones Adicionales (General)', 'Excel (.xlsx)', {'texto': 'Descargar Excel', 'url': f"{reverse('funciones_adicionales:general_excel')}?periodo={periodo}"}],
            ['Funciones Adicionales (General)', 'PDF (.pdf)', {'texto': 'Descargar PDF', 'url': f"{reverse('funciones_adicionales:general_pdf')}?periodo={periodo}"}],
        ]
        return {
            'titulo': f'Reportes y Descargas Disponibles — {periodo_lbl}',
            'respuesta': f'Aquí tienes los enlaces directos para descargar los reportes en Excel y PDF del periodo {periodo_lbl}:',
            'periodo': periodo_lbl,
            'columnas': ['Reporte', 'Formato', 'Descarga'],
            'filas': filas,
            'enlaces': [{'texto': 'Abrir Panel de Reportes', 'url': reverse('reportes:panel')}],
            'nota': '',
        }

    # =========================================================================
    # 13. CÓDIGOS Y CURSOS DE UN PROGRAMA O DE UN CURSO ESPECÍFICO
    #     (Solo muestra: Código, Nombre del curso, Programa y Malla)
    # =========================================================================
    if programa_encontrado and not cursos_encontrados:
        cursos_qs = Materia.objects.select_related('programa').filter(
            activo=True,
            programa=programa_encontrado,
        ).order_by('tipo_malla', 'codigo', 'nombre')
        filtros_cp = []
        if malla_num:
            cursos_qs = cursos_qs.filter(tipo_malla__icontains=malla_num)
            filtros_cp.append(f'Malla {malla_num}')
        if semestre_num:
            cursos_qs = cursos_qs.filter(semestre=semestre_num)
            filtros_cp.append(f'Semestre {semestre_num}')
        cursos_prog = list(cursos_qs)
        ctx_cp = ' (' + ', '.join(filtros_cp) + ')' if filtros_cp else ''

        filas = [
            [
                m.codigo,
                m.nombre,
                m.programa.nombre if m.programa else '-',
                m.tipo_malla or '-',
            ]
            for m in cursos_prog
        ]
        return {
            'titulo': f'Cursos de {programa_encontrado.nombre}{ctx_cp} ({len(cursos_prog)})',
            'respuesta': f'Se encontraron {len(cursos_prog)} curso(s) de {programa_encontrado.nombre}{ctx_cp}:',
            'periodo': periodo_lbl,
            'columnas': ['Código', 'Nombre del curso', 'Programa', 'Malla'],
            'filas': filas,
            'enlaces': [{'texto': 'Ver Reportes', 'url': reverse('reportes:panel')}],
            'nota': f'Para ver las clases programadas de este programa pregunta: "Horarios de {programa_encontrado.nombre}".',
        }

    if cursos_encontrados:
        cursos_filtrados = list(cursos_encontrados)
        filtros_c = []
        if programa_encontrado:
            filtros_c.append(programa_encontrado.nombre)
        if malla_num:
            cursos_filtrados = [m for m in cursos_filtrados if malla_num in (m.tipo_malla or '')]
            filtros_c.append(f'Malla {malla_num}')
        if semestre_num:
            cursos_filtrados = [m for m in cursos_filtrados if m.semestre == semestre_num]
            filtros_c.append(f'Semestre {semestre_num}')
        ctx_c = ' (' + ', '.join(filtros_c) + ')' if filtros_c else ''

        filas = [
            [
                m.codigo,
                m.nombre,
                m.programa.nombre if m.programa else '-',
                m.tipo_malla or '-',
            ]
            for m in cursos_filtrados
        ]
        return {
            'titulo': f'Cursos Encontrados ({len(cursos_filtrados)}){ctx_c}',
            'respuesta': (
                f'Se encontraron {len(cursos_filtrados)} curso(s) coincidente(s){ctx_c}:'
                if cursos_filtrados else f'No se encontraron cursos coincidentes{ctx_c}.'
            ),
            'periodo': periodo_lbl,
            'columnas': ['Código', 'Nombre del curso', 'Programa', 'Malla'],
            'filas': filas,
            'enlaces': (
                [{'texto': 'Nueva Asignación', 'url': reverse('asignaciones:crear')}]
                if puede_asignar else [{'texto': 'Ver Reportes', 'url': reverse('reportes:panel')}]
            ),
            'nota': 'Para ver horarios o qué profesor dicta este curso pregunta: "Horarios de [nombre del curso]" o "¿Quién dicta [nombre del curso]?".',
        }

    # =========================================================================
    # 14. LISTADO GENERAL DE PROGRAMAS O CATÁLOGO GENERAL DE CURSOS
    # =========================================================================
    if re.search(r'\b(CURSO|CURSOS|MATERIA|MATERIAS|CODIGO|CODIGOS|MALLA|SEMESTRE)\b', q_norm) and not re.search(
        r'\b(?:QUE|CUALES|LISTADO\s+DE|LISTA\s+DE|MOSTRAR|MUESTRAME|VER)\s+PROGRAMAS\b', q_norm
    ):
        mats_qs = Materia.objects.filter(activo=True).select_related('programa').order_by('programa__nombre', 'tipo_malla', 'codigo', 'nombre')
        filtros_m = []
        if malla_num:
            mats_qs = mats_qs.filter(tipo_malla__icontains=malla_num)
            filtros_m.append(f'Malla {malla_num}')
        if semestre_num:
            mats_qs = mats_qs.filter(semestre=semestre_num)
            filtros_m.append(f'Semestre {semestre_num}')
        mats = list(mats_qs)
        ctx_m = ' (' + ', '.join(filtros_m) + ')' if filtros_m else ''
        filas = [
            [
                m.codigo,
                m.nombre,
                m.programa.nombre if m.programa else '-',
                m.tipo_malla or '-',
            ]
            for m in mats
        ]
        return {
            'titulo': f'Cursos Registrados ({len(mats)}){ctx_m}',
            'respuesta': f'Se encontraron {len(mats)} curso(s) activo(s){ctx_m}:',
            'periodo': periodo_lbl,
            'columnas': ['Código', 'Nombre del curso', 'Programa', 'Malla'],
            'filas': filas,
            'enlaces': [{'texto': 'Ver Reportes', 'url': reverse('reportes:panel')}],
            'nota': 'Puedes filtrar por programa o malla, ej: "Códigos de Ingeniería de Sistemas" o "Cursos de Malla 14".',
        }

    if re.search(r'\bPROGRAMAS?\b', q_norm) and not menciona_profesor:
        progs = list(Programa.objects.filter(activo=True).order_by('nombre'))
        filas = []
        for pr in progs:
            n_cur = Materia.objects.filter(activo=True, programa=pr).count()
            asigs_pr = Asignacion.objects.filter(activa=True, materia__programa=pr)
            if periodo:
                asigs_pr = asigs_pr.filter(periodo=periodo)
            filas.append([pr.codigo, pr.nombre, str(n_cur), str(asigs_pr.count())])
        return {
            'titulo': f'Programas Académicos Activos ({len(progs)})',
            'respuesta': f'Hay {len(progs)} programa(s) académico(s) activo(s) en el sistema:',
            'periodo': periodo_lbl,
            'columnas': ['Código', 'Programa', 'Cursos', f'Bloques ({periodo_lbl})'],
            'filas': filas,
            'enlaces': [{'texto': 'Ver Reportes', 'url': reverse('reportes:panel')}],
            'nota': 'Puedes consultar "Códigos de [programa]", "Cursos de [programa]" o "Horarios de [programa]".',
        }

    # =========================================================================
    # 15. LISTADO / DIRECTORIO DE PROFESORES (POR ÁREA, VINCULACIÓN, FORMACIÓN O GENERAL)
    # =========================================================================
    if menciona_profesor or area_cod or vinc_cod or form_cod:
        metricas = _cargar_metricas_profesores(periodo, area=area_cod, vinculacion=vinc_cod, formacion=form_cod)
        filtros_p = ' · '.join(x for x in [area_lbl, vinc_lbl, form_lbl] if x)
        ctx_p = f' ({filtros_p})' if filtros_p else ''
        filas = [
            [
                {'texto': m['profesor'].nombres, 'url': reverse('asignaciones:horario_docente_detalle', args=[m['profesor'].pk])},
                m['profesor'].get_area_display().replace('ÁREA ', ''),
                m['profesor'].get_tipo_vinculacion_display(),
                m['profesor'].especialidad or m['profesor'].get_nivel_formacion_display(),
                m['profesor'].fecha_cumpleanos.strftime('%d/%m') if m['profesor'].fecha_cumpleanos else '-',
                f"{_fmt_dec(m['horas_clase'])} h",
                f"{_fmt_dec(m['total_horas'])} / 40 h",
            ]
            for m in metricas[:60]
        ]
        return {
            'titulo': f'Directorio de Profesores ({len(metricas)}){ctx_p}',
            'respuesta': f'Hay {len(metricas)} profesor(es) activo(s){ctx_p} en el sistema:',
            'periodo': periodo_lbl,
            'columnas': ['Profesor', 'Área', 'Vinc.', 'Especialidad / Form.', 'Cumple.', 'H. Clase', 'Total / 40 h'],
            'filas': filas,
            'enlaces': [
                {'texto': 'Ir a Profesores', 'url': reverse('profesores:lista')},
                {'texto': 'Descargar Consolidado Excel', 'url': reverse('reportes:profesores_excel')},
            ],
            'nota': f'Mostrando los primeros 60 de {len(metricas)} profesores.' if len(metricas) > 60 else '',
        }

    # =========================================================================
    # 16. RESUMEN GENERAL / KPIs / FALLBACK DE AYUDA
    # =========================================================================
    asigs_qs = Asignacion.objects.filter(activa=True).select_related('profesor', 'materia', 'espacio')
    if periodo:
        asigs_qs = asigs_qs.filter(periodo=periodo)
    asigs_all = list(asigs_qs)
    cruces_all, _ = detectar_cruces_en_lista(asigs_all)

    h_aula_tot = sum((a.horas_academicas() for a in asigs_all), Decimal('0.00')).quantize(Decimal('0.01'))
    funcs_qs = FuncionAdicional.objects.all()
    if periodo:
        funcs_qs = funcs_qs.filter(periodo=periodo)
    h_otras_tot = sum((f.horas_otras_actividades for f in funcs_qs), Decimal('0.00')).quantize(Decimal('0.01'))
    sin_salon = sum(1 for a in asigs_all if a.espacio_id is None)
    provs_cnt = Profesor.objects.filter(es_por_contratar=True).count()
    profs_cnt = Profesor.objects.filter(activo=True).count()
    cursos_cnt = Materia.objects.filter(activo=True).count()
    aulas_cnt = EspacioFisico.objects.filter(activo=True, tipo=EspacioFisico.TIPO_AULA).count()
    labs_cnt = EspacioFisico.objects.filter(activo=True, tipo=EspacioFisico.TIPO_LABORATORIO).count()

    filas = [
        ['Profesores activos', str(profs_cnt)],
        ['Profesores por contratar (provisionales)', str(provs_cnt)],
        ['Cursos activos', str(cursos_cnt)],
        ['Aulas / Laboratorios activos', f"{aulas_cnt} aulas · {labs_cnt} laboratorios"],
        ['Bloques asignados', str(len(asigs_all))],
        ['Bloques sin salón (Por asignar)', str(sin_salon)],
        ['Cruces de horario activos', str(len(cruces_all))],
        ['Total Horas Aula (clase)', f"{_fmt_dec(h_aula_tot)} h"],
        ['Total Horas Otras Actividades', f"{_fmt_dec(h_otras_tot)} h"],
        ['Gran Total Horas (Aula + Otras)', f"{_fmt_dec(h_aula_tot + h_otras_tot)} h"],
    ]

    return {
        'titulo': f'Resumen General del Sistema — {periodo_lbl}',
        'respuesta': (
            f'Aquí tienes el estado actual del sistema CBSH para {periodo_lbl}. '
            f'Puedes preguntarme por horarios (por día, franja, curso, programa, profesor o salón), '
            f'profesores disponibles para asignar un curso, carga horaria, aulas libres, cumpleaños, funciones adicionales o reportes.'
        ),
        'periodo': periodo_lbl,
        'columnas': ['Indicador', 'Valor'],
        'filas': filas,
        'enlaces': [
            {'texto': 'Dashboard', 'url': reverse('dashboard:index')},
            {'texto': 'Reportes', 'url': reverse('reportes:panel')},
        ],
        'nota': (
            'Ejemplos: "Horarios del lunes", "Horario del Aula 201", "¿A qué profesores se les puede asignar Cálculo el lunes de 8 a 10?", '
            '"Profesores con menos de 24 horas", "Cumpleaños en mayo", "Funciones adicionales", "Descargar reportes".'
        ),
    }
