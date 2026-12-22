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
        'INFORME', 'INFORMES', 'EJECUTIVO', 'DOCUMENTO', 'SOLO', 'SOLAMENTE', 'UNICAMENTE',
        'AHORA', 'TAMBIEN', 'ADEMAS', 'PERO', 'MISMO', 'MISMA', 'MISMOS', 'MISMAS',
        'CONVERSACION', 'NUEVA', 'REINICIAR', 'HISTORIAL', 'LIMPIAR', 'CHAT',
        'MANUAL', 'MANUALES', 'GUIA', 'INSTRUCTIVO', 'ROL', 'ROLES', 'ASISTENTE',
        'ADMINISTRADOR', 'COORDINADOR', 'USUARIO', 'AYUDA',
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
        'ACTIVIDADES', 'OTRAS', 'CUMPLEANOS', 'INGENIERIA', 'INFORME', 'INFORMES', 'EJECUTIVO',
        'SOLO', 'SOLAMENTE', 'UNICAMENTE', 'AHORA', 'TAMBIEN', 'ADEMAS', 'PERO', 'MISMO', 'MISMA',
        'CONVERSACION', 'NUEVA', 'NUEVO', 'REINICIAR', 'HISTORIAL', 'LIMPIAR', 'CHAT', 'PDF',
        'MANUAL', 'MANUALES', 'GUIA', 'INSTRUCTIVO', 'ROL', 'ROLES', 'ASISTENTE',
        'ADMINISTRADOR', 'COORDINADOR', 'USUARIO', 'AYUDA',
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


MAX_HISTORIAL_CHAT = 3

_COMANDO_NUEVA_CONV_RE = re.compile(
    r'^(?:'
    r'NUEVA\s+CONVERSACION|'
    r'NUEVO\s+CHAT|'
    r'NUEVO\s+HILO|'
    r'REINICIAR(?:\s+(?:LA\s+)?(?:CONVERSACION|CHAT|HILO|HISTORIAL))?|'
    r'BORRAR\s+(?:EL\s+)?HISTORIAL|'
    r'LIMPIAR\s+(?:EL\s+)?(?:CHAT|HISTORIAL|CONVERSACION)|'
    r'EMPEZAR\s+DE\s+NUEVO|'
    r'INICIAR\s+NUEVA\s+CONVERSACION'
    r')$'
)

_REF_HILO_RE = re.compile(
    r'\b(?:'
    r'ESE|ESA|ESOS|ESAS|ESTE|ESTA|ESTOS|ESTAS|'
    r'EL\s+MISMO|LA\s+MISMA|LOS\s+MISMOS|LAS\s+MISMAS|'
    r'MISMO\s+(?:DIA|HORARIO|PROFESOR|PROGRAMA|CURSO|SALON|AULA|PERIODO)|'
    r'MISMA\s+(?:FRANJA|HORA|AULA|AREA|COORDINACION|MALLA)|'
    r'DE\s+(?:ESE|ESA|ESTE|ESTA|EL|ELLA|ESO|ESTO|AHI|ALLI)|'
    r'DEL\s+MISMO|DE\s+LA\s+MISMA|'
    r'A\s+(?:EL|ELLA)|'
    r'SU\s+(?:HORARIO|CARGA|CUMPLEANOS|INFORME|CORREO|TELEFONO|ESPECIALIDAD|DISPONIBILIDAD)|'
    r'SUS\s+(?:HORARIOS|HORAS|CLASES|CURSOS|CODIGOS|ASIGNACIONES|FUNCIONES|ACTIVIDADES)|'
    r'CON\s+(?:ESO|ESTO|EL|ELLA)|'
    r'QUIEN\s+(?:LO|LA)\s+(?:DICTA|DA|ORIENTA)|'
    r'SE\s+(?:LO|LA)\s+PUED[AE]\s+ASIGNAR|'
    r'HAY\s+AHI|LIBRE\s+AHI'
    r')\b'
)

_CONECTOR_CONT_RE = re.compile(
    r'^(?:'
    r'Y\b|'
    r'AHORA\b|'
    r'PERO\b|'
    r'SOLO\b|'
    r'SOLAMENTE\b|'
    r'UNICAMENTE\b|'
    r'TAMBIEN\b|'
    r'ADEMAS\b|'
    r'QUE\s+(?:TENGAN|SEAN|ESTEN|PERTENEZCAN|CUMPLAN)\b|'
    r'CON\s+(?:MENOS|MAS|CAPACIDAD|HORAS|CARGA|MENOR|MAYOR|INFERIOR|SUPERIOR)\b|'
    r'PARA\s+\d+\b|'
    r'EN\s+(?:EL\s+|LA\s+)?(?:PERIODO|MALLA|SEMESTRE|MANANA|TARDE|NOCHE|MEDIODIA|'
    r'ENERO|FEBRERO|MARZO|ABRIL|MAYO|JUNIO|JULIO|AGOSTO|SEPTIEMBRE|SETIEMBRE|OCTUBRE|NOVIEMBRE|DICIEMBRE|'
    r'20\d{2})\b|'
    r'DEL?\s+(?:PERIODO|SEMESTRE|MALLA|LUNES|MARTES|MIERCOLES|JUEVES|VIERNES|SABADO|DOMINGO|20\d{2})\b|'
    r'(?:EL|LA|LOS|LAS)\s+(?:LUNES|MARTES|MIERCOLES|JUEVES|VIERNES|SABADO|DOMINGO|'
    r'DE\s+CIENCIAS|DE\s+EXACTAS|DE\s+NATURALES|DE\s+CATEDRA|DE\s+PLANTA|DOCTORES|MAGISTER|MALLA|SEMESTRE)\b'
    r')'
)


def es_comando_nueva_conversacion(texto):
    """Detecta si el usuario escribió o dictó un comando para iniciar una nueva conversación."""
    q = normalizar_nombre(texto or '')
    return bool(q and _COMANDO_NUEVA_CONV_RE.match(q))


def _extraer_periodo_explicito(texto_raw_norm):
    m = re.search(r'\b(20\d{2}\s*-\s*[12])\b', texto_raw_norm)
    if m:
        return m.group(1).replace(' ', ''), True
    if 'TODOS LOS PERIODOS' in texto_raw_norm or 'HISTORICO' in texto_raw_norm:
        return '', True
    return None, False


def _time_a_str(t):
    return t.strftime('%H:%M') if t else None


def _str_a_time(s):
    if not s or not isinstance(s, str) or ':' not in s:
        return None
    try:
        hh, mm = s.split(':', 1)
        return time(int(hh), int(mm))
    except (ValueError, TypeError):
        return None


def _serializar_val_horas(op_horas, val_horas):
    if op_horas is None or val_horas is None:
        return None
    if op_horas == 'between' and isinstance(val_horas, (tuple, list)) and len(val_horas) == 2:
        return [str(val_horas[0]), str(val_horas[1])]
    return str(val_horas)


def _deserializar_val_horas(op_horas, val_raw):
    if op_horas is None or val_raw is None:
        return None
    try:
        if op_horas == 'between' and isinstance(val_raw, (list, tuple)) and len(val_raw) == 2:
            return (Decimal(str(val_raw[0])), Decimal(str(val_raw[1])))
        return Decimal(str(val_raw))
    except Exception:
        return None


def _buscar_en_historial(historial, campo):
    """Busca el valor más reciente (dentro de las últimas 3 consultas) de un campo en el historial."""
    for item in reversed(historial[-MAX_HISTORIAL_CHAT:]):
        ctx = item.get('contexto') or {}
        val = ctx.get(campo)
        if val not in (None, '', []):
            return val, ctx
    return None, {}


def _coordinacion_desde_area(area_cod):
    if area_cod == Profesor.AREA_CIENCIAS_EXACTAS:
        return Asignacion.AREA_EXACTAS
    if area_cod == Profesor.AREA_CIENCIAS_NATURALES:
        return Asignacion.AREA_NATURALES
    return ''


