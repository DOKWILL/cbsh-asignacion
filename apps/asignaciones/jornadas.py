"""
Reglas institucionales de Jornadas, Franjas Horarias y Particularidades.

Tabla oficial:
- Franja de alta disponibilidad: 6:00 a.m. - 8:00 a.m. | Lunes a sábado
  Particularidad: Cursos normalmente de franja nocturna ofrecidos en horarios de forma temprana
- Mañana: 7:00 a.m. - 1:00 p.m. | Lunes a sábado
  Particularidad: Franja normal de jornada matinal
- Mediodía: 12:00 m. - 2:00 p.m. | Lunes a sábado
  Particularidad: Cursos electivos, de lenguas extranjeras (ILE), de apoyo académico y otras estrategias de formación integral
- Tarde: 2:00 p.m. - 6:00 p.m. | Lunes a sábado
  Particularidad: Franja normal de jornada vespertina
- Noche: 6:00 p.m. - 9:00 p.m. | Lunes a viernes
  Particularidad: En bloques de 45 minutos. No aplica sábados.
"""
from datetime import time, timedelta


JORNADAS_CATALOGO = [
    {
        'codigo': 'alta_disponibilidad',
        'nombre': 'Franja de alta disponibilidad',
        'horario_texto': '6:00 a.m. – 8:00 a.m.',
        'inicio': time(6, 0),
        'fin': time(8, 0),
        'dias_texto': 'Lunes a sábado',
        'dias_validos': {'lunes', 'martes', 'miercoles', 'jueves', 'viernes', 'sabado'},
        'particularidad': 'Cursos normalmente de franja nocturna ofrecidos en horarios de forma temprana',
        'badge_class': 'bg-info text-dark',
    },
    {
        'codigo': 'manana',
        'nombre': 'Mañana',
        'horario_texto': '7:00 a.m. – 1:00 p.m.',
        'inicio': time(7, 0),
        'fin': time(13, 0),
        'dias_texto': 'Lunes a sábado',
        'dias_validos': {'lunes', 'martes', 'miercoles', 'jueves', 'viernes', 'sabado'},
        'particularidad': 'Franja normal de jornada matinal',
        'badge_class': 'bg-success',
    },
    {
        'codigo': 'mediodia',
        'nombre': 'Mediodía',
        'horario_texto': '12:00 m. – 2:00 p.m.',
        'inicio': time(12, 0),
        'fin': time(14, 0),
        'dias_texto': 'Lunes a sábado',
        'dias_validos': {'lunes', 'martes', 'miercoles', 'jueves', 'viernes', 'sabado'},
        'particularidad': 'Cursos electivos, de lenguas extranjeras (ILE), de apoyo académico y otras estrategias de formación integral',
        'badge_class': 'bg-warning text-dark',
    },
    {
        'codigo': 'tarde',
        'nombre': 'Tarde',
        'horario_texto': '2:00 p.m. – 6:00 p.m.',
        'inicio': time(14, 0),
        'fin': time(18, 0),
        'dias_texto': 'Lunes a sábado',
        'dias_validos': {'lunes', 'martes', 'miercoles', 'jueves', 'viernes', 'sabado'},
        'particularidad': 'Franja normal de jornada vespertina',
        'badge_class': 'bg-primary',
    },
    {
        'codigo': 'noche',
        'nombre': 'Noche',
        'horario_texto': '6:00 p.m. – 9:00 p.m.',
        'inicio': time(18, 0),
        'fin': time(21, 0),
        'dias_texto': 'Lunes a viernes',
        'dias_validos': {'lunes', 'martes', 'miercoles', 'jueves', 'viernes'},
        'particularidad': 'En bloques de 45 minutos. No aplica sábados.',
        'badge_class': 'bg-dark',
    },
]

JORNADAS_BY_CODE = {j['codigo']: j for j in JORNADAS_CATALOGO}

JORNADA_FILTER_CHOICES = [(j['codigo'], j['nombre']) for j in JORNADAS_CATALOGO]


