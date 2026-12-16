"""
Importador masivo de Cursos (y Programas) desde Excel (.xlsx).

Compatible con:
- Plantilla oficial descargable del sistema
- Mallas_Activas_Consolidadas.xlsx (Nombre del programa, Semestre, codigo_curso, Curso, Creditos)
- Cursos.xlsx (CÓDIGO DEL CURSO, NOMBRE DEL CURSO) con programa por defecto opcional
"""
import io
import re
import unicodedata
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment

from .models import Programa, Materia


def _norm(texto):
    if texto is None:
        return ''
    s = str(texto).strip()
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii')
    s = re.sub(r'\s+', ' ', s).upper()
    return s


def _limpiar_codigo(val):
    if val is None:
        return ''
    if isinstance(val, (int, float)):
        return str(int(val)).strip().upper()
    return re.sub(r'\.0$', '', str(val).strip()).upper()[:25]


def _extraer_entero(val, default=1, minimo=1, maximo=12):
    if val is None:
        return default
    m = re.search(r'\d+', str(val))
    if not m:
        return default
    num = int(m.group())
    return max(minimo, min(maximo, num))


def _obtener_o_crear_programa(nombre_programa, cache_programas):
    """Obtiene o crea un Programa por nombre (case-insensitive) generando código único."""
    nombre_limpio = re.sub(r'\s+', ' ', str(nombre_programa).strip())[:200]
    clave = _norm(nombre_limpio)
    if not clave:
        return None, False

    if clave in cache_programas:
        return cache_programas[clave], False

    existente = Programa.objects.filter(nombre__iexact=nombre_limpio).first()
    if existente:
        cache_programas[clave] = existente
        return existente, False

    # Generar código único corto a partir de las iniciales/palabras del programa
    palabras = [p for p in re.findall(r'[A-Z0-9]+', clave) if p not in ('DE', 'LA', 'LAS', 'LOS', 'Y', 'EN', 'DEL', 'A')]
    base = ''.join(p[:3] for p in palabras[:3])[:12] or 'PROG'
    codigo = base
    sufijo = 1
    while Programa.objects.filter(codigo=codigo).exists():
        codigo = f'{base[:15]}-{sufijo}'
        sufijo += 1

    prog = Programa.objects.create(codigo=codigo, nombre=nombre_limpio, activo=True)
    cache_programas[clave] = prog
    return prog, True


def _separar_programa_y_malla(texto_programa):
    """
    Si el programa trae la malla entre paréntesis, ej:
    'ADMINISTRACIÓN DE EMPRESAS (malla 22, 9 semestres)'
    retorna ('ADMINISTRACIÓN DE EMPRESAS', 'Malla 22, 9 semestres').
    """
    s = re.sub(r'\s+', ' ', str(texto_programa).strip())
    m = re.match(r'^(.+?)\s*\(([^)]*malla[^)]*)\)\s*$', s, flags=re.IGNORECASE)
    if m:
        prog_limpio = m.group(1).strip()
        malla_txt = m.group(2).strip()
        if malla_txt:
            malla_txt = malla_txt[0].upper() + malla_txt[1:]
        return prog_limpio, malla_txt[:100]
    return s, ''


def _encontrar_encabezados_cursos(ws):
    for row_idx, row in enumerate(ws.iter_rows(min_row=1, max_row=15, values_only=True), start=1):
        mapa = {}
        for col_idx, cell in enumerate(row):
            h = _norm(cell)
            if not h:
                continue
            if h in ('CODIGO_CURSO', 'CODIGO DEL CURSO', 'CODIGO', 'COD_CURSO', 'NTAASGCOD') or ('CODIGO' in h and 'PROG' not in h):
                mapa.setdefault('codigo', col_idx)
            elif h in ('CURSO', 'NOMBRE DEL CURSO', 'NOMBRE CURSO', 'ASGNOMBRE', 'MATERIA', 'ASIGNATURA') or ('NOMBRE' in h and 'CURSO' in h):
                mapa.setdefault('nombre', col_idx)
            elif 'MALLA' in h:
                mapa.setdefault('tipo_malla', col_idx)
            elif 'PROGRAMA' in h or h == 'PRGNOMBRE':
                mapa.setdefault('programa', col_idx)
            elif 'SEMESTRE' in h:
                mapa.setdefault('semestre', col_idx)
            elif 'CREDITO' in h:
                mapa.setdefault('creditos', col_idx)

        if 'codigo' in mapa and 'nombre' in mapa:
            return row_idx, mapa

    return None, {}


