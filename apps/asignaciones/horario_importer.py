"""
Importador masivo de Horarios Docentes en formato institucional PM-DO-CIB-FO14
(Excel .xlsx multi-hoja o archivo/texto .csv).

Soporta:
- Lectura automática de bloques por docente (Mañana, Mediodía y Tarde, Noche).
- Fusión automática de franjas consecutivas del mismo curso/grupo/aula en bloques limpios
  (ej. 08:00-09:00 + 09:00-10:00 + 10:00-11:00 -> 08:00-11:00).
- Aulas vacías ("Aula:") quedan como "Por asignar" (espacio=None) para editarlas después
  sin generar falsos cruces de salón.
- Carga automática de la sección "OTRAS ACTIVIDADES" en el módulo Funciones Adicionales.
- Emparejamiento inteligente sin tildes de Profesores, Programas, Cursos y Espacios existentes,
  creando automáticamente los faltantes si se habilita.
"""
import csv
import io
import re
import unicodedata
from datetime import time
from decimal import Decimal, InvalidOperation

from django.db import transaction
from openpyxl import load_workbook

from apps.profesores.models import Profesor
from apps.profesores.unificador import buscar_profesor_coincidente
from apps.materias.models import Materia, Programa
from apps.espacios.models import EspacioFisico
from apps.asignaciones.models import Asignacion
from apps.funciones_adicionales.models import FuncionAdicional, MAX_HORAS_SEMANALES


DIAS_MAP = {
    'LUNES': 'lunes',
    'MARTES': 'martes',
    'MIERCOLES': 'miercoles',
    'JUEVES': 'jueves',
    'VIERNES': 'viernes',
    'SABADO': 'sabado',
    'DOMINGO': 'domingo',
}

RE_HORA_RANGO = re.compile(
    r'(\d{1,2})\s*:\s*(\d{2})\s*-\s*(\d{1,2})\s*:\s*(\d{2})\s*(a\.?\s*m\.?|p\.?\s*m\.?)?',
    re.IGNORECASE,
)
RE_PERIODO = re.compile(r'Periodo\s+(\d{4}-\d+)', re.IGNORECASE)
RE_SEMESTRE = re.compile(r'^(.*?)\s*-\s*SEM\.?\s*(\d{1,2})\s*$', re.IGNORECASE)
RE_CODIGO_CURSO = re.compile(r'^(.*?)\s*\(\s*([A-Za-z0-9\-_]+)\s*\)\s*$')


def _norm(texto):
    """Normaliza texto en mayúsculas, sin tildes y espacios colapsados."""
    if texto is None:
        return ''
    s = str(texto).strip()
    s = unicodedata.normalize('NFKD', s)
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r'\s+', ' ', s).upper().strip()
    return s


def _cell_str(val):
    if val is None:
        return ''
    return str(val).strip()


def _parse_hora_rango(texto):
    """Parsea rangos como '6:00 - 7:00 a.m.', '12:00 -13:00 p.m.', '18:00 -18:45 p.m.'."""
    m = RE_HORA_RANGO.search(texto or '')
    if not m:
        return None
    h1, m1, h2, m2 = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
    sufijo = (m.group(5) or '').lower().replace('.', '').replace(' ', '')

    # Convertir a 24h solo si viene en formato 12h con p.m. (ej: 2:00 - 3:00 p.m.)
    if sufijo == 'pm':
        if 1 <= h1 <= 11:
            h1 += 12
        if 1 <= h2 <= 11:
            h2 += 12

    if not (0 <= h1 <= 23 and 0 <= h2 <= 23 and 0 <= m1 <= 59 and 0 <= m2 <= 59):
        return None
    hi = time(h1, m1)
    hf = time(h2, m2)
    if hi >= hf:
        return None
    return hi, hf


def _extraer_filas_de_xlsx(archivo):
    """Convierte todas las hojas PM-DO-CIB-FO14 de un libro .xlsx en una lista de filas."""
    wb = load_workbook(archivo, data_only=True)
    todas = []
    for ws in wb.worksheets:
        filas_hoja = []
        for row in ws.iter_rows(values_only=True):
            filas_hoja.append([_cell_str(v) for v in row])
        # Saltar hojas de resumen que no tienen fila DOCENTE:
        tiene_docente = any(
            len(r) > 0 and _norm(r[0]).startswith('DOCENTE')
            for r in filas_hoja
        )
        if tiene_docente:
            todas.extend(filas_hoja)
    return todas