def _duracion_minutos(hora_inicio, hora_fin):
    ini = timedelta(hours=hora_inicio.hour, minutes=hora_inicio.minute)
    fin = timedelta(hours=hora_fin.hour, minutes=hora_fin.minute)
    return max(0, int((fin - ini).total_seconds() // 60))


def toca_franja_noche(hora_inicio, hora_fin):
    """Retorna True si el horario inicia o se extiende en la jornada Noche (después de las 18:00)."""
    if not (hora_inicio and hora_fin) or hora_inicio >= hora_fin:
        return False
    return hora_inicio >= time(18, 0) or hora_fin > time(18, 0)


def validar_doctor_en_noche(profesor, hora_inicio, hora_fin):
    """
    Regla institucional: un profesor con título de Doctor(a) no puede tener cursos
    asignados en la jornada Noche (a partir de las 6:00 p.m.).
    Retorna el mensaje de alerta si incumple la regla, o '' si es válido.
    """
    if not profesor or not toca_franja_noche(hora_inicio, hora_fin):
        return ''
    if getattr(profesor, 'nivel_formacion', '') == 'doctor':
        return (
            f'RESTRICCIÓN DE JORNADA NOCTURNA: El profesor "{profesor.nombres}" tiene título de Doctor(a) '
            f'y no está permitido asignarle cursos en la jornada Noche (a partir de las 6:00 p.m.).'
        )
    return ''


def obtener_jornada_info(dia_semana, hora_inicio, hora_fin):
    """
    Determina la Jornada y Particularidad correspondiente según el día y rango horario.

    Prioridad de clasificación exacta:
    1. Franja de alta disponibilidad: inicia entre 6:00 y <7:00 y termina <= 8:00
    2. Mediodía: inicia >= 12:00 y termina <= 14:00
    3. Mañana: inicia >= 7:00 y termina <= 13:00
    4. Tarde: inicia >= 14:00 y termina <= 18:00
    5. Noche: inicia >= 18:00 y termina <= 21:00 (solo Lunes a Viernes; bloques de 45 min)
    6. Si cruza dos franjas contiguas, combina los nombres y particularidades correspondientes.
    """
    if not (hora_inicio and hora_fin) or hora_inicio >= hora_fin:
        return {
            'codigo': '',
            'nombre': 'Sin definir',
            'horario_texto': '-',
            'dias_texto': '-',
            'particularidad': '-',
            'badge_class': 'bg-secondary',
            'error_regla': '',
            'aviso_regla': '',
            'es_valida': True,
        }

    dia = (dia_semana or '').strip().lower()
    duracion_min = _duracion_minutos(hora_inicio, hora_fin)
    error_regla = ''
    aviso_regla = ''

    # Verificar si toca franja Noche (después de las 18:00)
    toca_noche = hora_inicio >= time(18, 0) or hora_fin > time(18, 0)
    if toca_noche and dia in ('sabado', 'domingo'):
        error_regla = 'La jornada Noche (6:00 p.m. – 9:00 p.m.) aplica únicamente de lunes a viernes. No aplica sábados.'

    seleccionada = None

    # 1. Franja de alta disponibilidad (6:00 a.m. - 8:00 a.m.)
    if time(6, 0) <= hora_inicio < time(7, 0) and hora_fin <= time(8, 0):
        seleccionada = JORNADAS_BY_CODE['alta_disponibilidad']
    # 2. Mediodía (12:00 m. - 2:00 p.m.)
    elif time(12, 0) <= hora_inicio and hora_fin <= time(14, 0):
        seleccionada = JORNADAS_BY_CODE['mediodia']
    # 3. Mañana (7:00 a.m. - 1:00 p.m.)
    elif time(7, 0) <= hora_inicio and hora_fin <= time(13, 0):
        seleccionada = JORNADAS_BY_CODE['manana']
    # 4. Tarde (2:00 p.m. - 6:00 p.m.)
    elif time(14, 0) <= hora_inicio and hora_fin <= time(18, 0):
        seleccionada = JORNADAS_BY_CODE['tarde']
    # 5. Noche (6:00 p.m. - 9:00 p.m.)
    elif time(18, 0) <= hora_inicio and hora_fin <= time(21, 0):
        seleccionada = JORNADAS_BY_CODE['noche']

    if seleccionada:
        if seleccionada['codigo'] == 'noche' and duracion_min % 45 != 0:
            aviso_regla = (
                f'Recuerde que la jornada Noche opera en bloques de 45 minutos '
                f'(duración actual: {duracion_min} min; ej. 45, 90, 135 o 180 min).'
            )
        if dia == 'domingo' and not error_regla:
            aviso_regla = 'Nota: Las franjas institucionales aplican regularmente de lunes a sábado (Noche lunes a viernes).'

        return {
            'codigo': seleccionada['codigo'],
            'nombre': seleccionada['nombre'],
            'horario_texto': seleccionada['horario_texto'],
            'dias_texto': seleccionada['dias_texto'],
            'particularidad': seleccionada['particularidad'],
            'badge_class': seleccionada['badge_class'],
            'error_regla': error_regla,
            'aviso_regla': aviso_regla,
            'es_valida': not bool(error_regla),
        }

    # Caso horario que abarca más de una franja o se sale de 6:00-21:00
    solapadas = []
    # Evitar duplicar Mañana con Alta disponibilidad/Mediodía en cruces simples
    if hora_inicio < time(7, 0) and hora_fin > time(6, 0):
        solapadas.append(JORNADAS_BY_CODE['alta_disponibilidad'])
    if hora_inicio < time(13, 0) and hora_fin > time(7, 0) and not (hora_inicio >= time(12, 0) and hora_fin <= time(14, 0)):
        if not (hora_inicio < time(7, 0) and hora_fin <= time(8, 0)):
            solapadas.append(JORNADAS_BY_CODE['manana'])
    if hora_inicio < time(14, 0) and hora_fin > time(12, 0) and hora_fin > time(13, 0):
        solapadas.append(JORNADAS_BY_CODE['mediodia'])
    if hora_inicio < time(18, 0) and hora_fin > time(14, 0):
        solapadas.append(JORNADAS_BY_CODE['tarde'])
    if hora_inicio < time(21, 0) and hora_fin > time(18, 0):
        solapadas.append(JORNADAS_BY_CODE['noche'])

    if solapadas:
        nombres = ' / '.join(j['nombre'] for j in solapadas)
        particularidades = ' | '.join(j['particularidad'] for j in solapadas)
        horarios = ' / '.join(j['horario_texto'] for j in solapadas)
        dias_txt = 'Lunes a viernes' if any(j['codigo'] == 'noche' for j in solapadas) else 'Lunes a sábado'
        if any(j['codigo'] == 'noche' for j in solapadas) and duracion_min % 45 != 0:
            aviso_regla = 'El bloque ingresa en jornada Noche (bloques de 45 minutos, lunes a viernes).'
        return {
            'codigo': solapadas[0]['codigo'],
            'nombre': nombres,
            'horario_texto': horarios,
            'dias_texto': dias_txt,
            'particularidad': particularidades,
            'badge_class': solapadas[0]['badge_class'],
            'error_regla': error_regla,
            'aviso_regla': aviso_regla,
            'es_valida': not bool(error_regla),
        }

    return {
        'codigo': 'fuera_franja',
        'nombre': 'Fuera de franja regular',
        'horario_texto': '6:00 a.m. – 9:00 p.m.',
        'dias_texto': 'Lunes a sábado',
        'particularidad': 'Horario fuera de las franjas institucionales (6:00 a.m. – 9:00 p.m.)',
        'badge_class': 'bg-secondary',
        'error_regla': error_regla,
        'aviso_regla': 'El horario se encuentra fuera de la franja institucional (6:00 a.m. – 9:00 p.m.).',
        'es_valida': not bool(error_regla),
    }