def importar_cursos_desde_excel(archivo, programa_default=None):
    """Importa cursos (y crea programas si vienen en el Excel) desde un archivo .xlsx."""
    wb = load_workbook(archivo, data_only=True)
    ws = wb.active

    header_row, cols = _encontrar_encabezados_cursos(ws)
    if header_row is None:
        for sheet_name in wb.sheetnames:
            ws_cand = wb[sheet_name]
            header_row, cols = _encontrar_encabezados_cursos(ws_cand)
            if header_row is not None:
                ws = ws_cand
                break

    if header_row is None:
        wb.close()
        return {
            'ok': False,
            'error': 'No se encontraron las columnas mínimas requeridas (CÓDIGO DEL CURSO / codigo_curso y NOMBRE DEL CURSO / Curso). Descargue la plantilla de ejemplo.',
            'creados': 0, 'actualizados': 0, 'omitidos': 0, 'programas_creados': 0, 'advertencias': [],
        }

    creados = 0
    actualizados = 0
    omitidos = 0
    programas_creados = 0
    advertencias = []
    cache_programas = {_norm(p.nombre): p for p in Programa.objects.all()}

    def get_val(row, key):
        idx = cols.get(key)
        if idx is None or idx >= len(row):
            return None
        return row[idx]

    for row_num, row in enumerate(ws.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1):
        if not any(cell is not None and str(cell).strip() != '' for cell in row):
            continue

        codigo = _limpiar_codigo(get_val(row, 'codigo'))
        nombre_raw = get_val(row, 'nombre')
        nombre = re.sub(r'\s+', ' ', str(nombre_raw).strip())[:200] if nombre_raw is not None else ''

        if not codigo or not nombre:
            omitidos += 1
            continue

        prog_raw = get_val(row, 'programa')
        malla_raw = get_val(row, 'tipo_malla')
        tipo_malla = re.sub(r'\s+', ' ', str(malla_raw).strip())[:100] if malla_raw is not None else ''

        if prog_raw is not None and str(prog_raw).strip():
            prog_nombre, malla_extraida = _separar_programa_y_malla(prog_raw)
            if not tipo_malla and malla_extraida:
                tipo_malla = malla_extraida
            programa, prog_nuevo = _obtener_o_crear_programa(prog_nombre, cache_programas)
            if prog_nuevo:
                programas_creados += 1
        else:
            programa = programa_default

        semestre = _extraer_entero(get_val(row, 'semestre'), default=1, minimo=1, maximo=10)
        creditos = _extraer_entero(get_val(row, 'creditos'), default=3, minimo=1, maximo=12)

        existente = Materia.objects.filter(
            codigo__iexact=codigo,
            programa=programa,
            tipo_malla__iexact=tipo_malla,
        ).first()
        if existente:
            existente.nombre = nombre
            existente.semestre = semestre
            existente.creditos = creditos
            existente.activo = True
            if tipo_malla:
                existente.tipo_malla = tipo_malla
            existente.save()
            actualizados += 1
        else:
            Materia.objects.create(
                codigo=codigo,
                nombre=nombre,
                programa=programa,
                tipo_malla=tipo_malla,
                semestre=semestre,
                creditos=creditos,
                activo=True,
            )
            creados += 1

    wb.close()
    return {
        'ok': True,
        'error': '',
        'creados': creados,
        'actualizados': actualizados,
        'omitidos': omitidos,
        'programas_creados': programas_creados,
        'advertencias': advertencias[:15],
    }


def generar_plantilla_cursos_excel():
    """Genera una plantilla Excel descargable lista para importar cursos."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Cursos'

    headers = ['Nombre del programa', 'Tipo de malla', 'Semestre', 'codigo_curso', 'Curso', 'Creditos']
    th_fill = PatternFill(start_color='09843B', end_color='09843B', fill_type='solid')
    th_font = Font(name='Calibri', bold=True, color='FFFFFF', size=10)

    for col, title in enumerate(headers, 1):
        c = ws.cell(row=1, column=col, value=title)
        c.fill = th_fill
        c.font = th_font
        c.alignment = Alignment(horizontal='center', vertical='center')

    ejemplos = [
        ['INGENIERÍA DE SISTEMAS', 'Malla 14, 10 semestres', 1, '5087', 'FÍSICA MECÁNICA', 4],
        ['INGENIERÍA DE SISTEMAS', 'Malla 22, 9 semestres', 2, '5328', 'FÍSICA ELECTRICIDAD Y MAGNETISMO', 4],
        ['MEDICINA', 'Malla 21, 10 semestres', 1, '11140', 'MORFOFISIOLOGÍA I', 4],
    ]
    for r_idx, fila in enumerate(ejemplos, 2):
        for c_idx, val in enumerate(fila, 1):
            ws.cell(row=r_idx, column=c_idx, value=val)

    widths = [32, 26, 12, 16, 36, 12]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + i)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
