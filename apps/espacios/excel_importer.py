"""
Importador masivo de Sedes, Aulas y Laboratorios desde Excel (.xlsx).

Compatible con la plantilla oficial descargable y con hojas personalizadas:
- Detecta automáticamente la fila de encabezados (filas 1 a 15).
- Crea automáticamente las Sedes faltantes si el Excel incluye la columna Sede.
- Permite definir una Sede y Tipo por defecto desde el formulario si el Excel no los trae.
- Clasifica automáticamente como Laboratorio si Tipo indica Lab/Laboratorio o si el nombre inicia/contiene 'LAB'.
"""
import io
import re
import unicodedata
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment

from .models import Sede, EspacioFisico


def _norm(texto):
    if texto is None:
        return ''
    s = str(texto).strip()
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii')
    s = re.sub(r'\s+', ' ', s).upper()
    return s


def _extraer_capacidad(val, default=30):
    if val is None:
        return default
    m = re.search(r'\d+', str(val))
    if not m:
        return default
    num = int(m.group())
    return max(1, min(2000, num))


def _mapear_tipo(val, nombre_espacio='', tipo_default=EspacioFisico.TIPO_AULA):
    t = _norm(val)
    if t:
        if 'LAB' in t:
            return EspacioFisico.TIPO_LABORATORIO
        if 'AULA' in t or 'SALON' in t or 'AUDITOR' in t:
            return EspacioFisico.TIPO_AULA
    # Inferir desde el nombre si no hay columna/valor de tipo
    nom = _norm(nombre_espacio)
    if re.search(r'\bLAB\b|\bLABORATORIO', nom):
        return EspacioFisico.TIPO_LABORATORIO
    return tipo_default or EspacioFisico.TIPO_AULA


def _obtener_o_crear_sede(nombre_sede, direccion, cache_sedes):
    nombre_limpio = re.sub(r'\s+', ' ', str(nombre_sede).strip())[:200]
    clave = _norm(nombre_limpio)
    if not clave:
        return None, False

    if clave in cache_sedes:
        return cache_sedes[clave], False

    existente = Sede.objects.filter(nombre__iexact=nombre_limpio).first()
    if existente:
        cache_sedes[clave] = existente
        return existente, False

    sede = Sede.objects.create(
        nombre=nombre_limpio,
        direccion=(str(direccion).strip()[:300] if direccion else ''),
        activa=True,
    )
    cache_sedes[clave] = sede
    return sede, True


def _encontrar_encabezados_espacios(ws):
    for row_idx, row in enumerate(ws.iter_rows(min_row=1, max_row=15, values_only=True), start=1):
        mapa = {}
        for col_idx, cell in enumerate(row):
            h = _norm(cell)
            if not h:
                continue
            if 'TIPO' in h and ('ESPACIO' in h or 'AULA' in h or 'LAB' in h or h == 'TIPO'):
                mapa.setdefault('tipo', col_idx)
            elif h in ('SEDE', 'CAMPUS', 'SEDE / CAMPUS', 'NOMBRE SEDE', 'NOMBRE DE LA SEDE') or ('SEDE' in h and 'DIRECCION' not in h):
                mapa.setdefault('sede', col_idx)
            elif h in ('NOMBRE', 'NOMBRE DEL ESPACIO', 'ESPACIO', 'ESPACIO FISICO', 'AULA', 'SALON', 'LABORATORIO', 'AULA / LABORATORIO', 'NOMBRE DEL AULA') or ('NOMBRE' in h and 'SEDE' not in h):
                mapa.setdefault('nombre', col_idx)
            elif 'CAPACIDAD' in h or 'AFORO' in h or 'CUPO' in h:
                mapa.setdefault('capacidad', col_idx)
            elif 'DESCRIPCION' in h or 'EQUIPAMIENTO' in h or 'OBSERVACION' in h or 'DOTACION' in h or 'CARACTERISTICA' in h:
                mapa.setdefault('descripcion', col_idx)
            elif 'DIRECCION' in h or 'UBICACION' in h:
                mapa.setdefault('direccion', col_idx)

        if 'nombre' in mapa:
            return row_idx, mapa

    return None, {}