def _extraer_filas_de_csv_texto(texto):
    """Convierte texto CSV en una lista de filas (detectando delimitador ',' o ';')."""
    texto_limpio = texto.lstrip('\ufeff')
    muestra = texto_limpio[:4000]
    delimiter = ';' if muestra.count(';') > muestra.count(',') else ','
    reader = csv.reader(io.StringIO(texto_limpio), delimiter=delimiter)
    return [[_cell_str(c) for c in row] for row in reader]


def _parsear_bloques_pm_do_cib_fo14(filas):
    """
    Parsea una secuencia de filas en formato PM-DO-CIB-FO14 (una o varias hojas de docentes).
    Retorna:
      {
        'periodo_detectado': '2027-1' o '',
        'area_detectada': 'ciencias_exactas' / 'ciencias_naturales' / 'laboratorios' o '',
        'docentes': [
            {
                'nombre': 'EDWIN ACEVEDO RODRIGUEZ',
                'bloques': [
                    {
                        'dia_semana': 'lunes',
                        'hora_inicio': time(8, 0),
                        'hora_fin': time(11, 0),
                        'programa': 'INGENIERIA DE SISTEMAS',
                        'semestre': 4,
                        'curso_nombre': 'FISICA ELECTRICIDAD Y MAGNETISMO',
                        'curso_codigo': '5093',
                        'grupo': 'T01',
                        'aula': '',
                    }, ...
                ],
                'otras_actividades': [('TUTORIAS CAMFI', Decimal('5')), ...],
                'horas_otras': Decimal('16'),
                'descripcion_otras': '...',
                'ajustes': ['...'],
            }, ...
        ]
      }
    """
    periodo_detectado = ''
    area_detectada = ''

    # Encontrar todos los índices donde comienza un docente ("DOCENTE:")
    indices_docente = []
    for idx, row in enumerate(filas):
        row_joined = ' '.join(c for c in row if c)
        if not periodo_detectado:
            mp = RE_PERIODO.search(row_joined)
            if mp:
                periodo_detectado = mp.group(1)
        if not area_detectada:
            rn = _norm(row_joined)
            if 'CIENCIAS EXACTAS' in rn:
                area_detectada = Asignacion.AREA_EXACTAS
            elif 'CIENCIAS NATURALES' in rn:
                area_detectada = Asignacion.AREA_NATURALES
            elif 'LABORATORIO' in rn:
                area_detectada = Asignacion.AREA_LABORATORIOS

        if row and _norm(row[0]).startswith('DOCENTE'):
            indices_docente.append(idx)

    docentes = []
    for pos, start_idx in enumerate(indices_docente):
        end_idx = indices_docente[pos + 1] if pos + 1 < len(indices_docente) else len(filas)
        # Retroceder hasta 5 filas antes del siguiente DOCENTE si pertenecen al encabezado del siguiente
        if pos + 1 < len(indices_docente):
            for back in range(1, 7):
                check_i = indices_docente[pos + 1] - back
                if check_i <= start_idx:
                    break
                joined_b = _norm(' '.join(filas[check_i]))
                if 'UNIVERSIDAD SIMON BOLIVAR' in joined_b or 'PM-DO-CIB-FO14' in joined_b:
                    end_idx = check_i
                    break

        bloque_filas = filas[start_idx:end_idx]
        # Nombre del docente: primera celda no vacía después de col 0
        row_doc = bloque_filas[0]
        docente_nombre = ''
        for cell in row_doc[1:]:
            if cell:
                docente_nombre = cell.strip()
                break
        if not docente_nombre:
            continue

        # Mapa de columnas de días (actualizable en cada sub-encabezado MAÑANA/TARDE/NOCHE)
        day_cols = {}
        raw_slots = []
        otras_actividades = []
        ajustes = []

        i = 1
        n = len(bloque_filas)
        en_otras = False
        en_ajustes = False

        while i < n:
            row = bloque_filas[i]
            c0_norm = _norm(row[0]) if row else ''

            # Detectar sección OTRAS ACTIVIDADES
            if c0_norm.startswith('OTRAS ACTIVIDADES'):
                en_otras = True
                en_ajustes = False
                i += 1
                continue

            # Detectar sección AJUSTES REALIZADOS
            if c0_norm.startswith('AJUSTES REALIZADOS'):
                en_otras = False
                en_ajustes = True
                i += 1
                continue

            if en_otras:
                if not any(row):
                    en_otras = False
                    i += 1
                    continue
                act_nombre = row[0].strip() if row else ''
                act_norm = _norm(act_nombre)
                if act_nombre and 'SIN OTRAS ACTIVIDADES' not in act_norm:
                    horas_val = None
                    for cell in row[1:]:
                        if cell:
                            try:
                                horas_val = Decimal(cell.replace(',', '.'))
                                break
                            except InvalidOperation:
                                continue
                    if horas_val is not None:
                        otras_actividades.append((act_nombre, horas_val))
                i += 1
                continue

            if en_ajustes:
                if not any(row):
                    en_ajustes = False
                    i += 1
                    continue
                txt_aj = ' '.join(c for c in row if c).strip()
                if txt_aj:
                    ajustes.append(txt_aj)
                i += 1
                continue

            # Detectar fila de encabezados de días (LUNES, MARTES, ...)
            dias_en_fila = {}
            for col_idx, cell in enumerate(row):
                cn = _norm(cell)
                if cn in DIAS_MAP:
                    dias_en_fila[col_idx] = DIAS_MAP[cn]
            if len(dias_en_fila) >= 3:
                day_cols = dias_en_fila
                i += 1
                continue

            # Detectar fila de franja horaria (ej. '6:00 - 7:00 a.m.', '18:00 -18:45 p.m.')
            rango = _parse_hora_rango(row[0] if row else '')
            if rango and day_cols:
                hi, hf = rango
                row_curso = bloque_filas[i + 1] if i + 1 < n else []
                row_meta = bloque_filas[i + 2] if i + 2 < n else []

                for col_idx, dia_key in day_cols.items():
                    prog_raw = row[col_idx].strip() if col_idx < len(row) else ''
                    curso_raw = row_curso[col_idx].strip() if col_idx < len(row_curso) else ''
                    aula_raw = row_meta[col_idx].strip() if col_idx < len(row_meta) else ''
                    grupo_raw = row_meta[col_idx + 1].strip() if (col_idx + 1) < len(row_meta) else ''

                    if not curso_raw and not prog_raw:
                        continue

                    # Parsear programa y semestre
                    prog_nombre = prog_raw
                    semestre = 1
                    ms = RE_SEMESTRE.match(prog_raw)
                    if ms:
                        prog_nombre = ms.group(1).strip()
                        try:
                            semestre = max(1, min(10, int(ms.group(2))))
                        except ValueError:
                            semestre = 1

                    # Parsear curso y código entre paréntesis
                    curso_nombre = curso_raw
                    curso_codigo = ''
                    mc = RE_CODIGO_CURSO.match(curso_raw)
                    if mc:
                        curso_nombre = mc.group(1).strip()
                        curso_codigo = mc.group(2).strip().upper()

                    # Parsear Aula: y Grupo:
                    aula_limpia = re.sub(r'^aula\s*:?\s*', '', aula_raw, flags=re.IGNORECASE).strip()
                    grupo_limpio = re.sub(r'^grupo\s*:?\s*', '', grupo_raw, flags=re.IGNORECASE).strip()
                    if not grupo_limpio:
                        grupo_limpio = 'T01'

                    raw_slots.append({
                        'dia_semana': dia_key,
                        'hora_inicio': hi,
                        'hora_fin': hf,
                        'es_noche': hi >= time(18, 0),
                        'programa': prog_nombre,
                        'semestre': semestre,
                        'curso_nombre': curso_nombre,
                        'curso_codigo': curso_codigo,
                        'grupo': grupo_limpio,
                        'aula': aula_limpia,
                    })

                i += 3
                continue

            i += 1

        # Fusionar franjas horarias consecutivas del mismo curso/grupo/aula/día
        dia_orden = {k: idx_d for idx_d, (k, _) in enumerate(Asignacion.DIA_CHOICES)}
        raw_slots.sort(key=lambda s: (dia_orden.get(s['dia_semana'], 99), s['hora_inicio']))

        bloques_fusionados = []
        for slot in raw_slots:
            if bloques_fusionados:
                prev = bloques_fusionados[-1]
                mismo_curso = (
                    prev['dia_semana'] == slot['dia_semana']
                    and prev['hora_fin'] == slot['hora_inicio']
                    and prev['es_noche'] == slot['es_noche']
                    and _norm(prev['curso_nombre']) == _norm(slot['curso_nombre'])
                    and _norm(prev['curso_codigo']) == _norm(slot['curso_codigo'])
                    and _norm(prev['programa']) == _norm(slot['programa'])
                    and _norm(prev['grupo']) == _norm(slot['grupo'])
                    and _norm(prev['aula']) == _norm(slot['aula'])
                )
                if mismo_curso:
                    prev['hora_fin'] = slot['hora_fin']
                    continue
            bloques_fusionados.append(dict(slot))

        horas_otras = sum((h for _, h in otras_actividades), Decimal('0.00')).quantize(Decimal('0.01'))
        lineas_desc = []
        for act_nom, h_val in otras_actividades:
            h_txt = f"{int(h_val)}" if h_val == int(h_val) else f"{h_val}"
            lineas_desc.append(f"- {act_nom} ({h_txt} h)")
        descripcion_otras = '\n'.join(lineas_desc)

        docentes.append({
            'nombre': docente_nombre,
            'bloques': bloques_fusionados,
            'otras_actividades': otras_actividades,
            'horas_otras': horas_otras,
            'descripcion_otras': descripcion_otras,
            'ajustes': ajustes,
        })

    return {
        'periodo_detectado': periodo_detectado,
        'area_detectada': area_detectada,
        'docentes': docentes,
    }


