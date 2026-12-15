"""
Importador masivo de Profesores desde Excel (.xlsx).

Compatible tanto con la plantilla oficial descargable del sistema como con
archivos institucionales (ej. '2.1- DATOS PROFESORES CBSYH 2026-2.xlsx'),
detectando automáticamente la fila de encabezados y normalizando valores.
"""
import io
import re
import unicodedata
from datetime import date, datetime
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment

from .models import Profesor


def _norm(texto):
    """Normaliza texto: sin tildes, mayúsculas, espacios colapsados."""
    if texto is None:
        return ''
    s = str(texto).strip()
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii')
    s = re.sub(r'\s+', ' ', s).upper()
    return s


def _mapear_tipo_documento(val):
    t = _norm(val).replace('.', '').replace(' ', '')
    if t == 'CE' or 'EXTRANJ' in t:
        return Profesor.TIPO_DOC_CE
    return Profesor.TIPO_DOC_CC


def _mapear_area(val):
    t = _norm(val)
    if 'NATURAL' in t:
        return Profesor.AREA_CIENCIAS_NATURALES
    if 'LENGUAJE' in t or 'COMUNICATIV' in t:
        return Profesor.AREA_LENGUAJE
    if 'FORMACION' in t or 'VALORES' in t or 'AUTODESARROLLO' in t or 'PERSONAL' in t:
        return Profesor.AREA_FORMACION_PERSONAL
    if 'HUMANIDADES' in t or 'SOCIAL' in t:
        return Profesor.AREA_HUMANIDADES
    if 'NTIC' in t or 'TIC' in t:
        return Profesor.AREA_NTIC
    return Profesor.AREA_CIENCIAS_EXACTAS


def _mapear_vinculacion(val):
    t = _norm(val).replace(' ', '')
    if 'TCPLANTA' in t or ('TC' in t and 'PLANTA' in t):
        return Profesor.VINC_TC_PLANTA
    if 'MTPLANTA' in t or ('MT' in t and 'PLANTA' in t):
        return Profesor.VINC_MT_PLANTA
    if 'CATEDR' in t or 'HORA' in t:
        return Profesor.VINC_CATEDRA
    if t == 'MT' or 'MEDIOTIEMPO' in t or 'MT' in t:
        return Profesor.VINC_MT
    return Profesor.VINC_TC


def _mapear_formacion(val):
    t = _norm(val)
    if 'DOCTOR' in t or 'PHD' in t or 'PH.D' in t:
        return Profesor.FORM_DOCTOR
    if 'ENFERMER' in t:
        return Profesor.FORM_ENFERMERO
    if 'ESPECIALIS' in t:
        return Profesor.FORM_ESPECIALISTA
    return Profesor.FORM_MAGISTER


def _mapear_categoria(val):
    t = _norm(val)
    if 'EMERIT' in t:
        return Profesor.CAT_EMERITO
    if 'SENIOR' in t:
        return Profesor.CAT_SENIOR
    if 'ASOCIAD' in t:
        return Profesor.CAT_ASOCIADO
    if 'JUNIOR' in t:
        return Profesor.CAT_JUNIOR
    return Profesor.CAT_NO_CATEGORIZADO


def _limpiar_identificacion(val):
    if val is None:
        return ''
    if isinstance(val, (int, float)):
        return str(int(val)).strip()
    s = str(val).strip()
    s = re.sub(r'\.0$', '', s)
    s = re.sub(r'[.,\s]', '', s)
    return s[:20]


def _limpiar_telefono(val):
    if val is None:
        return ''
    if isinstance(val, (int, float)):
        return str(int(val)).strip()[:20]
    return re.sub(r'\.0$', '', str(val).strip())[:20]


def _parsear_fecha(val):
    if val is None or val == '':
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%Y/%m/%d'):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _encontrar_encabezados_profesores(ws):
    """Busca en las primeras 15 filas la fila de encabezados y retorna (fila_idx, mapa_cols)."""
    for row_idx, row in enumerate(ws.iter_rows(min_row=1, max_row=15, values_only=True), start=1):
        mapa = {}
        for col_idx, cell in enumerate(row):
            h = _norm(cell)
            if not h:
                continue
            if ('PROFESOR' in h or 'NOMBRE' in h or 'DOCENTE' in h) and 'CODIGO' not in h and 'TOTAL' not in h:
                mapa.setdefault('nombres', col_idx)
            elif 'TIPO' in h and 'DOC' in h:
                mapa.setdefault('tipo_documento', col_idx)
            elif ('DOCUMENTO' in h or 'IDENTIFICACION' in h or 'CEDULA' in h) and 'TIPO' not in h:
                mapa.setdefault('identificacion', col_idx)
            elif 'AREA' in h:
                mapa.setdefault('area', col_idx)
            elif 'VINCULACION' in h:
                mapa.setdefault('tipo_vinculacion', col_idx)
            elif 'FORMACION' in h or 'NIVEL' in h and 'INGLES' not in h:
                mapa.setdefault('nivel_formacion', col_idx)
            elif 'CATEGORIA' in h or '894' in h:
                mapa.setdefault('categoria_894_833', col_idx)
            elif 'CELULAR' in h or 'TELEFONO' in h:
                mapa.setdefault('telefono', col_idx)
            elif 'CORREO' in h or 'EMAIL' in h:
                mapa.setdefault('correo', col_idx)
            elif 'ESPECIALIDAD' in h or 'PERFIL' in h:
                mapa.setdefault('especialidad', col_idx)
            elif 'CUMPLEAN' in h or 'NACIMIENTO' in h:
                mapa.setdefault('fecha_cumpleanos', col_idx)

        if 'nombres' in mapa and 'identificacion' in mapa:
            return row_idx, mapa

    return None, {}