def importar_espacios_desde_excel(archivo, sede_default=None, tipo_default=EspacioFisico.TIPO_AULA):
    """Importa aulas y laboratorios (y crea sedes faltantes) desde un archivo .xlsx."""
    wb = load_workbook(archivo, data_only=True)
    ws = wb.active

    header_row, cols = _encontrar_encabezados_espacios(ws)
    if header_row is None:
        for sheet_name in wb.sheetnames:
            ws_cand = wb[sheet_name]
            header_row, cols = _encontrar_encabezados_espacios(ws_cand)
            if header_row is not None:
                ws = ws_cand
                break

    if header_row is None:
        wb.close()
        return {
            'ok': False,
            'error': 'No se encontró la columna de nombre del espacio (ej. "Nombre del espacio", "Aula", "Espacio"). Descargue la plantilla de ejemplo.',
            'creados': 0, 'actualizados': 0, 'omitidos': 0, 'sedes_creadas': 0, 'advertencias': [],
        }

    creados = 0
    actualizados = 0
    omitidos = 0
    sedes_creadas = 0
    advertencias = []
    cache_sedes = {_norm(s.nombre): s for s in Sede.objects.all()}

    def get_val(row, key):
        idx = cols.get(key)
        if idx is None or idx >= len(row):
            return None
        return row[idx]

    for row_num, row in enumerate(ws.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1):
        if not any(cell is not None and str(cell).strip() != '' for cell in row):
            continue

        nombre_raw = get_val(row, 'nombre')
        nombre = re.sub(r'\s+', ' ', str(nombre_raw).strip())[:120] if nombre_raw is not None else ''
        if not nombre:
            omitidos += 1
            continue

        sede_raw = get_val(row, 'sede')
        direccion_raw = get_val(row, 'direccion')
        if sede_raw is not None and str(sede_raw).strip():
            sede, sede_nueva = _obtener_o_crear_sede(sede_raw, direccion_raw, cache_sedes)
            if sede_nueva:
                sedes_creadas += 1
        else:
            sede = sede_default

        if sede is None:
            omitidos += 1
            advertencias.append(f'Fila {row_num}: "{nombre}" omitido porque no tiene Sede en el Excel ni Sede por defecto seleccionada.')
            continue

        tipo = _mapear_tipo(get_val(row, 'tipo'), nombre_espacio=nombre, tipo_default=tipo_default)
        capacidad = _extraer_capacidad(get_val(row, 'capacidad'), default=30)
        desc_raw = get_val(row, 'descripcion')
        descripcion = str(desc_raw).strip() if desc_raw is not None else ''

        _, created = EspacioFisico.objects.update_or_create(
            nombre=nombre,
            sede=sede,
            defaults={
                'tipo': tipo,
                'capacidad': capacidad,
                'descripcion': descripcion,
                'activo': True,
            },
        )
        if created:
            creados += 1
        else:
            actualizados += 1

    wb.close()
    return {
        'ok': True,
        'error': '',
        'creados': creados,
        'actualizados': actualizados,
        'omitidos': omitidos,
        'sedes_creadas': sedes_creadas,
        'advertencias': advertencias[:15],
    }


def generar_plantilla_espacios_excel():
    """Genera una plantilla Excel descargable lista para importar aulas y laboratorios."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Aulas y Laboratorios'

    headers = ['Sede', 'Nombre del espacio', 'Tipo (Aula / Laboratorio)', 'Capacidad', 'Descripción / Equipamiento']
    th_fill = PatternFill(start_color='09843B', end_color='09843B', fill_type='solid')
    th_font = Font(name='Calibri', bold=True, color='FFFFFF', size=10)

    for col, title in enumerate(headers, 1):
        c = ws.cell(row=1, column=col, value=title)
        c.fill = th_fill
        c.font = th_font
        c.alignment = Alignment(horizontal='center', vertical='center')

    ejemplos = [
        ['Sede Principal', 'Aula 101', 'Aula', 40, 'Video beam y tablero acrílico'],
        ['Sede Principal', 'Aula 202', 'Aula', 35, 'Aula climatizada con sonido'],
        ['Sede 3 — Ciencias Básicas', 'Lab. Física Mecánica', 'Laboratorio', 24, 'Rieles de aire, sensores y osciloscopios'],
        ['Sede 3 — Ciencias Básicas', 'Lab. Química General', 'Laboratorio', 25, 'Campanas de extracción y balanzas analíticas'],
    ]
    for r_idx, fila in enumerate(ejemplos, 2):
        for c_idx, val in enumerate(fila, 1):
            ws.cell(row=r_idx, column=c_idx, value=val)

    widths = [28, 28, 26, 14, 42]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + i)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