def _etiqueta_intent(intent):
    return {
        'disponibilidad_profesores': 'Disponibilidad de profesores',
        'profesor_detalle': 'Consulta de profesor',
        'espacio_detalle': 'Consulta de salón/lab',
        'espacios_disponibles': 'Aulas y laboratorios disponibles',
        'horarios': 'Horarios programados',
        'horas_profesores': 'Carga horaria de profesores',
        'cursos_programa': 'Cursos de programa',
        'cursos_catalogo': 'Catálogo de cursos',
        'funciones_adicionales': 'Funciones adicionales',
        'cumpleanos': 'Cumpleaños de profesores',
        'informe_pdf': 'Informe ejecutivo PDF',
        'manual_usuario': 'Manual de usuario PDF',
        'sin_salon': 'Bloques sin salón',
        'cruces': 'Control de cruces',
        'directorio_profesores': 'Directorio de profesores',
        'reportes': 'Reportes y descargas',
        'resumen': 'Resumen general',
    }.get(intent, 'Consulta anterior')


def _extraer_rol_manual(q_norm):
    """Detecta si el usuario pidió el manual de un rol específico del sistema."""
    from apps.auth_app.models import Rol

    if re.search(r'\bADMIN(?:ISTRADOR)?\b', q_norm):
        return Rol.ADMIN
    if re.search(r'CIENCIAS\s+EXACTAS|\bEXACTAS\b', q_norm):
        return Rol.CIENCIAS_EXACTAS
    if re.search(r'CIENCIAS\s+NATURALES|\bNATURALES\b', q_norm):
        return Rol.CIENCIAS_NATURALES
    if re.search(r'\bLABORATORIOS?\b', q_norm):
        return Rol.LABORATORIOS
    if re.search(r'\bASISTENTE\b', q_norm):
        return Rol.ASISTENTE
    if re.search(r'FUNCION(?:ES)?\s+ADICIONAL(?:ES)?', q_norm):
        return Rol.FUNCIONES_ADICIONALES
    return ''


def _construir_preguntas_precision(intent_res, ctx, resp):
    """
    Genera una pregunta guía aclaratoria y hasta 4 respuestas rápidas sugeridas
    para que JARVIS ayude al usuario a obtener resultados cada vez más exactos.
    """
    dia_key = ctx.get('dia_key')
    h_ini = ctx.get('h_ini')
    area_cod = ctx.get('area_cod')
    vinc_cod = ctx.get('vinc_cod')
    op_horas = ctx.get('op_horas')
    tipo_esp = ctx.get('tipo_espacio')
    cap_min = ctx.get('cap_min')
    malla_num = ctx.get('malla_num')
    semestre_num = ctx.get('semestre_num')
    rol_manual = ctx.get('rol_manual', '')

    otro_dia_chip = '¿Y el martes?' if dia_key != 'martes' else '¿Y el miércoles?'
    otro_dia_disp = '¿El martes de 8 a 10?' if dia_key != 'martes' else '¿El miércoles de 8 a 10?'

    if intent_res == 'disponibilidad_profesores':
        if not dia_key and not h_ini:
            return (
                'Para darte un listado más exacto, ¿para qué día, franja horaria o área necesitas el profesor?',
                ['¿El lunes de 8 a 10?', '¿El martes de 14 a 16?', 'Solo de Ciencias Exactas', 'Solo de Ciencias Naturales'],
            )
        if not area_cod:
            sug = ['Solo de Ciencias Exactas', 'Solo de Ciencias Naturales']
            if op_horas is None:
                sug.append('Y con menos de 20 horas')
            sug.append(otro_dia_chip)
            return (
                '¿Deseas filtrar estos profesores disponibles por área, tope de horas o consultar otro día?',
                sug[:4],
            )
        sug = [otro_dia_chip, '¿Y en la tarde?']
        if op_horas is None:
            sug.append('Y con menos de 20 horas')
        if not vinc_cod:
            sug.append('Solo TC Planta')
        return (
            '¿Quieres afinar aún más por vinculación, tope de horas o probar otra franja?',
            sug[:4],
        )

    if intent_res == 'espacios_disponibles':
        if not dia_key or not h_ini:
            return (
                'Para ser más exacto, ¿para qué día, franja horaria o capacidad mínima necesitas el espacio?',
                ['El lunes de 8 a 10', 'Para 40 estudiantes', 'Solo laboratorios', 'Solo aulas'],
            )
        sug = []
        if cap_min is None:
            sug.append('Para 40 estudiantes')
        if tipo_esp != 'laboratorio':
            sug.append('Solo laboratorios')
        if tipo_esp != 'aula':
            sug.append('Solo aulas')
        sug.append(otro_dia_chip)
        return (
            '¿Deseas filtrar estos espacios por capacidad mínima, tipo o consultar otro día?',
            sug[:4],
        )

    if intent_res == 'horarios':
        if not h_ini:
            sug = ['De 8 a 10', 'En la tarde']
            if not area_cod:
                sug.append('Solo de Ciencias Exactas')
            if not semestre_num:
                sug.append('Semestre 1')
            return (
                '¿Quieres acotar estos horarios a una franja horaria, área o semestre específico?',
                sug[:4],
            )
        sug = [otro_dia_chip]
        if not area_cod:
            sug.extend(['Solo de Ciencias Exactas', 'Solo de Ciencias Naturales'])
        if not malla_num:
            sug.append('Solo Malla 22')
        return (
            '¿Deseas filtrar este horario por área, malla o cambiar de día?',
            sug[:4],
        )

    if intent_res == 'horas_profesores':
        sug = []
        if not area_cod:
            sug.extend(['Solo de Ciencias Exactas', 'Solo de Ciencias Naturales'])
        if not vinc_cod:
            sug.append('Solo TC Planta')
        sug.append('Y menores a 16 horas')
        return (
            '¿Quieres afinar este listado por área, vinculación o un tope diferente de horas?',
            sug[:4],
        )

    if intent_res == 'profesor_detalle':
        return (
            '¿Qué más deseas verificar sobre este profesor en el mismo hilo?',
            ['¿Está disponible el lunes de 8 a 10?', '¿Está disponible el martes de 14 a 16?', '¿Tiene clase el viernes?'],
        )

    if intent_res == 'espacio_detalle':
        return (
            '¿Deseas comprobar la disponibilidad puntual de este espacio en un día u horario?',
            ['¿Está disponible el lunes de 8 a 10?', '¿Está disponible el miércoles de 10 a 12?', '¿Y el viernes?'],
        )

    if intent_res == 'cursos_programa':
        sug = ['¿Y sus horarios?']
        if not malla_num:
            sug.append('Solo Malla 22')
        if not semestre_num:
            sug.append('Semestre 1')
        sug.append('Crea un informe en PDF de ese programa')
        return (
            '¿Deseas filtrar por malla/semestre, ver los horarios de este programa o generar su informe PDF?',
            sug[:4],
        )

    if intent_res == 'cursos_catalogo':
        return (
            '¿Quieres ver quién dicta este curso o qué profesores tienen disponibilidad para orientarlo?',
            ['¿Quién lo dicta?', '¿A qué profesores se les puede asignar el lunes de 8 a 10?', 'Solo Malla 22'],
        )

    if intent_res == 'informe_pdf':
        coord_actual = ctx.get('coordinacion', '')
        sug = []
        if coord_actual != Asignacion.AREA_EXACTAS:
            sug.append('Informe de Ciencias Exactas')
        if coord_actual != Asignacion.AREA_NATURALES:
            sug.append('Informe de Ciencias Naturales')
        if coord_actual != Asignacion.AREA_LABORATORIOS:
            sug.append('Informe de Laboratorios')
        sug.append('Crea un informe ejecutivo general en PDF')
        return (
            '¿Deseas generar también el informe PDF enfocado en una coordinación específica o en otro periodo?',
            sug[:4],
        )

    if intent_res == 'manual_usuario':
        from .manual_pdf import ROLES_MANUAL_ORDEN
        sug = [f'Manual del rol {nom}' for cod_r, nom in ROLES_MANUAL_ORDEN if cod_r != rol_manual][:4]
        return (
            '¿Deseas descargar el manual de usuario de algún otro rol del sistema?',
            sug,
        )

    if intent_res == 'funciones_adicionales':
        sug = []
        if not area_cod:
            sug.extend(['Solo de Ciencias Exactas', 'Solo de Ciencias Naturales'])
        sug.extend(['Profesores con menos de 24 horas', 'Crea un informe ejecutivo en PDF'])
        return (
            '¿Deseas filtrar Funciones Adicionales por área o revisar profesores con margen libre?',
            sug[:4],
        )

    if intent_res == 'cumpleanos':
        return (
            '¿Quieres consultar los cumpleaños de otro mes o filtrarlos por área?',
            ['¿Y este mes?', '¿Y el próximo mes?', 'Solo de Ciencias Exactas', 'Solo de Ciencias Naturales'],
        )

    if intent_res == 'sin_salon':
        return (
            '¿Deseas filtrar los bloques sin salón por día o buscar aulas libres para asignarlos?',
            ['Solo el lunes', 'Solo el martes', 'Aulas disponibles el lunes de 8 a 10'],
        )

    if intent_res == 'resumen':
        return (
            'Para darte una respuesta más exacta, ¿qué tema específico deseas consultar ahora?',
            [
                '¿A qué profesores se les puede asignar un curso el lunes de 8 a 10?',
                'Profesores con menos de 24 horas',
                'Aulas disponibles el lunes de 8 a 10',
                'Manual de usuario en PDF',
            ],
        )

    return '', []