def importar_profesores_desde_excel(archivo):
    """
    Lee un archivo .xlsx y crea/actualiza profesores por número de documento.

    Returns:
        dict con creados, actualizados, omitidos y errores (lista de mensajes).
    """
    wb = load_workbook(archivo, data_only=True)
    ws = wb.active

    header_row, cols = _encontrar_encabezados_profesores(ws)
    if header_row is None:
        # Intentar en las demás hojas del libro
        for sheet_name in wb.sheetnames:
            ws_cand = wb[sheet_name]
            header_row, cols = _encontrar_encabezados_profesores(ws_cand)
            if header_row is not None:
                ws = ws_cand
                break

    if header_row is None:
        wb.close()
        return {
            'ok': False,
            'error': 'No se encontraron las columnas mínimas requeridas (PROFESOR/NOMBRES y DOCUMENTO/IDENTIFICACIÓN). Descargue la plantilla de ejemplo para ver el formato.',
            'creados': 0, 'actualizados': 0, 'omitidos': 0, 'advertencias': [],
        }

    creados = 0
    actualizados = 0
    omitidos = 0
    advertencias = []

    def get_val(row, key):
        idx = cols.get(key)
        if idx is None or idx >= len(row):
            return None
        return row[idx]

    for row_num, row in enumerate(ws.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1):
        if not any(cell is not None and str(cell).strip() != '' for cell in row):
            continue

        nombres_raw = get_val(row, 'nombres')
        doc_raw = get_val(row, 'identificacion')

        nombres = str(nombres_raw).strip() if nombres_raw is not None else ''
        identificacion = _limpiar_identificacion(doc_raw)

        # Saltar filas de totales o subtotales vacías
        if not nombres or not identificacion:
            omitidos += 1
            if nombres and not identificacion:
                advertencias.append(f'Fila {row_num}: "{nombres}" omitido por no tener número de documento.')
            continue

        correo_raw = get_val(row, 'correo')
        correo = str(correo_raw).strip() if correo_raw is not None else ''
        # Validar mínimamente formato de correo para evitar valores rotos
        if correo and '@' not in correo:
            correo = ''

        defaults = {
            'nombres': nombres[:200],
            'tipo_documento': _mapear_tipo_documento(get_val(row, 'tipo_documento')),
            'area': _mapear_area(get_val(row, 'area')),
            'tipo_vinculacion': _mapear_vinculacion(get_val(row, 'tipo_vinculacion')),
            'nivel_formacion': _mapear_formacion(get_val(row, 'nivel_formacion')),
            'categoria_894_833': _mapear_categoria(get_val(row, 'categoria_894_833')),
            'telefono': _limpiar_telefono(get_val(row, 'telefono')),
            'correo': correo[:254],
            'especialidad': (str(get_val(row, 'especialidad')).strip()[:150] if get_val(row, 'especialidad') else ''),
            'activo': True,
        }
        fecha_cump = _parsear_fecha(get_val(row, 'fecha_cumpleanos'))
        if fecha_cump is not None:
            defaults['fecha_cumpleanos'] = fecha_cump

        _, created = Profesor.objects.update_or_create(
            identificacion=identificacion,
            defaults=defaults,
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
        'advertencias': advertencias[:15],
    }


def generar_plantilla_profesores_excel():
    """Genera una plantilla Excel descargable lista para importar profesores."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Profesores'

    headers = [
        'AREA', 'PROFESOR', 'TIPO DE DOCUMENTO', 'N° DE DOCUMENTO DE IDENTIDAD',
        'TIPO DE VINCULACIÓN', 'NIVEL DE FORMACIÓN', 'CATEGORIA 894-833',
        'CELULAR', 'CORREO ELECTRONICO', 'ESPECIALIDAD', 'FECHA DE CUMPLEAÑOS'
    ]
    th_fill = PatternFill(start_color='09843B', end_color='09843B', fill_type='solid')
    th_font = Font(name='Calibri', bold=True, color='FFFFFF', size=10)

    for col, title in enumerate(headers, 1):
        c = ws.cell(row=1, column=col, value=title)
        c.fill = th_fill
        c.font = th_font
        c.alignment = Alignment(horizontal='center', vertical='center')

    ejemplos = [
        ['ÁREA CIENCIAS EXACTAS', 'PÉREZ GÓMEZ JUAN CARLOS', 'C.C', '1090123456', 'TC Planta', 'Doctor(a)', 'Senior', '3001234567', 'jperez@unisimon.edu.co', 'Matemáticas', '1985-04-18'],
        ['ÁREA CIENCIAS NATURALES', 'LÓPEZ RUIZ MARÍA FERNANDA', 'C.E', '88123456', 'MT', 'Magíster', 'Junior', '3109876543', 'mlopez@unisimon.edu.co', 'Biología', '1990-09-25'],
        ['ÁREA NTIC', 'GARCÍA DÍAZ ANDRÉS', 'C.C', '72111222', 'Cátedra', 'Especialista', 'No categorizado', '3155554433', 'agarcia@unisimon.edu.co', 'Sistemas', '1988-12-03'],
    ]
    for r_idx, fila in enumerate(ejemplos, 2):
        for c_idx, val in enumerate(fila, 1):
            ws.cell(row=r_idx, column=c_idx, value=val)

    widths = [38, 32, 20, 26, 22, 24, 20, 16, 28, 22, 22]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + i)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
