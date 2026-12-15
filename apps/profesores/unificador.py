"""
Motor de emparejamiento y unificación de profesores duplicados.

Resuelve el caso en que un mismo profesor aparece con formatos distintos:
  - NOMBRES APELLIDOS (ej. "NIXON ZAMBRANO MEDINA", id "PEND-0070")
  - APELLIDOS NOMBRES (ej. "ZAMBRANO MEDINA NIXON", id "1130245816")
  - Segundo nombre omitido o pequeñas variaciones ortográficas
    (ej. "BRAVO ALERO ANTONIO JOSE" vs "BRAVO VALERO JOSE ANTONIO",
         "YOSMEL ENRRIQUE SILVA ORTEGA" vs "SILVA ORTEGA YOSMEL ENRIQUE",
         "CLAUDIA PATRICIA CHAUSTRE SANCHEZ" vs "CHAUSTRE CLAUDIA").
"""
import re
import unicodedata
from difflib import SequenceMatcher
from decimal import Decimal

from django.db import transaction

from apps.profesores.models import Profesor
from apps.asignaciones.models import Asignacion
from apps.funciones_adicionales.models import FuncionAdicional


def normalizar_nombre(texto):
    """Normaliza a MAYÚSCULAS sin tildes y espacios simples."""
    if not texto:
        return ''
    s = unicodedata.normalize('NFKD', str(texto).strip())
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r'[^A-Za-z0-9\s]', ' ', s)
    return re.sub(r'\s+', ' ', s).upper().strip()


def tokens_nombre(texto):
    """Lista de palabras significativas (excluyendo preposiciones cortas como DE, LA, DEL)."""
    stop = {'DE', 'DEL', 'LA', 'LAS', 'LOS', 'Y', 'E'}
    return [t for t in normalizar_nombre(texto).split() if len(t) >= 2 and t not in stop]


def es_identificacion_pendiente(identificacion):
    """Retorna True si la identificación es temporal (ej. PEND-0001)."""
    return (identificacion or '').strip().upper().startswith('PEND-')


def puntaje_similitud_nombres(nombre_a, nombre_b):
    """
    Calcula un puntaje de coincidencia entre dos nombres sin importar el orden
    (NOMBRES APELLIDOS vs APELLIDOS NOMBRES), tolerando segundo nombre ausente
    o pequeñas diferencias ortográficas (1 letra).
    Retorna (coincide: bool, score: float, motivo: str).
    """
    na = normalizar_nombre(nombre_a)
    nb = normalizar_nombre(nombre_b)
    if not na or not nb:
        return False, 0.0, ''

    if na == nb:
        return True, 1.0, 'Nombre exacto'

    ta = tokens_nombre(na)
    tb = tokens_nombre(nb)
    if len(ta) < 2 or len(tb) < 2:
        return False, 0.0, ''

    # 1. Mismo conjunto exacto de palabras en distinto orden
    if set(ta) == set(tb):
        return True, 0.99, 'Mismo nombre (orden Apellidos/Nombres)'

    # 2. Emparejar cada palabra del conjunto menor contra una palabra distinta del mayor
    menor, mayor = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    usados = set()
    ratios = []
    exactos = 0

    for w in menor:
        mejor_r = 0.0
        mejor_idx = -1
        for idx_m, wm in enumerate(mayor):
            if idx_m in usados:
                continue
            r = 1.0 if w == wm else SequenceMatcher(None, w, wm).ratio()
            if r > mejor_r:
                mejor_r = r
                mejor_idx = idx_m
        # Umbral estricto por palabra (>= 0.80 permite 1 letra distinta en palabras >=5 letras)
        umbral_palabra = 1.0 if len(w) <= 3 else 0.80
        if mejor_idx >= 0 and mejor_r >= umbral_palabra:
            usados.add(mejor_idx)
            ratios.append(mejor_r)
            if mejor_r == 1.0:
                exactos += 1
        else:
            return False, 0.0, ''

    promedio = sum(ratios) / len(ratios)
    # Si el nombre menor solo tiene 2 palabras (ej. "CHAUSTRE CLAUDIA"), ambas deben ser exactas (>=0.92)
    if len(menor) == 2 and promedio < 0.92:
        return False, 0.0, ''

    if exactos == len(menor):
        return True, round(0.95 - 0.01 * (len(mayor) - len(menor)), 3), 'Coincidencia de nombres/apellidos (segundo nombre parcial)'
    return True, round(promedio * 0.94, 3), 'Coincidencia aproximada (variación ortográfica menor)'