def _buscar_profesor_existente(nombre, cache_profs, areas_preferidas=None):
    """Busca primero entre profesores de las áreas preferidas y luego en todo el catálogo."""
    norm_busq = _norm(nombre)
    if norm_busq in cache_profs:
        return cache_profs[norm_busq]

    todos = list(cache_profs.values())
    if areas_preferidas:
        del_area = [p for p in todos if p.area in areas_preferidas]
        match_area = buscar_profesor_coincidente(nombre, del_area)
        if match_area is not None:
            cache_profs[norm_busq] = match_area
            return match_area

    coincidente = buscar_profesor_coincidente(nombre, todos)
    if coincidente is not None:
        cache_profs[norm_busq] = coincidente
        return coincidente
    return None


def _crear_profesor_nuevo(nombre, area_profesor_default, cache_profs, stats):
    """Crea un profesor temporal solo cuando no existe coincidencia en ningún área."""
    norm_busq = _norm(nombre)
    base_num = Profesor.objects.count() + 1
    ident = f"PEND-{base_num:04d}"
    while Profesor.objects.filter(identificacion=ident).exists():
        base_num += 1
        ident = f"PEND-{base_num:04d}"

    prof = Profesor.objects.create(
        nombres=nombre.strip(),
        tipo_documento=Profesor.TIPO_DOC_CC,
        identificacion=ident,
        area=area_profesor_default,
        tipo_vinculacion=Profesor.VINC_TC,
        nivel_formacion=Profesor.FORM_MAGISTER,
        categoria_894_833=Profesor.CAT_NO_CATEGORIZADO,
        activo=True,
    )
    cache_profs[norm_busq] = prof
    stats['profesores_creados'] += 1
    return prof