def _extraer_espacio_filtros(q_norm, q_raw_norm):
    tipo_espacio = ''
    if re.search(r'\bLABORATORIO|\bLABS?\b', q_norm) and not re.search(r'\bAULA|\bSALON', q_norm):
        tipo_espacio = EspacioFisico.TIPO_LABORATORIO
    elif re.search(r'\bAULA|\bSALON', q_norm) and not re.search(r'\bLABORATORIO|\bLABS?\b', q_norm):
        tipo_espacio = EspacioFisico.TIPO_AULA

    m_cap = re.search(
        r'(?:CAPACIDAD(?:\s+MINIMA|\s+MAYOR(?:\s+A|\s+DE)?|\s+DE|\s*>=)?|PARA)\s+(\d+)\s*(?:ESTUDIANTE|PERSONA|ALUMNO|PUESTO)?',
        q_raw_norm,
    )
    cap_min = int(m_cap.group(1)) if m_cap else None

    sede_obj = None
    for s in Sede.objects.filter(activa=True):
        if normalizar_nombre(s.nombre) in q_norm:
            sede_obj = s
            break
    return tipo_espacio, cap_min, sede_obj


def _construir_contexto_turno(
    intent,
    *,
    periodo='',
    periodo_explicito=False,
    dia_key=None,
    dia_lbl=None,
    h_ini=None,
    h_fin=None,
    horario_lbl='',
    tiene_hora_num=False,
    area_cod='',
    area_lbl='',
    coordinacion='',
    vinc_cod='',
    vinc_lbl='',
    form_cod='',
    form_lbl='',
    mes_num=None,
    mes_lbl='',
    malla_num='',
    semestre_num=None,
    op_horas=None,
    val_horas=None,
    prof_encontrado=None,
    espacio_encontrado=None,
    programa_encontrado=None,
    cursos_encontrados=None,
    tipo_espacio='',
    cap_min=None,
    sede_obj=None,
    consulta_disp_prof=False,
    rol_manual='',
):
    return {
        'intent': intent,
        'periodo': periodo or '',
        'periodo_explicito': bool(periodo_explicito),
        'dia_key': dia_key,
        'dia_lbl': dia_lbl,
        'h_ini': _time_a_str(h_ini),
        'h_fin': _time_a_str(h_fin),
        'horario_lbl': horario_lbl or '',
        'tiene_hora_num': bool(tiene_hora_num),
        'area_cod': area_cod or '',
        'area_lbl': area_lbl or '',
        'coordinacion': coordinacion or _coordinacion_desde_area(area_cod),
        'vinc_cod': vinc_cod or '',
        'vinc_lbl': vinc_lbl or '',
        'form_cod': form_cod or '',
        'form_lbl': form_lbl or '',
        'mes_num': mes_num,
        'mes_lbl': mes_lbl or '',
        'malla_num': malla_num or '',
        'semestre_num': semestre_num,
        'op_horas': op_horas,
        'val_horas': _serializar_val_horas(op_horas, val_horas),
        'profesor_id': prof_encontrado.pk if prof_encontrado else None,
        'profesor_nombre': prof_encontrado.nombres if prof_encontrado else '',
        'espacio_id': espacio_encontrado.pk if espacio_encontrado else None,
        'espacio_nombre': espacio_encontrado.nombre if espacio_encontrado else '',
        'programa_id': programa_encontrado.pk if programa_encontrado else None,
        'programa_nombre': programa_encontrado.nombre if programa_encontrado else '',
        'curso_ids': [c.pk for c in (cursos_encontrados or [])[:15]],
        'curso_nombre': cursos_encontrados[0].nombre if cursos_encontrados else '',
        'tipo_espacio': tipo_espacio or '',
        'cap_min': cap_min,
        'sede_id': sede_obj.pk if sede_obj else None,
        'consulta_disp_prof': bool(consulta_disp_prof),
        'rol_manual': rol_manual or '',
    }


def _ordenar_asignaciones_crono(asigs):
    return sorted(
        asigs,
        key=lambda a: (DIA_ORDEN_MAP.get(a.dia_semana, 99), a.hora_inicio, a.profesor.nombres),
    )


