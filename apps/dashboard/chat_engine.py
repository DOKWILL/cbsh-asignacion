"""
Motor de consultas en lenguaje natural para el Chat Asistente CBSH.

Consulta directamente la base de datos en tiempo real (cero alucinaciones,
sin depender de APIs externas) para responder preguntas sobre:
- Profesores con carga horaria menor/mayor/entre X horas (clase, otras actividades, total)
- Disponibilidad de profesores para dictar un curso (por horario, horas libres <= 40h, área/curso)
- Disponibilidad de aulas y laboratorios (por día, franja horaria, sede y capacidad)
- Horario y datos detallados de cualquier profesor
- Cursos, programas, mallas y qué profesores los orientan
- Cruces de horario activos, clases con aula "Por asignar" y profesores "Por contratar"
- Resumen general y KPIs del periodo
"""
import re
import unicodedata
from datetime import date, time
from decimal import Decimal

from django.urls import reverse

from apps.auth_app.models import ConfiguracionSistema
from apps.profesores.models import Profesor
from apps.profesores.unificador import normalizar_nombre, tokens_nombre
from apps.materias.models import Materia, Programa
from apps.espacios.models import EspacioFisico, Sede
from apps.asignaciones.models import Asignacion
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
        r'(?<!\d)(\d{1,2})(?::(\d{2}))?\s*(AM|PM)?'
        r'\s*(?:A\s+(?:LAS?\s+)?|Y\s+(?:LAS?\s+)?|HASTA\s+(?:LAS?\s+)?|-\s*)'
        r'(\d{1,2})(?::(\d{2}))?(?!\d)\s*(AM|PM)?'
        r'(?:\s+DE\s+LA\s+(MANANA|TARDE|NOCHE))?',
        texto_raw_norm,
    )
    if m:
        # Evitar confundir "entre 10 y 20 horas" o "capacidad entre 20 y 40" con un horario
        despues = texto_raw_norm[m.end():m.end() + 20]
        antes = texto_raw_norm[max(0, m.start() - 22):m.start()]
        if not re.search(r'\b(HORA|HORAS|ESTUDIANTE|PERSONA|CAPACIDAD|CREDITO|SEMESTRE|MALLA)\b', despues) and not re.search(
            r'\b(CAPACIDAD|ESTUDIANTES|HORAS|CARGA|CREDITOS|MALLA)\b', antes
        ):
            h1, m1, suf1 = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or '')
            h2, m2, suf2 = int(m.group(4)), int(m.group(5) or 0), (m.group(6) or '')
            parte_dia = m.group(7) or ''

            # Propagar sufijo PM / tarde / noche (ej. "de 2 a 4 pm", "de 6 a 8 de la noche")
            es_pm_global = (parte_dia in ('TARDE', 'NOCHE')) or (not suf1 and suf2 == 'PM')
            if (suf1 == 'PM' or es_pm_global) and 1 <= h1 <= 11:
                h1 += 12
            if (suf2 == 'PM' or parte_dia in ('TARDE', 'NOCHE')) and 1 <= h2 <= 11:
                h2 += 12
            elif not suf1 and not suf2 and not parte_dia:
                if 1 <= h1 <= 5 and 1 <= h2 <= 9 and h1 < h2:
                    # Ej: "de 2 a 4" -> tarde (14:00-16:00)
                    h1 += 12
                    h2 += 12
                elif 10 <= h1 <= 12 and 1 <= h2 <= 6:
                    # Ej: "de 12 a 2" o "de 11 a 1" -> 12:00-14:00 / 11:00-13:00
                    h2 += 12

            if 6 <= h1 <= 22 and 6 <= h2 <= 23 and 0 <= m1 <= 59 and 0 <= m2 <= 59 and (h1, m1) < (h2, m2):
                hi, hf = time(h1, m1), time(h2, m2)
                return hi, hf, f"{hi.strftime('%H:%M')} - {hf.strftime('%H:%M')}", True

    # Hora puntual única: "a las 8", "a las 8:00", "a las 2 de la tarde", "a las 7 de la noche"
    m_one = re.search(
        r'\bA\s+LAS?\s+(?<!\d)(\d{1,2})(?::(\d{2}))?(?!\d)\s*(AM|PM)?(?:\s+DE\s+LA\s+(MANANA|TARDE|NOCHE))?\b',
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
    if 'TC PLANTA' in texto_norm:
        return Profesor.VINC_TC_PLANTA, 'TC Planta'
    if 'MT PLANTA' in texto_norm:
        return Profesor.VINC_MT_PLANTA, 'MT Planta'
    if 'CATEDRA' in texto_norm:
        return Profesor.VINC_CATEDRA, 'Cátedra'
    if re.search(r'\bTC\b|TIEMPO COMPLETO', texto_norm):
        return Profesor.VINC_TC, 'TC'
    if re.search(r'\bMT\b|MEDIO TIEMPO', texto_norm):
        return Profesor.VINC_MT, 'MT'
    return '', ''


def _extraer_filtro_horas(texto_raw_norm):
    """Detecta comparadores numéricos de horas: ('lt', 24), ('lte', 24), ('gt', 20), ('between', (10, 20)), ('eq', 40), ('zero', 0)."""
    m_bet = re.search(r'ENTRE\s+(\d+(?:\.\d+)?)\s+Y\s+(\d+(?:\.\d+)?)\s*(?:HORAS|HORA|H\b)', texto_raw_norm)
    if not m_bet and re.search(r'\b(?:HORAS|CARGA)\b', texto_raw_norm):
        m_bet_alt = re.search(r'(?:HORAS|CARGA)\s+(?:DE\s+)?ENTRE\s+(\d+(?:\.\d+)?)\s+Y\s+(\d+(?:\.\d+)?)', texto_raw_norm)
        m_bet = m_bet_alt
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


def _cargar_metricas_profesores(periodo, area='', vinculacion=''):
    """Retorna lista de diccionarios con horas aula, otras actividades, total y asignaciones de cada profesor activo."""
    profs_qs = Profesor.objects.filter(activo=True).order_by('nombres')
    if area:
        profs_qs = profs_qs.filter(area=area)
    if vinculacion:
        profs_qs = profs_qs.filter(tipo_vinculacion=vinculacion)

    asigs_qs = Asignacion.objects.filter(activa=True).select_related(
        'materia', 'materia__programa', 'espacio', 'espacio__sede', 'profesor'
    )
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

    # Buscar por cédula exacta en la pregunta
    for m_doc in re.findall(r'\b\d{6,12}\b', texto_norm):
        p = Profesor.objects.filter(identificacion=m_doc).first()
        if p:
            return p

    # Palabras muy comunes del sistema que no son nombres propios
    ruido = {
        'PROFESOR', 'PROFESORES', 'DOCENTE', 'DOCENTES', 'HORARIO', 'HORARIOS', 'HORA', 'HORAS',
        'CURSO', 'CURSOS', 'CLASE', 'CLASES', 'AULA', 'AULAS', 'SALON', 'SALONES', 'LABORATORIO',
        'DISPONIBLE', 'DISPONIBLES', 'DISPONIBILIDAD', 'ASIGNACION', 'ASIGNACIONES', 'ASIGNADAS',
        'CUANTAS', 'CUANTOS', 'TIENE', 'TIENEN', 'MOSTRAR', 'MUESTRA', 'LISTADO', 'LISTA', 'DIME',
        'QUE', 'QUIEN', 'QUIENES', 'CUAL', 'CUALES', 'PARA', 'CON', 'SIN', 'POR', 'NUEVO', 'CONTRATAR',
        'INFERIOR', 'INFERIORES', 'MENOR', 'MENORES', 'MENOS', 'MAYOR', 'MAYORES', 'MAS', 'PERIODO',
        'CIENCIAS', 'EXACTAS', 'NATURALES', 'CALCULO', 'FISICA', 'ESTADISTICA', 'ALGEBRA', 'LOGICA',
        'BIOFISICA', 'BIOESTADISTICA', 'MATEMATICAS', 'MATEMATICO', 'PENSAMIENTO', 'PROGRAMACION',
        'INGENIERIA', 'MEDICINA', 'PSICOLOGIA', 'DERECHO', 'ENFERMERIA', 'FISIOTERAPIA', 'TOTAL',
        'OTRAS', 'ACTIVIDADES', 'CRUCES', 'CRUCE', 'RESUMEN', 'GENERAL', 'SISTEMA', 'DATOS',
        'LUNES', 'MARTES', 'MIERCOLES', 'JUEVES', 'VIERNES', 'SABADO', 'DOMINGO', 'MANANA', 'TARDE', 'NOCHE',
    }
    tokens_utiles = tokens_q - ruido
    if not tokens_utiles:
        return None

    mejor = None
    mejor_hits = 0
    empate = False
    for p in Profesor.objects.all():
        ptoks = set(tokens_nombre(p.nombres))
        hits = len(tokens_utiles & ptoks)
        if hits == 0:
            continue
        # Exigir >=2 palabras coincidentes, o 1 apellido suficientemente específico (>=5 letras) único
        if hits >= 2 or (hits == 1 and any(len(t) >= 5 for t in (tokens_utiles & ptoks))):
            if hits > mejor_hits:
                mejor = p
                mejor_hits = hits
                empate = False
            elif hits == mejor_hits:
                empate = True

    if mejor and (mejor_hits >= 2 or not empate):
        return mejor
    return None


def _buscar_cursos_en_pregunta(texto_norm):
    """Busca cursos mencionados por código o nombre dentro de la pregunta."""
    # 1. Por código numérico/alfanumérico explícito (ej. 5093, MAT101)
    cods_encontrados = []
    for tok in re.findall(r'\b[A-Z]{0,4}\d{3,6}\b', texto_norm):
        if re.match(r'^20\d{2}$', tok):
            continue
        ms = list(Materia.objects.select_related('programa').filter(codigo__iexact=tok))
        cods_encontrados.extend(ms)
    if cods_encontrados:
        return cods_encontrados

    # 2. Por palabras clave del nombre del curso
    ruido = {
        'PROFESOR', 'PROFESORES', 'DOCENTE', 'DOCENTES', 'HORARIO', 'HORARIOS', 'HORA', 'HORAS',
        'CURSO', 'CURSOS', 'MATERIA', 'MATERIAS', 'CLASE', 'CLASES', 'DISPONIBLE', 'DISPONIBLES',
        'DISPONIBILIDAD', 'PUEDE', 'PUEDEN', 'PUEDO', 'PUEDA', 'PUEDAN', 'DAR', 'DICTAR', 'ORIENTA',
        'ORIENTAN', 'ORIENTAR', 'IMPARTIR', 'CUBRIR', 'TOMAR', 'ASUMIR', 'RECIBIR', 'ASIGNAR',
        'ASIGNARLE', 'ASIGNARLES', 'ASIGNADO', 'ASIGNADA', 'ASIGNADOS', 'ASIGNADAS', 'ASIGNACION',
        'ASIGNACIONES', 'QUE', 'QUIEN', 'QUIENES', 'CUAL', 'CUALES', 'TIENE', 'TIENEN', 'ESTA',
        'ESTAN', 'PARA', 'CON', 'SIN', 'POR', 'LUNES', 'MARTES', 'MIERCOLES', 'JUEVES', 'VIERNES',
        'SABADO', 'DOMINGO', 'MANANA', 'MEDIODIA', 'TARDE', 'NOCHE', 'AULA', 'AULAS', 'SALON',
        'SALONES', 'PERIODO', 'PROGRAMA', 'MALLA', 'SEMESTRE', 'MUESTRA', 'MOSTRAR', 'LISTA',
        'LISTADO', 'QUIERO', 'SABER', 'VER', 'BUSCO', 'NECESITO', 'HASTA', 'MOMENTO', 'CANTIDAD',
        'LIBRE', 'LIBRES', 'FRANJA', 'SEMANA', 'CUPO', 'ACTUAL', 'ACTUALMENTE', 'MENOS', 'MENOR',
        'MENORES', 'INFERIOR', 'INFERIORES', 'MAYOR', 'MAYORES', 'SUPERIOR', 'SUPERIORES',
    }
    q_toks = [t for t in tokens_nombre(texto_norm) if t not in ruido and len(t) >= 4]
    if not q_toks:
        return []

    matches = []
    for m in Materia.objects.select_related('programa').filter(activo=True):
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
    return [m for e, s, _, m in matches if (e, s) == best_key][:15]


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

    if not pregunta:
        return {
            'titulo': 'JARVIS CBSH',
            'respuesta': 'Escribe una pregunta sobre profesores, disponibilidad, horas asignadas, aulas, cursos o cruces.',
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
    op_horas, val_horas = _extraer_filtro_horas(q_raw_norm)

    # Detectar intención explícita de buscar profesores disponibles para asignar/dictar un curso o cubrir una franja
    es_por_asignar_espacio = bool(
        re.search(r'SIN\s+(?:AULA|SALON|ESPACIO)|POR\s+ASIGNAR|ASIGNAR\s+(?:UN\s+|EL\s+)?(?:AULA|SALON|ESPACIO)', q_norm)
    )
    menciona_profesor = bool(re.search(r'\b(PROFESOR|PROFESORES|DOCENTE|DOCENTES)\b', q_norm))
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
    # También si pregunta por profesores + día y horario concretos (sin preguntar por aulas o cruces)
    if not pide_profesores_asignar and not es_por_asignar_espacio and menciona_profesor and dia_key and h_ini and h_fin:
        if not re.search(r'\b(CRUCE|CRUCES|AULA|SALON|ESPACIO)\b', q_norm):
            pide_profesores_asignar = True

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
                'enlaces': [{'texto': 'Ir a Asignaciones', 'url': reverse('asignaciones:lista')}],
                'nota': '',
            }
        filas = []
        for c in cruces[:30]:
            if c['tipo'] == 'profesor':
                filas.append(['Profesor', c['profesor'], c['dia'], f"{c['materia1']} ({c['horario1']})", f"{c['materia2']} ({c['horario2']})"])
            else:
                filas.append(['Espacio', c['espacio'], c['dia'], f"{c['materia1']} ({c['horario1']})", f"{c['materia2']} ({c['horario2']})"])
        return {
            'titulo': f'Cruces Detectados ({len(cruces)}) — {periodo_lbl}',
            'respuesta': f'Se detectaron {len(cruces)} cruce(s) activo(s) en {periodo_lbl}:',
            'periodo': periodo_lbl,
            'columnas': ['Tipo', 'Afectado', 'Día', 'Bloque 1', 'Bloque 2'],
            'filas': filas,
            'enlaces': [{'texto': 'Revisar en Asignaciones', 'url': reverse('asignaciones:lista')}],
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
        asigs = list(qs.order_by('profesor__nombres', 'dia_semana', 'hora_inicio'))
        filas = [
            [
                a.profesor.nombres,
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
    # 4. DISPONIBILIDAD DE AULAS Y LABORATORIOS
    # =========================================================================
    habla_de_espacios = bool(re.search(r'\b(AULA|AULAS|SALON|SALONES|LABORATORIO|LABORATORIOS|LAB|LABS|ESPACIO|ESPACIOS)\b', q_norm))
    if habla_de_espacios and not re.search(r'\bHORAS\s+AULA\b', q_norm) and not pide_profesores_asignar:
        espacios_qs = EspacioFisico.objects.filter(activo=True).select_related('sede').order_by('sede__nombre', 'tipo', 'nombre')
        if re.search(r'\bLABORATORIO|\bLABS?\b', q_norm) and not re.search(r'\bAULA|\bSALON', q_norm):
            espacios_qs = espacios_qs.filter(tipo=EspacioFisico.TIPO_LABORATORIO)
        elif re.search(r'\bAULA|\bSALON', q_norm) and not re.search(r'\bLABORATORIO|\bLABS?\b', q_norm):
            espacios_qs = espacios_qs.filter(tipo=EspacioFisico.TIPO_AULA)

        # Capacidad mínima
        m_cap = re.search(
            r'(?:CAPACIDAD(?:\s+MINIMA|\s+MAYOR(?:\s+A|\s+DE)?|\s+DE|\s*>=)?|PARA)\s+(\d+)\s*(?:ESTUDIANTE|PERSONA|ALUMNO|PUESTO)?',
            q_norm,
        )
        cap_min = int(m_cap.group(1)) if m_cap else None
        if cap_min is not None:
            espacios_qs = espacios_qs.filter(capacidad__gte=cap_min)

        # Filtro por sede si se menciona alguna
        for s in Sede.objects.filter(activa=True):
            if normalizar_nombre(s.nombre) in q_norm:
                espacios_qs = espacios_qs.filter(sede=s)
                break

        espacios = list(espacios_qs)
        ocupados_ids = set()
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

        return {
            'titulo': f'Aulas y Laboratorios Disponibles ({len(espacios)}) — {periodo_lbl}',
            'respuesta': f'Encontré {len(espacios)} espacio(s) físico(s){detalle_txt} en {periodo_lbl}.',
            'periodo': periodo_lbl,
            'columnas': ['Espacio', 'Tipo', 'Sede', 'Capacidad', 'Horario'],
            'filas': filas,
            'enlaces': [{'texto': 'Abrir Horario Aulas y Labs', 'url': reverse('asignaciones:horario_espacios')}],
            'nota': 'Puedes precisar día, horario y capacidad, ej: "Aulas disponibles el lunes de 8 a 10 para 40 estudiantes".',
        }

    # =========================================================================
    # 5. PROFESORES FILTRADOS POR CANTIDAD DE HORAS (< 24, > 20, SIN HORAS, ETC.)
    # =========================================================================
    pide_listado_horas = (
        op_horas is not None
        or re.search(r'CARGA\s+HORARIA|CANTIDAD\s+DE\s+HORA|HORAS\s+ASIGNADAS|RANKING\s+DE\s+HORAS', q_norm)
    )
    if (
        pide_listado_horas
        and not pide_profesores_asignar
        and not re.search(r'DISPONIBIL|DISPONIBLE|LIBRE(?:S)?|PUEDE(?:N)?\s+(?:DAR|DICTAR|ORIENTAR|ASIGNAR|IMPARTIR|CUBRIR|TOMAR)', q_norm)
    ):
        metricas = _cargar_metricas_profesores(periodo, area=area_cod, vinculacion=vinc_cod)

        # Determinar qué columna de horas comparar (por defecto: horas de clase asignadas)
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

        extra_filtros = ' · '.join(x for x in [area_lbl, vinc_lbl] if x)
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
    # 6. DISPONIBILIDAD DE PROFESORES (PARA ASIGNAR UN CURSO O EN UN HORARIO)
    # =========================================================================
    if pide_profesores_asignar or re.search(r'DISPONIBIL|DISPONIBLE|LIBRE(?:S)?|QUIEN(?:ES)?\s+PUEDE|CUPO', q_norm):
        metricas = _cargar_metricas_profesores(periodo, area=area_cod, vinculacion=vinc_cod)
        cursos_rel = _buscar_cursos_en_pregunta(q_norm)

        # ¿Pidió una intensidad mínima explícita (ej. "para dar un curso de 3 horas")?
        m_req = re.search(r'(?:CURSO|CLASE|MATERIA|BLOQUE)\s+DE\s+(\d+(?:\.\d+)?)\s*(?:HORAS|HORA|H\b)', q_raw_norm)
        if not m_req:
            m_req = re.search(r'(?:REQUIERE|MINIMO|AL\s+MENOS)\s+(\d+(?:\.\d+)?)\s*(?:HORAS|HORA|H\b)', q_raw_norm)
        horas_req = Decimal(m_req.group(1)) if m_req else Decimal('0.00')

        # Si también indicó un filtro de carga horaria (ej. "disponibles el lunes de 8 a 10 con menos de 24 horas")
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

        disponibles = []
        for m in metricas:
            # 1. Verificar disponibilidad horaria real en el día y franja consultados
            ocupado_en_franja = False
            if dia_key and h_ini and h_fin:
                for a in m['asignaciones']:
                    if a.dia_semana == dia_key and a.hora_inicio < h_fin and a.hora_fin > h_ini:
                        ocupado_en_franja = True
                        break
            elif dia_key:
                # Solo indicó un día: mostrar quienes no tienen clases asignadas ese día
                ocupado_en_franja = any(a.dia_semana == dia_key for a in m['asignaciones'])
            elif h_ini and h_fin:
                # Solo indicó una franja sin día: mostrar quienes no tienen cruce en esa franja
                ocupado_en_franja = any(a.hora_inicio < h_fin and a.hora_fin > h_ini for a in m['asignaciones'])

            if ocupado_en_franja:
                continue

            # 2. Verificar tope de horas de clase (< 40 h, o espacio para las horas solicitadas)
            margen_clase = (MAX_HORAS_SEMANALES - m['horas_clase']).quantize(Decimal('0.01'))
            if horas_req > Decimal('0.00'):
                if margen_clase < horas_req:
                    continue
            elif m['horas_clase'] >= MAX_HORAS_SEMANALES:
                continue

            # 3. Aplicar filtro adicional de horas si el usuario lo mencionó
            if not _cumple_filtro_horas_disp(m):
                continue

            disponibles.append(m)

        # Ordenar estrictamente de menor a mayor horas de clase asignadas hasta el momento
        # (NO se priorizan ni se filtran profesores por tener cursos de denominación similar)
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
    # 7. CONSULTA POR UN PROFESOR ESPECÍFICO
    # =========================================================================
    prof_encontrado = _buscar_profesor_en_pregunta(q_norm)
    if prof_encontrado:
        metricas = _cargar_metricas_profesores(periodo)
        info = next((m for m in metricas if m['profesor'].pk == prof_encontrado.pk), None)
        asigs = sorted(
            info['asignaciones'] if info else [],
            key=lambda a: (dict((k, i) for i, (k, _) in enumerate(DIAS_SEMANA_ORDEN)).get(a.dia_semana, 99), a.hora_inicio),
        )
        filas = [
            [
                a.horario_display(),
                f"{a.materia.codigo} - {a.materia.nombre}",
                a.grupo or '-',
                a.materia.programa.nombre if a.materia.programa else '-',
                a.espacio_display,
                f"{_fmt_dec(a.horas_academicas())} h",
            ]
            for a in asigs
        ]
        hc = _fmt_dec(info['horas_clase']) if info else '0'
        ho = _fmt_dec(info['horas_otras']) if info else '0'
        ht = _fmt_dec(info['total_horas']) if info else '0'
        hd = _fmt_dec(info['disponible_40']) if info else '40'
        contacto = ' · '.join(x for x in [prof_encontrado.documento_completo, prof_encontrado.correo, prof_encontrado.telefono] if x)
        nota_otras = f"Otras actividades: {info['descripcion_otras'].replace(chr(10), ' | ')}" if (info and info['descripcion_otras']) else ''

        return {
            'titulo': f'{prof_encontrado.nombres} — {periodo_lbl}',
            'respuesta': (
                f"{contacto}\n"
                f"Área: {prof_encontrado.get_area_display()} | Vinculación: {prof_encontrado.get_tipo_vinculacion_display()}\n"
                f"Carga ({periodo_lbl}): {hc} h clase + {ho} h otras actividades = {ht} / 40 h (Disponible: {hd} h)."
            ),
            'periodo': periodo_lbl,
            'columnas': ['Horario', 'Curso', 'Grupo', 'Programa', 'Salón', 'Horas'],
            'filas': filas,
            'enlaces': [
                {'texto': 'Ver Horario Semanal', 'url': f"{reverse('asignaciones:horario_docente_detalle', args=[prof_encontrado.pk])}?periodo={periodo}"},
                (
                    {'texto': 'Funciones Adicionales', 'url': f"{reverse('funciones_adicionales:gestionar_profesor', args=[prof_encontrado.pk])}?periodo={periodo}"}
                    if puede_asignar else
                    {'texto': 'Reporte Funciones Adic.', 'url': f"{reverse('funciones_adicionales:reporte_profesor', args=[prof_encontrado.pk])}?periodo={periodo}"}
                ),
            ],
            'nota': nota_otras,
        }

    # =========================================================================
    # 8. CONSULTA POR CURSO / PROGRAMA / MALLA
    # =========================================================================
    cursos_encontrados = _buscar_cursos_en_pregunta(q_norm)
    if cursos_encontrados:
        asigs_c = Asignacion.objects.filter(
            activa=True,
            materia__in=cursos_encontrados,
        ).select_related('profesor', 'materia', 'materia__programa', 'espacio', 'espacio__sede')
        if periodo:
            asigs_c = asigs_c.filter(periodo=periodo)
        asigs_list = list(asigs_c.order_by('materia__codigo', 'grupo', 'dia_semana', 'hora_inicio'))

        if asigs_list:
            filas = [
                [
                    f"{a.materia.codigo} - {a.materia.nombre}",
                    a.grupo or '-',
                    {'texto': a.profesor.nombres, 'url': reverse('asignaciones:horario_docente_detalle', args=[a.profesor_id])},
                    a.horario_display(),
                    a.espacio_display,
                    a.materia.tipo_malla or '-',
                ]
                for a in asigs_list[:40]
            ]
            return {
                'titulo': f'Cursos y Asignaciones Encontradas ({len(asigs_list)}) — {periodo_lbl}',
                'respuesta': f'Encontré {len(asigs_list)} bloque(s) asignado(s) para los cursos coincidentes en {periodo_lbl}:',
                'periodo': periodo_lbl,
                'columnas': ['Curso', 'Grupo', 'Profesor', 'Horario', 'Salón', 'Malla'],
                'filas': filas,
                'enlaces': [{'texto': 'Ver en Asignaciones', 'url': reverse('asignaciones:lista')}],
                'nota': '',
            }
        else:
            filas = [
                [
                    m.codigo,
                    m.nombre,
                    m.programa.nombre if m.programa else '-',
                    m.tipo_malla or '-',
                    str(m.semestre),
                    str(m.creditos),
                ]
                for m in cursos_encontrados[:30]
            ]
            return {
                'titulo': f'Cursos Registrados ({len(cursos_encontrados)})',
                'respuesta': f'Estos cursos coinciden con tu búsqueda (sin asignaciones registradas en {periodo_lbl}):',
                'periodo': periodo_lbl,
                'columnas': ['Código', 'Curso', 'Programa', 'Malla', 'Sem.', 'Créd.'],
                'filas': filas,
                'enlaces': [{'texto': 'Nueva Asignación', 'url': reverse('asignaciones:crear')}],
                'nota': '',
            }

    # =========================================================================
    # 9. RESUMEN GENERAL / KPIs / FALLBACK DE AYUDA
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
        'respuesta': f'Aquí tienes el estado actual del sistema CBSH para {periodo_lbl}. También puedes preguntarme por profesores con menos de 24 horas, disponibilidad por día/franja, aulas libres, cruces o el horario de cualquier profesor.',
        'periodo': periodo_lbl,
        'columnas': ['Indicador', 'Valor'],
        'filas': filas,
        'enlaces': [
            {'texto': 'Dashboard', 'url': reverse('dashboard:index')},
            {'texto': 'Reportes', 'url': reverse('reportes:panel')},
        ],
        'nota': 'Ejemplos: "Profesores con menos de 24 horas", "¿Qué profesores tienen disponibilidad el lunes de 8 a 10?", "Aulas disponibles para 40 estudiantes", "Horario de Edwin Acevedo".',
    }