def _obtener_o_crear_programa(nombre_programa, cache_progs, stats):
    if not nombre_programa:
        return None
    norm_p = _norm(nombre_programa)
    if norm_p in cache_progs:
        return cache_progs[norm_p]

    # Crear código único legible
    palabras = [w for w in re.sub(r'[^A-Z0-9 ]', '', norm_p).split() if len(w) > 2]
    sigla = ''.join(w[:3] for w in palabras[:4])[:14] or 'PRG'
    codigo = sigla
    suf = 1
    while Programa.objects.filter(codigo=codigo).exists():
        codigo = f"{sigla[:11]}{suf:02d}"
        suf += 1

    prog = Programa.objects.create(
        codigo=codigo,
        nombre=nombre_programa.strip()[:200],
        activo=True,
    )
    cache_progs[norm_p] = prog
    stats['programas_creados'] += 1
    return prog


def _obtener_o_crear_curso(curso_nombre, curso_codigo, programa_obj, semestre, cache_cod, cache_nom, stats):
    norm_nom = _norm(curso_nombre)
    cod = (curso_codigo or '').strip().upper()
    prog_id = programa_obj.pk if programa_obj else None

    if cod:
        clave_cod_prog = (cod, prog_id)
        existente = cache_cod.get(clave_cod_prog)
        if existente:
            ex_norm = _norm(existente.nombre)
            # Evitar colisión de códigos compartidos entre asignaturas distintas (ej. CAMFI FISICA vs MATEMATICAS 5189)
            es_camfi_distinto = (
                ('CAMFI' in norm_nom or 'CURSO BASICO' in norm_nom)
                and ex_norm != norm_nom
                and (
                    ('FISICA' in norm_nom and 'MATEMATICA' in ex_norm)
                    or ('MATEMATICA' in norm_nom and 'FISICA' in ex_norm)
                    or ('BIOLOGIA' in norm_nom and 'BIOLOGIA' not in ex_norm)
                    or ('QUIMICA' in norm_nom and 'QUIMICA' not in ex_norm)
                )
            )
            if not es_camfi_distinto:
                return existente

            if 'MATEMATICA' in norm_nom:
                cod_alt = f"{cod}-MAT"
            elif 'FISICA' in norm_nom:
                cod_alt = f"{cod}-FIS"
            elif 'QUIMICA' in norm_nom:
                cod_alt = f"{cod}-QUI"
            elif 'BIOLOGIA' in norm_nom:
                cod_alt = f"{cod}-BIO"
            else:
                cod_alt = f"{cod}-2"

            if (cod_alt, prog_id) in cache_cod:
                return cache_cod[(cod_alt, prog_id)]
            cod = cod_alt

        # Crear curso nuevo con el código para este programa (soporta cursos transversales)
        mat = Materia.objects.create(
            codigo=cod[:25],
            nombre=curso_nombre.strip()[:200],
            programa=programa_obj,
            semestre=semestre or 1,
            creditos=3,
            activo=True,
        )
        cache_cod[(cod, prog_id)] = mat
        cache_nom[(norm_nom, prog_id)] = mat
        stats['cursos_creados'] += 1
        return mat

    # Curso sin código (ej. ALGORITMIA Y PROGRAMACION I)
    clave_nom = (norm_nom, programa_obj.pk if programa_obj else None)
    if clave_nom in cache_nom:
        return cache_nom[clave_nom]

    # Buscar por nombre normalizado sin importar programa
    for (kn, _), m_obj in cache_nom.items():
        if kn == norm_nom:
            return m_obj

    base_cod = 'SC-' + re.sub(r'[^A-Z0-9]', '', norm_nom)[:10]
    cod_gen = base_cod
    suf = 1
    while Materia.objects.filter(codigo=cod_gen).exists():
        cod_gen = f"{base_cod[:18]}-{suf}"
        suf += 1

    mat = Materia.objects.create(
        codigo=cod_gen[:25],
        nombre=curso_nombre.strip()[:200],
        programa=programa_obj,
        semestre=semestre or 1,
        creditos=3,
        activo=True,
    )
    cache_cod[cod_gen] = mat
    cache_nom[clave_nom] = mat
    stats['cursos_creados'] += 1
    return mat