def responder_pregunta_chat(pregunta_raw, periodo_ui='', usuario=None, historial=None):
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
        'contexto_usado': '...' (opcional, si continuó el hilo anterior),
        '_contexto': {...} (metadatos internos del turno para conservar hasta 3 consultas),
      }
    """
    pregunta = (pregunta_raw or '').strip()
    periodo_activo = ConfiguracionSistema.get_periodo_activo()
    periodo_base = periodo_ui if periodo_ui is not None else periodo_activo
    puede_asignar = bool(getattr(usuario, 'puede_asignar', True)) if usuario is not None else True
    puede_editar_func = bool(getattr(usuario, 'puede_editar_funciones_adicionales', True)) if usuario is not None else True
    historial_valido = [h for h in (historial or []) if isinstance(h, dict) and isinstance(h.get('contexto'), dict)][-MAX_HISTORIAL_CHAT:]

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
    periodo_expl, periodo_fue_explicito = _extraer_periodo_explicito(q_raw_norm)
    periodo = periodo_expl if periodo_fue_explicito else periodo_base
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
    tipo_espacio, cap_min, sede_obj = _extraer_espacio_filtros(q_norm, q_raw_norm)

    # Intenciones clave (extraídas de la pregunta actual antes de evaluar historial)
    es_por_asignar_espacio = bool(
        re.search(r'SIN\s+(?:AULA|SALON|ESPACIO)|POR\s+ASIGNAR|ASIGNAR\s+(?:UN\s+|EL\s+)?(?:AULA|SALON|ESPACIO)', q_norm)
    )
    menciona_profesor = bool(re.search(r'\b(PROFESOR|PROFESORES|DOCENTE|DOCENTES)\b', q_norm))
    menciona_profesor_plural = bool(re.search(r'\b(PROFESORES|DOCENTES)\b', q_norm))
    habla_de_espacios = bool(re.search(r'\b(AULA|AULAS|SALON|SALONES|LABORATORIO|LABORATORIOS|LAB|LABS|ESPACIO|ESPACIOS)\b', q_norm))
    es_horario_de_labs = bool(re.search(r'(?:HORARIOS?|CLASES?)\s+(?:DE\s+|EN\s+)?LABORATORIO', q_norm))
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
    pide_informe_pdf = bool(
        re.search(
            r'\b(INFORME|INFORMES)\b|'
            r'(?:CREA|CREAR|GENERA|GENERAR|ELABORA|ELABORAR|HAZ|HAZME|HACER|PREPARA|PREPARAR|REDACTA|REDACTAR|ARMA|ARMAR|DESCARGA|DESCARGAR)\s+'
            r'(?:UN\s+|EL\s+)?(?:INFORME|DOCUMENTO\s+EJECUTIVO|REPORTE\s+EJECUTIVO)',
            q_norm,
        )
    )
    pide_manual_pdf = bool(
        re.search(
            r'\b(MANUAL|MANUALES|INSTRUCTIVO|GUIA\s+DE\s+USO|GUIA\s+DEL\s+USUARIO|COMO\s+USAR\s+EL\s+SISTEMA|COMO\s+FUNCIONA\s+EL\s+SISTEMA)\b',
            q_norm,
        )
    )
    rol_manual_expl = _extraer_rol_manual(q_norm)
    pide_cruces = bool(re.search(r'\bCRUCE|CRUCES|SOLAPAM|CONFLICTO', q_norm))
    pide_sin_salon = bool(
        re.search(r'SIN\s+(?:AULA|SALON|ESPACIO)|POR\s+ASIGNAR|PENDIENTE(?:S)?\s+(?:DE\s+)?(?:AULA|SALON)', q_norm)
        and not pide_profesores_asignar
    )
    pide_provisionales = bool(re.search(r'POR\s+CONTRATAR|PROVISIONAL|PROFESOR\s+NUEVO', q_norm))
    pide_cumpleanos = bool(re.search(r'CUMPLEAN|CUMPLE\s+ANOS|FECHA\s+DE\s+NACIMIENTO', q_norm))
    pide_funciones = bool(re.search(r'FUNCION(?:ES)?\s+ADICIONAL|OTRAS\s+ACTIVIDAD|ESTUDIANTES?\s+PROYECTAD', q_norm))
    pide_reportes = bool(re.search(r'\b(REPORTE|REPORTES|DESCARGA|DESCARGAR|EXPORTAR|EXCEL|PDF)\b', q_norm))
    pide_listado_horas = bool(
        op_horas is not None
        or re.search(r'CARGA\s+HORARIA|CANTIDAD\s+DE\s+HORA|HORAS\s+ASIGNADAS|RANKING\s+DE\s+HORAS', q_norm)
    )
    pide_resumen_general = bool(re.search(r'\b(RESUMEN|GENERAL|KPIS?|ESTADISTICAS?|ESTADO\s+ACTUAL|PANORAMA)\b', q_norm))
    pide_disp_palabra = bool(re.search(r'DISPONIBIL|DISPONIBLE|LIBRE(?:S)?|QUIEN(?:ES)?\s+PUEDE|CUPO', q_norm))
    pide_lista_programas = bool(re.search(r'\b(?:QUE|CUALES|LISTADO\s+DE|LISTA\s+DE|MOSTRAR|MUESTRAME|VER)\s+PROGRAMAS\b', q_norm))
    pide_cursos_palabra = bool(re.search(r'\b(CURSO|CURSOS|MATERIA|MATERIAS|CODIGO|CODIGOS)\b', q_norm))

    # Entidades específicas mencionadas
    prof_encontrado = _buscar_profesor_en_pregunta(q_norm)
    espacio_encontrado = _buscar_espacio_en_pregunta(q_norm)
    programa_encontrado = _buscar_programa_en_pregunta(q_norm)
    cursos_encontrados = _buscar_cursos_en_pregunta(q_norm, programa_filtrar=programa_encontrado)

    # =========================================================================
    # CONTINUIDAD CONVERSACIONAL (HISTORIAL DE MÁXIMO 3 CONSULTAS EN EL MISMO HILO)
    # =========================================================================
    contexto_usado = ''
    intent_heredado = ''
    coord_inf_heredada = ''
    forzar_consulta_disp_prof = False

    if historial_valido:
        ultimo_ctx = historial_valido[-1]['contexto']
        prev_intent = ultimo_ctx.get('intent', '')
        tiene_ref_hilo = bool(_REF_HILO_RE.search(q_norm))
        tiene_conector = bool(_CONECTOR_CONT_RE.search(q_norm))
        palabras_q = q_norm.split()
        es_pregunta_corta = len(palabras_q) <= 8

        algun_filtro_nuevo = any([
            dia_key is not None,
            h_ini is not None,
            bool(area_cod),
            bool(vinc_cod),
            bool(form_cod),
            mes_num is not None,
            bool(malla_num),
            semestre_num is not None,
            op_horas is not None,
            periodo_fue_explicito,
            bool(tipo_espacio),
            cap_min is not None,
            sede_obj is not None,
            programa_encontrado is not None,
            bool(cursos_encontrados),
            bool(rol_manual_expl),
        ])

        tiene_nuevo_tema_explicito = any([
            pide_cruces and prev_intent != 'cruces',
            pide_sin_salon and prev_intent != 'sin_salon',
            pide_provisionales and prev_intent != 'provisionales',
            pide_cumpleanos and prev_intent != 'cumpleanos',
            pide_funciones and prev_intent not in ('funciones_adicionales', 'manual_usuario'),
            pide_informe_pdf and prev_intent != 'informe_pdf',
            pide_manual_pdf and prev_intent != 'manual_usuario',
            pide_reportes and not pide_informe_pdf and not pide_manual_pdf and prev_intent != 'reportes',
            pide_resumen_general,
            pide_lista_programas,
            pide_profesores_asignar and prev_intent not in ('disponibilidad_profesores', 'profesor_detalle'),
            (habla_de_espacios and not re.search(r'\bHORAS\s+AULA\b', q_norm) and not es_horario_de_labs
             and prev_intent not in ('espacios_disponibles', 'espacio_detalle', 'manual_usuario', 'informe_pdf')),
            (menciona_profesor and not tiene_ref_hilo and not tiene_conector
             and prev_intent not in ('disponibilidad_profesores', 'horas_profesores', 'directorio_profesores', 'profesor_detalle')),
        ])

        def _heredar_periodo(ctx_src):
            nonlocal periodo, periodo_lbl, periodo_fue_explicito
            if not periodo_fue_explicito and ctx_src.get('periodo_explicito'):
                periodo = ctx_src.get('periodo', '')
                periodo_lbl = periodo or 'Todos los periodos'
                periodo_fue_explicito = True

        # --- A. Continuación cruzada sobre un PROFESOR específico del hilo ---
        if (
            not prof_encontrado
            and not espacio_encontrado
            and not menciona_profesor_plural
            and not pide_lista_programas
            and not pide_cruces
            and not pide_provisionales
            and not pide_informe_pdf
            and not pide_manual_pdf
            and not pide_reportes
            and not pide_resumen_general
            and (prev_intent == 'profesor_detalle' or (tiene_ref_hilo and _buscar_en_historial(historial_valido, 'profesor_id')[0]))
        ):
            prev_pid, ctx_p = _buscar_en_historial(historial_valido, 'profesor_id')
            pide_horario_general_plural = bool(
                re.search(r'\b(?:LOS\s+HORARIOS|HORARIOS\s+DEL|HORARIOS\s+DE\s+LA|CLASES\s+DEL|CLASES\s+DE\s+LA)\b', q_norm)
            ) and not tiene_ref_hilo
            pide_horario_del_prof = bool(
                re.search(r'\b(?:QUE\s+CLASES?\s+TIENE|TIENE\s+CLASES?|SU\s+HORARIO|SUS\s+(?:HORARIOS|CLASES)|QUE\s+DICTA|QUE\s+ORIENTA)\b', q_norm)
            )
            pregunta_sobre_prof = (not pide_horario_general_plural) and (
                tiene_ref_hilo
                or tiene_conector
                or pide_disp_palabra
                or pide_horario_del_prof
                or pide_cumpleanos
                or pide_funciones
                or bool(re.search(r'CUANTAS?\s+HORAS?|CARGA|CORREO|TELEFONO|CELULAR|ESPECIALIDAD|CUMPLE|OTRAS\s+ACTIVIDAD', q_norm))
                or (algun_filtro_nuevo and not pide_horarios and not habla_de_espacios and not programa_encontrado and not cursos_encontrados)
            )
            if prev_pid and pregunta_sobre_prof and not (habla_de_espacios and not tiene_ref_hilo):
                p_obj = Profesor.objects.filter(pk=prev_pid).first()
                if p_obj:
                    prof_encontrado = p_obj
                    _heredar_periodo(ctx_p)
                    # Si solo cambió día o solo cambió franja horaria, heredar el complemento
                    if dia_key and not h_ini and ctx_p.get('h_ini') and ctx_p.get('h_fin'):
                        h_ini = _str_a_time(ctx_p['h_ini'])
                        h_fin = _str_a_time(ctx_p['h_fin'])
                        horario_lbl = ctx_p.get('horario_lbl', '')
                        tiene_hora_num = bool(ctx_p.get('tiene_hora_num'))
                        forzar_consulta_disp_prof = bool(ctx_p.get('consulta_disp_prof'))
                    elif h_ini and not dia_key and ctx_p.get('dia_key'):
                        dia_key = ctx_p['dia_key']
                        dia_lbl = ctx_p.get('dia_lbl')
                        forzar_consulta_disp_prof = bool(ctx_p.get('consulta_disp_prof'))
                    contexto_usado = f"Profesor: {p_obj.nombres}"

        # --- B. Continuación cruzada sobre un SALÓN / LABORATORIO específico del hilo ---
        if (
            not contexto_usado
            and not prof_encontrado
            and not espacio_encontrado
            and not menciona_profesor
            and not pide_cruces
            and not pide_provisionales
            and not pide_informe_pdf
            and not pide_manual_pdf
            and not pide_reportes
            and not pide_resumen_general
            and (prev_intent == 'espacio_detalle' or (tiene_ref_hilo and _buscar_en_historial(historial_valido, 'espacio_id')[0]))
        ):
            prev_eid, ctx_e = _buscar_en_historial(historial_valido, 'espacio_id')
            habla_esp_plural = bool(re.search(r'\b(AULAS|SALONES|LABORATORIOS|LABS|ESPACIOS)\b', q_norm))
            pide_hor_gen_esp = bool(
                re.search(r'\b(?:LOS\s+HORARIOS|HORARIOS\s+DEL|HORARIOS\s+DE\s+LA|CLASES\s+DEL|CLASES\s+DE\s+LA)\b', q_norm)
            ) and not tiene_ref_hilo
            if prev_eid and not habla_esp_plural and not pide_hor_gen_esp and (tiene_ref_hilo or tiene_conector or pide_disp_palabra or (dia_key and not pide_horarios) or (h_ini and not pide_horarios) or periodo_fue_explicito):
                e_obj = EspacioFisico.objects.select_related('sede').filter(pk=prev_eid, activo=True).first()
                if e_obj:
                    espacio_encontrado = e_obj
                    _heredar_periodo(ctx_e)
                    if dia_key and not h_ini and ctx_e.get('h_ini') and ctx_e.get('h_fin'):
                        h_ini = _str_a_time(ctx_e['h_ini'])
                        h_fin = _str_a_time(ctx_e['h_fin'])
                        horario_lbl = ctx_e.get('horario_lbl', '')
                    elif h_ini and not dia_key and ctx_e.get('dia_key'):
                        dia_key = ctx_e['dia_key']
                        dia_lbl = ctx_e.get('dia_lbl')
                    contexto_usado = f"Espacio: {e_obj.nombre}"

        # --- C. Continuación cruzada hacia INFORME PDF desde el hilo (programa o coordinación) ---
        if not contexto_usado and pide_informe_pdf:
            pide_general_explicito = bool(re.search(r'\b(GENERAL|COMPLETO|TODOS|DEPARTAMENTO)\b', q_norm))
            coord_actual = ''
            if re.search(r'\bEXACTAS\b', q_norm):
                coord_actual = Asignacion.AREA_EXACTAS
            elif re.search(r'\bNATURALES\b', q_norm):
                coord_actual = Asignacion.AREA_NATURALES
            elif re.search(r'\bLABORATORIOS?\b', q_norm) and not re.search(r'\bAULAS?\s+Y\s+LABORATORIOS?\b', q_norm):
                coord_actual = Asignacion.AREA_LABORATORIOS

            if not programa_encontrado and not coord_actual and not pide_general_explicito:
                if prev_intent == 'informe_pdf' or tiene_ref_hilo or (tiene_conector and es_pregunta_corta):
                    prev_prog_id, ctx_pr = _buscar_en_historial(historial_valido, 'programa_id')
                    prev_coord, ctx_co = _buscar_en_historial(historial_valido, 'coordinacion')
                    if prev_intent == 'informe_pdf':
                        _heredar_periodo(ultimo_ctx)
                        if ultimo_ctx.get('programa_id'):
                            programa_encontrado = Programa.objects.filter(pk=ultimo_ctx['programa_id'], activo=True).first()
                        elif ultimo_ctx.get('coordinacion'):
                            coord_inf_heredada = ultimo_ctx['coordinacion']
                        if programa_encontrado or coord_inf_heredada or periodo_fue_explicito:
                            contexto_usado = 'Informe ejecutivo PDF'
                    elif prev_prog_id:
                        programa_encontrado = Programa.objects.filter(pk=prev_prog_id, activo=True).first()
                        if programa_encontrado:
                            _heredar_periodo(ctx_pr)
                            contexto_usado = f"Programa: {programa_encontrado.nombre}"
                    elif prev_coord:
                        coord_inf_heredada = prev_coord
                        _heredar_periodo(ctx_co)
                        contexto_usado = f"Coordinación: {dict(Asignacion.AREA_CHOICES).get(prev_coord, prev_coord)}"

        # --- D. Continuación cruzada hacia HORARIOS o DISPONIBILIDAD usando PROGRAMA o CURSO del hilo ---
        if not contexto_usado and (tiene_ref_hilo or (tiene_conector and es_pregunta_corta)):
            if not programa_encontrado and (pide_horarios or pide_cursos_palabra or malla_num or semestre_num):
                prev_prog_id, ctx_pr = _buscar_en_historial(historial_valido, 'programa_id')
                if prev_prog_id and not cursos_encontrados:
                    programa_encontrado = Programa.objects.filter(pk=prev_prog_id, activo=True).first()
                    if programa_encontrado:
                        _heredar_periodo(ctx_pr)
                        if not malla_num and ctx_pr.get('malla_num'):
                            malla_num = ctx_pr['malla_num']
                        if not semestre_num and ctx_pr.get('semestre_num'):
                            semestre_num = ctx_pr['semestre_num']
                        contexto_usado = f"Programa: {programa_encontrado.nombre}"
            if not cursos_encontrados and (pide_horarios or pide_profesores_asignar):
                prev_cids, ctx_cu = _buscar_en_historial(historial_valido, 'curso_ids')
                if prev_cids and not programa_encontrado:
                    cursos_encontrados = list(Materia.objects.select_related('programa').filter(pk__in=prev_cids, activo=True))
                    if cursos_encontrados:
                        _heredar_periodo(ctx_cu)
                        contexto_usado = f"Curso: {cursos_encontrados[0].nombre}"

        # --- E. Refinamiento dentro del MISMO HILO (mismo intent que la consulta inmediatamente anterior) ---
        if (
            not contexto_usado
            and not tiene_nuevo_tema_explicito
            and not prof_encontrado
            and not espacio_encontrado
            and prev_intent in (
                'disponibilidad_profesores', 'espacios_disponibles', 'horarios',
                'horas_profesores', 'cursos_programa', 'cursos_catalogo',
                'cumpleanos', 'funciones_adicionales', 'directorio_profesores',
                'informe_pdf', 'manual_usuario', 'sin_salon',
            )
            and (tiene_conector or tiene_ref_hilo or (algun_filtro_nuevo and es_pregunta_corta))
        ):
            def _heredar_dia_y_hora(ctx_src):
                nonlocal dia_key, dia_lbl, h_ini, h_fin, horario_lbl, tiene_hora_num
                if not dia_key and ctx_src.get('dia_key'):
                    dia_key = ctx_src['dia_key']
                    dia_lbl = ctx_src.get('dia_lbl')
                if not h_ini and ctx_src.get('h_ini') and ctx_src.get('h_fin'):
                    h_ini = _str_a_time(ctx_src['h_ini'])
                    h_fin = _str_a_time(ctx_src['h_fin'])
                    horario_lbl = ctx_src.get('horario_lbl', '')
                    tiene_hora_num = bool(ctx_src.get('tiene_hora_num'))

            def _heredar_filtros_prof(ctx_src):
                nonlocal area_cod, area_lbl, vinc_cod, vinc_lbl, form_cod, form_lbl
                if not area_cod and ctx_src.get('area_cod'):
                    area_cod = ctx_src['area_cod']
                    area_lbl = ctx_src.get('area_lbl', '')
                if not vinc_cod and ctx_src.get('vinc_cod'):
                    vinc_cod = ctx_src['vinc_cod']
                    vinc_lbl = ctx_src.get('vinc_lbl', '')
                if not form_cod and ctx_src.get('form_cod'):
                    form_cod = ctx_src['form_cod']
                    form_lbl = ctx_src.get('form_lbl', '')

            if prev_intent == 'disponibilidad_profesores' and not pide_horarios and not pide_cursos_palabra:
                intent_heredado = 'disponibilidad_profesores'
                _heredar_periodo(ultimo_ctx)
                _heredar_dia_y_hora(ultimo_ctx)
                _heredar_filtros_prof(ultimo_ctx)
                if op_horas is None and ultimo_ctx.get('op_horas'):
                    op_horas = ultimo_ctx['op_horas']
                    val_horas = _deserializar_val_horas(op_horas, ultimo_ctx.get('val_horas'))
                if not cursos_encontrados and ultimo_ctx.get('curso_ids'):
                    cursos_encontrados = list(Materia.objects.select_related('programa').filter(pk__in=ultimo_ctx['curso_ids'], activo=True))
                contexto_usado = _etiqueta_intent(prev_intent)

            elif prev_intent == 'espacios_disponibles' and not pide_horarios and not menciona_profesor:
                intent_heredado = 'espacios_disponibles'
                _heredar_periodo(ultimo_ctx)
                _heredar_dia_y_hora(ultimo_ctx)
                if not tipo_espacio and ultimo_ctx.get('tipo_espacio'):
                    tipo_espacio = ultimo_ctx['tipo_espacio']
                if cap_min is None and ultimo_ctx.get('cap_min') is not None:
                    cap_min = ultimo_ctx['cap_min']
                if sede_obj is None and ultimo_ctx.get('sede_id'):
                    sede_obj = Sede.objects.filter(pk=ultimo_ctx['sede_id'], activa=True).first()
                contexto_usado = _etiqueta_intent(prev_intent)

            elif prev_intent == 'horarios' and not pide_cursos_palabra and not pide_disp_palabra:
                intent_heredado = 'horarios'
                _heredar_periodo(ultimo_ctx)
                _heredar_dia_y_hora(ultimo_ctx)
                if not area_cod and ultimo_ctx.get('area_cod'):
                    area_cod = ultimo_ctx['area_cod']
                    area_lbl = ultimo_ctx.get('area_lbl', '')
                if not programa_encontrado and ultimo_ctx.get('programa_id') and not cursos_encontrados:
                    programa_encontrado = Programa.objects.filter(pk=ultimo_ctx['programa_id'], activo=True).first()
                if not cursos_encontrados and ultimo_ctx.get('curso_ids') and not programa_encontrado:
                    cursos_encontrados = list(Materia.objects.select_related('programa').filter(pk__in=ultimo_ctx['curso_ids'], activo=True))
                if not malla_num and ultimo_ctx.get('malla_num'):
                    malla_num = ultimo_ctx['malla_num']
                if not semestre_num and ultimo_ctx.get('semestre_num'):
                    semestre_num = ultimo_ctx['semestre_num']
                contexto_usado = _etiqueta_intent(prev_intent)

            elif prev_intent == 'horas_profesores' and not pide_horarios and not pide_disp_palabra:
                intent_heredado = 'horas_profesores'
                _heredar_periodo(ultimo_ctx)
                _heredar_filtros_prof(ultimo_ctx)
                if op_horas is None and ultimo_ctx.get('op_horas'):
                    op_horas = ultimo_ctx['op_horas']
                    val_horas = _deserializar_val_horas(op_horas, ultimo_ctx.get('val_horas'))
                contexto_usado = _etiqueta_intent(prev_intent)

            elif prev_intent in ('cursos_programa', 'cursos_catalogo') and not pide_horarios and not pide_disp_palabra and not menciona_profesor:
                # Si mencionó un nuevo curso sin conector, es búsqueda nueva; si refinó malla/semestre/programa, continúa
                if not cursos_encontrados or tiene_conector or tiene_ref_hilo:
                    intent_heredado = prev_intent
                    _heredar_periodo(ultimo_ctx)
                    if not programa_encontrado and ultimo_ctx.get('programa_id'):
                        programa_encontrado = Programa.objects.filter(pk=ultimo_ctx['programa_id'], activo=True).first()
                    if not malla_num and ultimo_ctx.get('malla_num'):
                        malla_num = ultimo_ctx['malla_num']
                    if not semestre_num and ultimo_ctx.get('semestre_num'):
                        semestre_num = ultimo_ctx['semestre_num']
                    contexto_usado = (
                        f"Programa: {programa_encontrado.nombre}"
                        if programa_encontrado else _etiqueta_intent(prev_intent)
                    )

            elif prev_intent == 'cumpleanos' and (mes_num is not None or area_cod or tiene_conector or tiene_ref_hilo):
                intent_heredado = 'cumpleanos'
                if not area_cod and ultimo_ctx.get('area_cod'):
                    area_cod = ultimo_ctx['area_cod']
                    area_lbl = ultimo_ctx.get('area_lbl', '')
                if mes_num is None and ultimo_ctx.get('mes_num') and not re.search(r'\bHOY\b|\bTODOS\b', q_norm):
                    mes_num = ultimo_ctx['mes_num']
                    mes_lbl = ultimo_ctx.get('mes_lbl', '')
                contexto_usado = _etiqueta_intent(prev_intent)

            elif prev_intent == 'funciones_adicionales' and not pide_horarios:
                intent_heredado = 'funciones_adicionales'
                _heredar_periodo(ultimo_ctx)
                _heredar_filtros_prof(ultimo_ctx)
                contexto_usado = _etiqueta_intent(prev_intent)

            elif prev_intent == 'directorio_profesores' and not pide_horarios and not pide_disp_palabra:
                intent_heredado = 'directorio_profesores'
                _heredar_periodo(ultimo_ctx)
                _heredar_filtros_prof(ultimo_ctx)
                contexto_usado = _etiqueta_intent(prev_intent)

            elif prev_intent == 'informe_pdf' and (periodo_fue_explicito or area_cod or programa_encontrado or re.search(r'\bLABORATORIOS?\b', q_norm)):
                intent_heredado = 'informe_pdf'
                _heredar_periodo(ultimo_ctx)
                # Si especificó nuevo programa, no arrastrar coordinación previa; y viceversa
                if not programa_encontrado and not area_cod and not re.search(r'\bLABORATORIOS?\b', q_norm):
                    if ultimo_ctx.get('programa_id'):
                        programa_encontrado = Programa.objects.filter(pk=ultimo_ctx['programa_id'], activo=True).first()
                    elif ultimo_ctx.get('coordinacion'):
                        coord_inf_heredada = ultimo_ctx['coordinacion']
                contexto_usado = _etiqueta_intent(prev_intent)

            elif prev_intent == 'manual_usuario' and rol_manual_expl:
                intent_heredado = 'manual_usuario'
                contexto_usado = _etiqueta_intent(prev_intent)

            elif prev_intent == 'sin_salon' and (dia_key or periodo_fue_explicito):
                intent_heredado = 'sin_salon'
                _heredar_periodo(ultimo_ctx)
                if not dia_key and ultimo_ctx.get('dia_key'):
                    dia_key = ultimo_ctx['dia_key']
                    dia_lbl = ultimo_ctx.get('dia_lbl')
                contexto_usado = _etiqueta_intent(prev_intent)

    def _finalizar(resp, intent_res, **extra_ctx):
        if contexto_usado:
            resp['contexto_usado'] = contexto_usado
        ctx_kwargs = {
            'periodo': periodo,
            'periodo_explicito': periodo_fue_explicito,
            'dia_key': dia_key,
            'dia_lbl': dia_lbl,
            'h_ini': h_ini,
            'h_fin': h_fin,
            'horario_lbl': horario_lbl,
            'tiene_hora_num': tiene_hora_num,
            'area_cod': area_cod,
            'area_lbl': area_lbl,
            'vinc_cod': vinc_cod,
            'vinc_lbl': vinc_lbl,
            'form_cod': form_cod,
            'form_lbl': form_lbl,
            'mes_num': mes_num,
            'mes_lbl': mes_lbl,
            'malla_num': malla_num,
            'semestre_num': semestre_num,
            'op_horas': op_horas,
            'val_horas': val_horas,
            'prof_encontrado': prof_encontrado,
            'espacio_encontrado': espacio_encontrado,
            'programa_encontrado': programa_encontrado,
            'cursos_encontrados': cursos_encontrados,
            'tipo_espacio': tipo_espacio,
            'cap_min': cap_min,
            'sede_obj': sede_obj,
        }
        ctx_kwargs.update(extra_ctx)
        ctx_dict = _construir_contexto_turno(intent_res, **ctx_kwargs)
        resp['_contexto'] = ctx_dict
        if not resp.get('pregunta_guia'):
            p_guia, p_sugs = _construir_preguntas_precision(intent_res, ctx_dict, resp)
            if p_guia:
                resp['pregunta_guia'] = p_guia
            if p_sugs:
                resp['preguntas_sugeridas'] = p_sugs
        return resp

    # =========================================================================
    # 0A. MANUAL DE USUARIO DETALLADO EN PDF SEGÚN ROL
    # =========================================================================
    if pide_manual_pdf or intent_heredado == 'manual_usuario':
        from urllib.parse import urlencode
        from .manual_pdf import obtener_definicion_manual_rol, resolver_rol_usuario

        rol_obj = rol_manual_expl or resolver_rol_usuario(usuario)
        perfil_man = obtener_definicion_manual_rol(rol_obj)
        manual_url = f"{reverse('dashboard:manual_pdf')}?{urlencode({'rol': perfil_man['codigo']})}"

        filas_man = [
            [mod, estado, desc]
            for mod, estado, _lvl, desc in perfil_man['permisos']
        ]
        return _finalizar({
            'titulo': f"Manual de Usuario PDF — Rol {perfil_man['nombre']}",
            'respuesta': (
                f"He preparado el Manual de Usuario detallado para el rol {perfil_man['titulo_rol']} "
                f"con la plantilla institucional de informes de Universidad Simón Bolívar. "
                f"Incluye matriz de permisos, guía paso a paso de cada módulo habilitado, reglas institucionales, "
                f"guía de uso de JARVIS CBSH y preguntas frecuentes."
            ),
            'periodo': periodo_lbl,
            'columnas': ['Módulo', 'Permiso', 'Alcance del rol'],
            'filas': filas_man,
            'enlaces': [
                {'texto': f"Descargar Manual PDF ({perfil_man['nombre']})", 'url': manual_url, 'estilo': 'pdf'},
            ],
            'nota': 'También puedes descargar el manual en cualquier momento desde el botón "Manual de Usuario" en la barra superior o en el menú lateral.',
        }, 'manual_usuario', rol_manual=perfil_man['codigo'])

    # =========================================================================
    # 0B. GENERAR INFORME EJECUTIVO EN PDF (PLANTILLA INSTITUCIONAL)
    # =========================================================================
    if pide_informe_pdf or intent_heredado == 'informe_pdf':
        from urllib.parse import urlencode
        from .informe_pdf import construir_contexto_informe

        coord_inf = ''
        if re.search(r'\bEXACTAS\b', q_norm):
            coord_inf = Asignacion.AREA_EXACTAS
        elif re.search(r'\bNATURALES\b', q_norm):
            coord_inf = Asignacion.AREA_NATURALES
        elif re.search(r'\bLABORATORIOS?\b', q_norm) and not re.search(r'\bAULAS?\s+Y\s+LABORATORIOS?\b', q_norm):
            coord_inf = Asignacion.AREA_LABORATORIOS
        elif coord_inf_heredada and not programa_encontrado:
            coord_inf = coord_inf_heredada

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
        return _finalizar({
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
        }, 'informe_pdf', coordinacion=coord_inf)

    # =========================================================================
    # 1. CRUCES DE HORARIO
    # =========================================================================
    if pide_cruces:
        qs = Asignacion.objects.filter(activa=True).select_related('profesor', 'materia', 'espacio', 'espacio__sede')
        if periodo:
            qs = qs.filter(periodo=periodo)
        cruces, _ = detectar_cruces_en_lista(list(qs))
        if not cruces:
            return _finalizar({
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
            }, 'cruces')
        filas = []
        for c in cruces[:30]:
            if c['tipo'] == 'profesor':
                filas.append(['Profesor', c['profesor'], c['dia'], f"{c['materia1']} ({c['horario1']})", f"{c['materia2']} ({c['horario2']})"])
            elif c['tipo'] == 'curso':
                filas.append(['Curso', f"{c['curso']} (Grp {c['grupo']})", c['dia'], f"{c['profesor1']} ({c['horario1']})", f"{c['profesor2']} ({c['horario2']})"])
            else:
                filas.append(['Espacio', c['espacio'], c['dia'], f"{c['materia1']} ({c['horario1']})", f"{c['materia2']} ({c['horario2']})"])
        return _finalizar({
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
        }, 'cruces')

    # =========================================================================
    # 2. CLASES SIN AULA / POR ASIGNAR
    # =========================================================================
    if pide_sin_salon or intent_heredado == 'sin_salon':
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
        return _finalizar({
            'titulo': f'Bloques sin Salón (Por asignar) — {periodo_lbl}',
            'respuesta': f'Hay {len(asigs)} bloque(s) de clase pendientes por asignar salón en {periodo_lbl}.',
            'periodo': periodo_lbl,
            'columnas': ['Profesor', 'Curso', 'Grupo', 'Horario', 'Acción'],
            'filas': filas,
            'enlaces': enlaces_sin_salon,
            'nota': 'Mostrando hasta 40 bloques.' if len(asigs) > 40 else '',
        }, 'sin_salon')

    # =========================================================================
    # 3. PROFESORES POR CONTRATAR (PROVISIONALES)
    # =========================================================================
    if pide_provisionales:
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
        return _finalizar({
            'titulo': f'Profesores Provisionales (Por contratar) — {periodo_lbl}',
            'respuesta': f'Se encontraron {len(filas)} profesor(es) provisional(es) por contratar.',
            'periodo': periodo_lbl,
            'columnas': ['Nombre provisional', 'ID Temp.', 'Área', 'Horas Clase', 'Total / 40 h', 'Acción'],
            'filas': filas,
            'enlaces': [{'texto': 'Ir a Profesores', 'url': f"{reverse('profesores:lista')}?provisionales=1"}],
            'nota': '',
        }, 'provisionales')

    # =========================================================================
    # 4. CONSULTA POR UN PROFESOR ESPECÍFICO (HORARIO, HORAS, DISPONIBILIDAD, DATOS)
    # =========================================================================
    if prof_encontrado and not menciona_profesor_plural:
        metricas = _cargar_metricas_profesores(periodo)
        info = next((m for m in metricas if m['profesor'].pk == prof_encontrado.pk), None)
        asigs_all = _ordenar_asignaciones_crono(info['asignaciones'] if info else [])

        # Si consultó por un día/franja puntual, verificar disponibilidad o filtrar el horario
        consulta_disp_prof = forzar_consulta_disp_prof or bool(
            re.search(r'DISPONIBIL|DISPONIBLE|LIBRE|PUEDE\s+(?:DAR|DICTAR|ORIENTAR|ASIGNAR)', q_norm)
        )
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

        return _finalizar({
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
        }, 'profesor_detalle', consulta_disp_prof=consulta_disp_prof)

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
        return _finalizar({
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
        }, 'espacio_detalle')

    # =========================================================================
    # 6. DISPONIBILIDAD DE PROFESORES (PARA ASIGNAR UN CURSO O EN UN HORARIO)
    # =========================================================================
    pide_disp_espacio = habla_de_espacios and not re.search(r'\bHORAS\s+AULA\b', q_norm) and not pide_profesores_asignar and not menciona_profesor
    if (
        intent_heredado == 'disponibilidad_profesores'
        or pide_profesores_asignar
        or (
            not pide_disp_espacio
            and not intent_heredado
            and pide_disp_palabra
        )
    ):
        metricas = _cargar_metricas_profesores(periodo, area=area_cod, vinculacion=vinc_cod, formacion=form_cod)
        cursos_rel = cursos_encontrados or _buscar_cursos_en_pregunta(q_norm)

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

        return _finalizar({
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
        }, 'disponibilidad_profesores', cursos_encontrados=cursos_rel)

    # =========================================================================
    # 7. DISPONIBILIDAD Y LISTADO DE AULAS Y LABORATORIOS
    # =========================================================================
    if (
        intent_heredado == 'espacios_disponibles'
        or (habla_de_espacios and not re.search(r'\bHORAS\s+AULA\b', q_norm) and not es_horario_de_labs)
    ):
        espacios_qs = EspacioFisico.objects.filter(activo=True).select_related('sede').order_by('sede__nombre', 'tipo', 'nombre')
        if tipo_espacio:
            espacios_qs = espacios_qs.filter(tipo=tipo_espacio)
        if cap_min is not None:
            espacios_qs = espacios_qs.filter(capacidad__gte=cap_min)
        if sede_obj is not None:
            espacios_qs = espacios_qs.filter(sede=sede_obj)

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
        return _finalizar({
            'titulo': f'Aulas y Laboratorios Disponibles ({len(espacios)}) — {periodo_lbl}',
            'respuesta': f'Encontré {len(espacios)} espacio(s) físico(s){detalle_txt} en {periodo_lbl}.',
            'periodo': periodo_lbl,
            'columnas': ['Espacio', 'Tipo', 'Sede', 'Capacidad', 'Horario'],
            'filas': filas,
            'enlaces': enlaces_esp,
            'nota': 'Puedes consultar el horario de un salón específico, ej: "Horario del Aula 201", o disponibilidad: "Aulas disponibles el lunes de 8 a 10 para 40 estudiantes".',
        }, 'espacios_disponibles')

    # =========================================================================
    # 8. CUMPLEAÑOS DE PROFESORES
    # =========================================================================
    if pide_cumpleanos or intent_heredado == 'cumpleanos':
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
        return _finalizar({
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
        }, 'cumpleanos')

    # =========================================================================
    # 9. PROFESORES FILTRADOS POR CANTIDAD DE HORAS (< 24, > 20, SIN HORAS, ETC.)
    # =========================================================================
    if pide_listado_horas or intent_heredado == 'horas_profesores':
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

        return _finalizar({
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
        }, 'horas_profesores')

    # =========================================================================
    # 10. FUNCIONES ADICIONALES / OTRAS ACTIVIDADES / ESTUDIANTES PROYECTADOS
    # =========================================================================
    if pide_funciones or intent_heredado == 'funciones_adicionales':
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
        return _finalizar({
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
        }, 'funciones_adicionales')

    # =========================================================================
    # 11. HORARIOS / CLASES / ASIGNACIONES (POR DÍA, FRANJA, CURSO, PROGRAMA, ÁREA, MALLA, SEMESTRE O GENERAL)
    # =========================================================================
    if (
        intent_heredado == 'horarios'
        or pide_horarios
        or (not intent_heredado and dia_key and not menciona_profesor)
        or (not intent_heredado and h_ini and h_fin and not menciona_profesor)
    ):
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

        return _finalizar({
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
        }, 'horarios')

    # =========================================================================
    # 12. REPORTES / DESCARGAS (EXCEL / PDF)
    # =========================================================================
    if pide_reportes:
        filas = [
            ['Horarios de Todos los Profesores (1 hoja por profesor)', 'Excel (.xlsx)', {'texto': 'Descargar Excel', 'url': f"{reverse('reportes:todos_profesores_excel')}?periodo={periodo}"}],
            ['Consolidado de Profesores', 'Excel (.xlsx)', {'texto': 'Descargar Excel', 'url': reverse('reportes:profesores_excel')}],
            ['Consolidado de Profesores', 'PDF (.pdf)', {'texto': 'Descargar PDF', 'url': reverse('reportes:profesores_pdf')}],
            ['Reporte General de Asignaciones', 'Excel (.xlsx)', {'texto': 'Descargar Excel', 'url': f"{reverse('reportes:general_excel')}?periodo={periodo}"}],
            ['Reporte General de Asignaciones', 'PDF (.pdf)', {'texto': 'Descargar PDF', 'url': f"{reverse('reportes:general_pdf')}?periodo={periodo}"}],
            ['Funciones Adicionales (General)', 'Excel (.xlsx)', {'texto': 'Descargar Excel', 'url': f"{reverse('funciones_adicionales:general_excel')}?periodo={periodo}"}],
            ['Funciones Adicionales (General)', 'PDF (.pdf)', {'texto': 'Descargar PDF', 'url': f"{reverse('funciones_adicionales:general_pdf')}?periodo={periodo}"}],
            ['Manual de Usuario del Sistema (según tu rol)', 'PDF (.pdf)', {'texto': 'Descargar Manual PDF', 'url': reverse('dashboard:manual_pdf')}],
        ]
        return _finalizar({
            'titulo': f'Reportes y Descargas Disponibles — {periodo_lbl}',
            'respuesta': f'Aquí tienes los enlaces directos para descargar los reportes en Excel y PDF del periodo {periodo_lbl}:',
            'periodo': periodo_lbl,
            'columnas': ['Reporte', 'Formato', 'Descarga'],
            'filas': filas,
            'enlaces': [{'texto': 'Abrir Panel de Reportes', 'url': reverse('reportes:panel')}],
            'nota': '',
        }, 'reportes')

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
        return _finalizar({
            'titulo': f'Cursos de {programa_encontrado.nombre}{ctx_cp} ({len(cursos_prog)})',
            'respuesta': f'Se encontraron {len(cursos_prog)} curso(s) de {programa_encontrado.nombre}{ctx_cp}:',
            'periodo': periodo_lbl,
            'columnas': ['Código', 'Nombre del curso', 'Programa', 'Malla'],
            'filas': filas,
            'enlaces': [{'texto': 'Ver Reportes', 'url': reverse('reportes:panel')}],
            'nota': f'Para ver las clases programadas de este programa pregunta: "Horarios de {programa_encontrado.nombre}".',
        }, 'cursos_programa')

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
        return _finalizar({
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
        }, 'cursos_catalogo')

    # =========================================================================
    # 14. LISTADO GENERAL DE PROGRAMAS O CATÁLOGO GENERAL DE CURSOS
    # =========================================================================
    if (
        intent_heredado == 'cursos_catalogo'
        or (re.search(r'\b(CURSO|CURSOS|MATERIA|MATERIAS|CODIGO|CODIGOS|MALLA|SEMESTRE)\b', q_norm) and not pide_lista_programas)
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
        return _finalizar({
            'titulo': f'Cursos Registrados ({len(mats)}){ctx_m}',
            'respuesta': f'Se encontraron {len(mats)} curso(s) activo(s){ctx_m}:',
            'periodo': periodo_lbl,
            'columnas': ['Código', 'Nombre del curso', 'Programa', 'Malla'],
            'filas': filas,
            'enlaces': [{'texto': 'Ver Reportes', 'url': reverse('reportes:panel')}],
            'nota': 'Puedes filtrar por programa o malla, ej: "Códigos de Ingeniería de Sistemas" o "Cursos de Malla 14".',
        }, 'cursos_catalogo')

    if re.search(r'\bPROGRAMAS?\b', q_norm) and not menciona_profesor:
        progs = list(Programa.objects.filter(activo=True).order_by('nombre'))
        filas = []
        for pr in progs:
            n_cur = Materia.objects.filter(activo=True, programa=pr).count()
            asigs_pr = Asignacion.objects.filter(activa=True, materia__programa=pr)
            if periodo:
                asigs_pr = asigs_pr.filter(periodo=periodo)
            filas.append([pr.codigo, pr.nombre, str(n_cur), str(asigs_pr.count())])
        return _finalizar({
            'titulo': f'Programas Académicos Activos ({len(progs)})',
            'respuesta': f'Hay {len(progs)} programa(s) académico(s) activo(s) en el sistema:',
            'periodo': periodo_lbl,
            'columnas': ['Código', 'Programa', 'Cursos', f'Bloques ({periodo_lbl})'],
            'filas': filas,
            'enlaces': [{'texto': 'Ver Reportes', 'url': reverse('reportes:panel')}],
            'nota': 'Puedes consultar "Códigos de [programa]", "Cursos de [programa]" o "Horarios de [programa]".',
        }, 'programas')

    # =========================================================================
    # 15. LISTADO / DIRECTORIO DE PROFESORES (POR ÁREA, VINCULACIÓN, FORMACIÓN O GENERAL)
    # =========================================================================
    if intent_heredado == 'directorio_profesores' or menciona_profesor or area_cod or vinc_cod or form_cod:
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
        return _finalizar({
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
        }, 'directorio_profesores')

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

    return _finalizar({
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
    }, 'resumen')