def buscar_profesor_coincidente(nombre_buscado, profesores_lista):
    """
    Busca el mejor profesor coincidente en una lista de objetos Profesor.
    Prioriza profesores con cédula real (no PEND-).
    Retorna el Profesor si hay una coincidencia única y confiable, o None.
    """
    candidatos = []
    for p in profesores_lista:
        ok, score, _ = puntaje_similitud_nombres(nombre_buscado, p.nombres)
        if ok:
            es_real = 0 if es_identificacion_pendiente(p.identificacion) else 1
            candidatos.append((score, es_real, p))

    if not candidatos:
        return None

    candidatos.sort(key=lambda x: (x[0], x[1]), reverse=True)
    mejor_score, mejor_real, mejor_prof = candidatos[0]

    # Si hay empate exacto entre dos profesores reales distintos, no adivinar
    if len(candidatos) > 1:
        seg_score, seg_real, _ = candidatos[1]
        if abs(mejor_score - seg_score) < 0.01 and mejor_real == seg_real:
            return None

    return mejor_prof


def detectar_pares_duplicados():
    """
    Detecta pares (oficial, duplicado) donde:
      - 'duplicado' es un registro PEND-XXXX (o sin cédula real/sin contacto)
      - 'oficial' es el profesor con cédula real (comenzando por apellidos, con correo/celular/datos)
      - O dos registros con el mismo nombre donde uno no tiene asignaciones y el otro sí.

    Retorna lista de diccionarios listos para vista previa y unificación.
    """
    profesores = list(Profesor.objects.all().order_by('nombres'))

    # Precalcular conteos de asignaciones y funciones adicionales
    conteo_asig = {}
    conteo_func = {}
    for p in profesores:
        conteo_asig[p.pk] = Asignacion.objects.filter(profesor=p).count()
        conteo_func[p.pk] = FuncionAdicional.objects.filter(profesor=p).count()

    pendientes = [p for p in profesores if es_identificacion_pendiente(p.identificacion)]
    reales = [p for p in profesores if not es_identificacion_pendiente(p.identificacion)]

    pares = []
    usados_origen = set()
    usados_destino = set()

    # 1. Emparejar cada profesor PEND-XXXX con su contraparte oficial (cédula real)
    for dup in pendientes:
        mejor = None
        mejor_score = 0.0
        mejor_motivo = ''
        for real in reales:
            if real.pk in usados_destino:
                continue
            ok, score, motivo = puntaje_similitud_nombres(dup.nombres, real.nombres)
            if ok and score > mejor_score:
                mejor = real
                mejor_score = score
                mejor_motivo = motivo

        if mejor:
            usados_origen.add(dup.pk)
            usados_destino.add(mejor.pk)
            pares.append({
                'oficial': mejor,
                'duplicado': dup,
                'asig_oficial': conteo_asig[mejor.pk],
                'asig_duplicado': conteo_asig[dup.pk],
                'func_oficial': conteo_func[mejor.pk],
                'func_duplicado': conteo_func[dup.pk],
                'score': int(round(mejor_score * 100)),
                'motivo': mejor_motivo,
            })

    # 2. Detectar también duplicados donde ambos tienen cédula no-PEND pero el mismo nombre (ej. uno sin asignaciones)
    reales_restantes = [p for p in reales if p.pk not in usados_destino]
    vistos_real = set()
    for i, p1 in enumerate(reales_restantes):
        if p1.pk in vistos_real:
            continue
        for p2 in reales_restantes[i + 1:]:
            if p2.pk in vistos_real:
                continue
            ok, score, motivo = puntaje_similitud_nombres(p1.nombres, p2.nombres)
            if ok and score >= 0.95:
                # Conservar el que tenga más datos de contacto o más asignaciones
                datos1 = sum(bool(x) for x in [p1.correo, p1.telefono, p1.especialidad])
                datos2 = sum(bool(x) for x in [p2.correo, p2.telefono, p2.especialidad])
                if (datos1, conteo_asig[p1.pk]) >= (datos2, conteo_asig[p2.pk]):
                    oficial, duplicado = p1, p2
                else:
                    oficial, duplicado = p2, p1
                # Solo sugerir si al menos uno de los dos no tiene asignaciones (evita fusionar homónimos activos)
                if conteo_asig[duplicado.pk] == 0 or conteo_asig[oficial.pk] == 0:
                    vistos_real.add(p1.pk)
                    vistos_real.add(p2.pk)
                    pares.append({
                        'oficial': oficial,
                        'duplicado': duplicado,
                        'asig_oficial': conteo_asig[oficial.pk],
                        'asig_duplicado': conteo_asig[duplicado.pk],
                        'func_oficial': conteo_func[oficial.pk],
                        'func_duplicado': conteo_func[duplicado.pk],
                        'score': int(round(score * 100)),
                        'motivo': motivo,
                    })
                    break

    return pares