def _buscar_espacio(aula_nombre, cache_espacios):
    if not aula_nombre:
        return None
    norm_a = _norm(aula_nombre)
    if norm_a in cache_espacios:
        return cache_espacios[norm_a]
    for k, e in cache_espacios.items():
        if norm_a in k or k in norm_a:
            return e
    return None


COORDINACION_A_AREAS_PROFESOR = {
    Asignacion.AREA_EXACTAS: {Profesor.AREA_CIENCIAS_EXACTAS},
    Asignacion.AREA_NATURALES: {Profesor.AREA_CIENCIAS_NATURALES},
    Asignacion.AREA_LABORATORIOS: {Profesor.AREA_CIENCIAS_NATURALES, Profesor.AREA_CIENCIAS_EXACTAS},
}


def importar_horarios_pm_do_cib_fo14(
    archivo=None,
    texto_csv='',
    periodo='',
    area_coordinacion='',
    usuario=None,
    reemplazar_docentes_periodo=False,
    importar_otras_actividades=True,
    restringir_al_area=True,
    proteger_con_horario=True,
):
    """
    Importa horarios de profesores en formato PM-DO-CIB-FO14 desde archivo .xlsx/.csv o texto CSV.
    Protecciones activas por defecto:
    - restringir_al_area=True: solo modifica profesores cuya área corresponde a la coordinación que importa;
      los profesores pertenecientes a otra área se omiten sin tocar sus horarios ni funciones.
    - proteger_con_horario=True: omite sin modificar a los profesores que ya tienen horarios cargados
      en el periodo (salvo que se active explícitamente reemplazar_docentes_periodo=True).
    """
    if archivo is not None:
        nombre_arch = (getattr(archivo, 'name', '') or '').lower()
        if nombre_arch.endswith('.xlsx') or nombre_arch.endswith('.xlsm'):
            filas = _extraer_filas_de_xlsx(archivo)
        else:
            raw_bytes = archivo.read()
            try:
                contenido = raw_bytes.decode('utf-8-sig')
            except UnicodeDecodeError:
                contenido = raw_bytes.decode('latin-1')
            filas = _extraer_filas_de_csv_texto(contenido)
    elif texto_csv and texto_csv.strip():
        filas = _extraer_filas_de_csv_texto(texto_csv)
    else:
        raise ValueError('Debe subir un archivo Excel/CSV o pegar el contenido CSV de horarios.')

    parsed = _parsear_bloques_pm_do_cib_fo14(filas)
    docentes_data = parsed['docentes']
    if not docentes_data:
        raise ValueError(
            'No se encontraron bloques con encabezado "DOCENTE:" en formato PM-DO-CIB-FO14. '
            'Verifique que el archivo corresponda al formato de horarios por profesor.'
        )

    periodo_final = (periodo or '').strip() or parsed['periodo_detectado'] or '2027-1'
    area_final = (area_coordinacion or '').strip() or parsed['area_detectada'] or Asignacion.AREA_EXACTAS
    area_final_label = dict(Asignacion.AREA_CHOICES).get(area_final, area_final)

    area_prof_default = {
        Asignacion.AREA_EXACTAS: Profesor.AREA_CIENCIAS_EXACTAS,
        Asignacion.AREA_NATURALES: Profesor.AREA_CIENCIAS_NATURALES,
        Asignacion.AREA_LABORATORIOS: Profesor.AREA_CIENCIAS_NATURALES,
    }.get(area_final, Profesor.AREA_CIENCIAS_EXACTAS)

    areas_permitidas = COORDINACION_A_AREAS_PROFESOR.get(area_final) if restringir_al_area else None

    # Precargar catálogos existentes en caché normalizado
    cache_profs = {_norm(p.nombres): p for p in Profesor.objects.all()}
    cache_progs = {_norm(pr.nombre): pr for pr in Programa.objects.all()}
    cache_cod = {(m.codigo.strip().upper(), m.programa_id): m for m in Materia.objects.select_related('programa').all()}
    cache_nom = {(_norm(m.nombre), m.programa_id): m for m in Materia.objects.all()}
    cache_espacios = {_norm(e.nombre): e for e in EspacioFisico.objects.filter(activo=True)}

    stats = {
        'periodo': periodo_final,
        'area_coordinacion': area_final,
        'area_coordinacion_label': area_final_label,
        'docentes_procesados': 0,
        'profesores_omitidos_otra_area': 0,
        'profesores_protegidos_con_horario': 0,
        'profesores_creados': 0,
        'programas_creados': 0,
        'cursos_creados': 0,
        'asignaciones_creadas': 0,
        'asignaciones_omitidas': 0,
        'asignaciones_reemplazadas': 0,
        'funciones_actualizadas': 0,
        'horas_clase_importadas': Decimal('0.00'),
        'horas_otras_importadas': Decimal('0.00'),
        'advertencias': [],
        'detalle_docentes': [],
    }

    with transaction.atomic():
        for doc in docentes_data:
            prof = _buscar_profesor_existente(doc['nombre'], cache_profs, areas_preferidas=areas_permitidas)
            era_existente = prof is not None

            # 1. Protección por Área: si el profesor existe y pertenece a otra área distinta a la coordinación, omitir sin tocarlo
            if era_existente and areas_permitidas and prof.area not in areas_permitidas:
                stats['profesores_omitidos_otra_area'] += 1
                stats['asignaciones_omitidas'] += len(doc['bloques'])
                stats['advertencias'].append(
                    f"{prof.nombres}: omitido sin modificar porque pertenece a {prof.get_area_display()} "
                    f"(no corresponde a la coordinación {area_final_label})."
                )
                stats['detalle_docentes'].append({
                    'profesor': prof.nombres,
                    'area': prof.get_area_display(),
                    'estado': f'Omitido (otra área: {prof.get_area_display()})',
                    'estado_badge': 'bg-warning text-dark',
                    'bloques_creados': 0,
                    'bloques_omitidos': len(doc['bloques']),
                    'horas_clase': Decimal('0.00'),
                    'horas_otras': Decimal('0.00'),
                    'total_horas': Decimal('0.00'),
                })
                continue

            # 2. Protección de profesores que YA tienen horarios cargados en este periodo
            if era_existente and proteger_con_horario and not reemplazar_docentes_periodo:
                tiene_horarios = Asignacion.objects.filter(
                    profesor=prof,
                    periodo=periodo_final,
                    activa=True,
                ).exists()
                if tiene_horarios:
                    stats['profesores_protegidos_con_horario'] += 1
                    stats['asignaciones_omitidas'] += len(doc['bloques'])
                    stats['advertencias'].append(
                        f"{prof.nombres}: protegido sin modificar porque ya tiene horarios cargados en {periodo_final}."
                    )
                    stats['detalle_docentes'].append({
                        'profesor': prof.nombres,
                        'area': prof.get_area_display(),
                        'estado': 'Protegido (ya tiene horarios)',
                        'estado_badge': 'bg-info text-dark',
                        'bloques_creados': 0,
                        'bloques_omitidos': len(doc['bloques']),
                        'horas_clase': Decimal('0.00'),
                        'horas_otras': Decimal('0.00'),
                        'total_horas': Decimal('0.00'),
                    })
                    continue

            if not era_existente:
                prof = _crear_profesor_nuevo(doc['nombre'], area_prof_default, cache_profs, stats)

            stats['docentes_procesados'] += 1

            if reemplazar_docentes_periodo:
                borradas, _ = Asignacion.objects.filter(
                    profesor=prof,
                    periodo=periodo_final,
                    area_coordinacion=area_final,
                ).delete()
                stats['asignaciones_reemplazadas'] += borradas

            creadas_doc = 0
            omitidas_doc = 0
            horas_doc = Decimal('0.00')

            for b in doc['bloques']:
                prog_obj = _obtener_o_crear_programa(b['programa'], cache_progs, stats)
                mat_obj = _obtener_o_crear_curso(
                    b['curso_nombre'],
                    b['curso_codigo'],
                    prog_obj,
                    b['semestre'],
                    cache_cod,
                    cache_nom,
                    stats,
                )
                esp_obj = _buscar_espacio(b['aula'], cache_espacios)

                # Evitar duplicados exactos si se vuelve a importar
                ya_existe = Asignacion.objects.filter(
                    profesor=prof,
                    materia=mat_obj,
                    grupo=b['grupo'],
                    periodo=periodo_final,
                    dia_semana=b['dia_semana'],
                    hora_inicio=b['hora_inicio'],
                    hora_fin=b['hora_fin'],
                    activa=True,
                ).exists()
                if ya_existe:
                    omitidas_doc += 1
                    stats['asignaciones_omitidas'] += 1
                    continue

                # Validar cruce global de docente o espacio (si trae espacio)
                cruces = Asignacion.buscar_cruces_globales(
                    profesor_id=prof.pk,
                    espacio_id=esp_obj.pk if esp_obj else None,
                    dia_semana=b['dia_semana'],
                    hora_inicio=b['hora_inicio'],
                    hora_fin=b['hora_fin'],
                    periodo=periodo_final,
                )
                if cruces['cruces_profesor'] or cruces['cruces_espacio']:
                    stats['advertencias'].append(
                        f"{prof.nombres}: cruce detectado en {mat_obj.codigo} - {mat_obj.nombre} "
                        f"({b['dia_semana']} {b['hora_inicio'].strftime('%H:%M')}-{b['hora_fin'].strftime('%H:%M')}); "
                        f"bloque omitido."
                    )
                    omitidas_doc += 1
                    stats['asignaciones_omitidas'] += 1
                    continue

                obs = ''
                if b['aula'] and not esp_obj:
                    obs = f"Aula en formato: {b['aula']} (pendiente de vincular)"

                asig = Asignacion.objects.create(
                    profesor=prof,
                    materia=mat_obj,
                    grupo=b['grupo'],
                    espacio=esp_obj,
                    area_coordinacion=area_final,
                    dia_semana=b['dia_semana'],
                    hora_inicio=b['hora_inicio'],
                    hora_fin=b['hora_fin'],
                    periodo=periodo_final,
                    observaciones=obs,
                    creado_por=usuario,
                    actualizado_por=usuario,
                    activa=True,
                )
                creadas_doc += 1
                stats['asignaciones_creadas'] += 1
                horas_doc += asig.horas_academicas()

            stats['horas_clase_importadas'] += horas_doc

            # Importar OTRAS ACTIVIDADES al módulo Funciones Adicionales
            if importar_otras_actividades:
                # Calcular horas totales de clase actuales del profesor en este periodo
                asigs_prof = Asignacion.objects.filter(
                    profesor=prof,
                    periodo=periodo_final,
                    activa=True,
                )
                horas_clase_tot = sum((a.horas_academicas() for a in asigs_prof), Decimal('0.00')).quantize(Decimal('0.01'))
                horas_otras = doc['horas_otras']
                if horas_clase_tot + horas_otras > MAX_HORAS_SEMANALES:
                    stats['advertencias'].append(
                        f"{prof.nombres}: Horas clase ({horas_clase_tot} h) + Otras actividades ({horas_otras} h) "
                        f"superan las 40 h; se ajustó al máximo disponible para poder guardarlo."
                    )
                    horas_otras = max(Decimal('0.00'), (MAX_HORAS_SEMANALES - horas_clase_tot).quantize(Decimal('0.01')))

                desc = doc['descripcion_otras']
                if doc['ajustes']:
                    notas_txt = '\n'.join(f"[Nota] {aj}" for aj in doc['ajustes'])
                    desc = f"{desc}\n\n{notas_txt}".strip() if desc else notas_txt

                FuncionAdicional.objects.update_or_create(
                    profesor=prof,
                    periodo=periodo_final,
                    defaults={
                        'horas_otras_actividades': horas_otras,
                        'descripcion_actividad': desc,
                        'actualizado_por': usuario,
                    },
                )
                stats['funciones_actualizadas'] += 1
                stats['horas_otras_importadas'] += horas_otras

            stats['detalle_docentes'].append({
                'profesor': prof.nombres,
                'area': prof.get_area_display(),
                'estado': 'Importado',
                'estado_badge': 'bg-success',
                'bloques_creados': creadas_doc,
                'bloques_omitidos': omitidas_doc,
                'horas_clase': horas_doc,
                'horas_otras': doc['horas_otras'],
                'total_horas': (horas_doc + doc['horas_otras']).quantize(Decimal('0.01')),
            })

    stats['horas_clase_importadas'] = stats['horas_clase_importadas'].quantize(Decimal('0.01'))
    stats['horas_otras_importadas'] = stats['horas_otras_importadas'].quantize(Decimal('0.01'))
    return stats