def unificar_par_profesores(profesor_oficial, profesor_duplicado):
    """
    Unifica 'profesor_duplicado' dentro de 'profesor_oficial':
      - Conserva el nombre (con apellidos primero), cédula real, correo, celular, área,
        vinculación, formación, categoría y especialidad de 'profesor_oficial'
        (completando campos vacíos si 'profesor_duplicado' los tenía).
      - Transfiere TODAS las Asignaciones y Funciones Adicionales de 'profesor_duplicado'
        a 'profesor_oficial'.
      - Elimina 'profesor_duplicado'.
    """
    if profesor_oficial.pk == profesor_duplicado.pk:
        raise ValueError('No puede unificar un profesor consigo mismo.')

    with transaction.atomic():
        # Completar campos vacíos en el oficial solo si faltaran
        cambios = []
        if not profesor_oficial.correo and profesor_duplicado.correo:
            profesor_oficial.correo = profesor_duplicado.correo
            cambios.append('correo')
        if not profesor_oficial.telefono and profesor_duplicado.telefono:
            profesor_oficial.telefono = profesor_duplicado.telefono
            cambios.append('telefono')
        if not profesor_oficial.especialidad and profesor_duplicado.especialidad:
            profesor_oficial.especialidad = profesor_duplicado.especialidad
            cambios.append('especialidad')
        if not profesor_oficial.fecha_cumpleanos and profesor_duplicado.fecha_cumpleanos:
            profesor_oficial.fecha_cumpleanos = profesor_duplicado.fecha_cumpleanos
            cambios.append('fecha_cumpleanos')
        if not profesor_oficial.activo and profesor_duplicado.activo:
            profesor_oficial.activo = True
            cambios.append('activo')
        if cambios:
            profesor_oficial.save(update_fields=cambios)

        # 1. Transferir todas las Asignaciones
        asigs_movidas = Asignacion.objects.filter(profesor=profesor_duplicado).update(
            profesor=profesor_oficial
        )

        # 2. Transferir o fusionar Funciones Adicionales por periodo
        funcs_movidas = 0
        for fa_dup in list(FuncionAdicional.objects.filter(profesor=profesor_duplicado)):
            fa_of = FuncionAdicional.objects.filter(
                profesor=profesor_oficial,
                periodo=fa_dup.periodo,
            ).first()
            if fa_of is None:
                fa_dup.profesor = profesor_oficial
                fa_dup.save(update_fields=['profesor'])
                funcs_movidas += 1
            else:
                # Si el oficial tenía 0h y el duplicado tenía las actividades importadas, copiarlas
                if fa_of.horas_otras_actividades == Decimal('0.00') and fa_dup.horas_otras_actividades > Decimal('0.00'):
                    fa_of.horas_otras_actividades = fa_dup.horas_otras_actividades
                if not fa_of.descripcion_actividad and fa_dup.descripcion_actividad:
                    fa_of.descripcion_actividad = fa_dup.descripcion_actividad
                elif fa_dup.descripcion_actividad and fa_dup.descripcion_actividad not in fa_of.descripcion_actividad:
                    fa_of.descripcion_actividad = f"{fa_of.descripcion_actividad}\n{fa_dup.descripcion_actividad}".strip()
                fa_of.save()
                fa_dup.delete()
                funcs_movidas += 1

        # 3. Eliminar el profesor duplicado
        nombre_eliminado = profesor_duplicado.nombres
        id_eliminado = profesor_duplicado.identificacion
        profesor_duplicado.delete()

        return {
            'oficial': profesor_oficial.nombres,
            'identificacion_oficial': profesor_oficial.identificacion,
            'eliminado': nombre_eliminado,
            'identificacion_eliminada': id_eliminado,
            'asignaciones_movidas': asigs_movidas,
            'funciones_movidas': funcs_movidas,
        }
