"""
Generador de reportes Excel de Funciones Adicionales (General e Individual)
con el diseño oficial: FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA (Universidad Simón Bolívar).
"""
import io
import os
from datetime import date
from decimal import Decimal
from django.conf import settings
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.utils import get_column_letter


def _fechas_por_periodo(periodo_texto):
    """Retorna (fecha_inicio, fecha_fin) institucionales desde PeriodoAcademico o defaults."""
    p = (periodo_texto or '').strip()
    if p:
        try:
            from apps.auth_app.models import PeriodoAcademico
            per_obj = PeriodoAcademico.objects.filter(codigo__iexact=p).first()
            if per_obj and (per_obj.fecha_inicio or per_obj.fecha_fin):
                meses = [
                    '', 'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
                    'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
                ]
                fi = f"{per_obj.fecha_inicio.day} de {meses[per_obj.fecha_inicio.month]} de {per_obj.fecha_inicio.year}" if per_obj.fecha_inicio else 'Por definir'
                ff = f"{per_obj.fecha_fin.day} de {meses[per_obj.fecha_fin.month]} de {per_obj.fecha_fin.year}" if per_obj.fecha_fin else 'Por definir'
                return (fi, ff)
        except Exception:
            pass
    if p == '2027-1':
        return (
            '1 de febrero 2027 (Excepto programa de Medicina)',
            '22 de junio de 2027 (Excepto programa de Medicina)',
        )
    return ('Por definir', 'Por definir')


def _num_limpio(val):
    """Devuelve int si es entero exacto (ej. 3.00 -> 3), o float con 2 decimales."""
    if val is None or val == '':
        return ''
    d = Decimal(str(val))
    if d == int(d):
        return int(d)
    return float(d.quantize(Decimal('0.01')))


def _lineamiento_profesor(profesor):
    """Texto de lineamiento / vinculación aplicada al profesor."""
    partes = [
        profesor.get_tipo_vinculacion_display(),
        profesor.get_nivel_formacion_display(),
    ]
    cat = profesor.get_categoria_894_833_display()
    if cat and cat.lower() != 'no categorizado':
        partes.append(f'Cat. {cat}')
    return ' · '.join(p for p in partes if p)


def _estilos():
    thin_black = Side(style='thin', color='000000')
    med_black = Side(style='medium', color='000000')
    return {
        'titulo_doc': Font(name='Calibri', bold=True, size=14, color='000000'),
        'titulo_verde': Font(name='Calibri', bold=True, size=13, color='09843B'),
        'dep_label': Font(name='Calibri', bold=True, size=10, color='000000'),
        'dep_val': Font(name='Calibri', bold=True, size=10, color='000000'),
        'th_font': Font(name='Calibri', bold=True, size=9, color='000000'),
        'th_white': Font(name='Calibri', bold=True, size=9.5, color='FFFFFF'),
        'info': Font(name='Calibri', size=9.5, color='000000'),
        'info_bold': Font(name='Calibri', size=9.5, bold=True, color='000000'),
        'total_font': Font(name='Calibri', size=10, bold=True, color='000000'),
        'fill_dep_lbl': PatternFill(start_color='A6A6A6', end_color='A6A6A6', fill_type='solid'),
        'fill_dep_val': PatternFill(start_color='E7E6E6', end_color='E7E6E6', fill_type='solid'),
        'fill_meta_lbl': PatternFill(start_color='D9D9D9', end_color='D9D9D9', fill_type='solid'),
        'fill_th_blue': PatternFill(start_color='D9E1F2', end_color='D9E1F2', fill_type='solid'),
        'fill_th_yellow': PatternFill(start_color='FFFF00', end_color='FFFF00', fill_type='solid'),
        'fill_white': PatternFill(start_color='FFFFFF', end_color='FFFFFF', fill_type='solid'),
        'fill_otras': PatternFill(start_color='F8FAFC', end_color='F8FAFC', fill_type='solid'),
        'fill_total': PatternFill(start_color='D9E1F2', end_color='D9E1F2', fill_type='solid'),
        'fill_verde': PatternFill(start_color='09843B', end_color='09843B', fill_type='solid'),
        'fill_alt': PatternFill(start_color='F4F8F6', end_color='F4F8F6', fill_type='solid'),
        'center': Alignment(horizontal='center', vertical='center', wrap_text=True),
        'left': Alignment(horizontal='left', vertical='center', wrap_text=True),
        'vertical': Alignment(horizontal='center', vertical='center', wrap_text=True, text_rotation=90),
        'border': Border(left=thin_black, right=thin_black, top=thin_black, bottom=thin_black),
        'border_prof_end': Border(left=thin_black, right=thin_black, top=thin_black, bottom=med_black),
    }


def _construir_hoja_formato_proyeccion(ws, resumen, totales, periodo_texto, filtros_texto, est):
    """
    Renderiza la hoja principal con el diseño exacto del
    FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA (columnas A..O).
    """
    # Fila 1-2: Logo institucional a la izquierda + Título centrado
    ws.merge_cells('A1:C2')
    ws.merge_cells('D1:O2')
    ws['D1'] = 'FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA'
    ws['D1'].font = est['titulo_doc']
    ws['D1'].alignment = est['center']
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 24

    logo_path = os.path.join(settings.BASE_DIR, 'static', 'img', 'escudo_unisimon.png')
    logo_ok = False
    if os.path.exists(logo_path):
        try:
            from openpyxl.drawing.image import Image as XLImage
            img = XLImage(logo_path)
            img.width = 58
            img.height = 58
            ws.add_image(img, 'A1')
            logo_ok = True
        except Exception:
            logo_ok = False
    if not logo_ok:
        ws['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR'
        ws['A1'].font = est['titulo_verde']
        ws['A1'].alignment = est['center']

    # Fila 3: PROGRAMA ACADEMICO Y/O DEPENDENCIA
    ws.merge_cells('A3:E3')
    ws['A3'] = 'PROGRAMA ACADEMICO Y/O DEPENDENCIA:'
    ws['A3'].font = est['dep_label']
    ws['A3'].alignment = est['center']

    dep_texto = f'Departamento de Ciencias Básicas Sociales y Humanas — {filtros_texto}' if filtros_texto else 'Departamento de Ciencias Básicas Sociales y Humanas'
    ws.merge_cells('F3:O3')
    ws['F3'] = dep_texto
    ws['F3'].font = est['dep_val']
    ws['F3'].alignment = est['left']
    ws.row_dimensions[3].height = 24

    for col in range(1, 16):
        c = ws.cell(row=3, column=col)
        c.fill = est['fill_dep_lbl'] if col <= 5 else est['fill_dep_val']
        c.border = est['border']

    # Fila 4: PERIODO ACADÉMICO | FECHA DE INICIO | FECHA FIN
    f_ini, f_fin = _fechas_por_periodo(periodo_texto)
    ws.merge_cells('A4:B4')
    ws['A4'] = 'PERIODO ACADÉMICO:'
    ws['A4'].font = est['dep_label']
    ws['A4'].alignment = est['center']

    ws.merge_cells('C4:E4')
    ws['C4'] = periodo_texto
    ws['C4'].font = est['dep_val']
    ws['C4'].alignment = est['center']

    ws.merge_cells('F4:G4')
    ws['F4'] = 'FECHA DE INICIO'
    ws['F4'].font = est['dep_label']
    ws['F4'].alignment = est['center']

    ws.merge_cells('H4:K4')
    ws['H4'] = f_ini
    ws['H4'].font = est['dep_val']
    ws['H4'].alignment = est['center']

    ws.merge_cells('L4:M4')
    ws['L4'] = 'FECHA FIN'
    ws['L4'].font = est['dep_label']
    ws['L4'].alignment = est['center']

    ws.merge_cells('N4:O4')
    ws['N4'] = f_fin
    ws['N4'].font = est['dep_val']
    ws['N4'].alignment = est['center']
    ws.row_dimensions[4].height = 22

    for col in range(1, 16):
        c = ws.cell(row=4, column=col)
        c.border = est['border']
        if col in (1, 2, 6, 7, 12, 13):
            c.fill = est['fill_meta_lbl']
        else:
            c.fill = est['fill_white']

    # Fila 5: Encabezados exactos de las 15 columnas
    headers = [
        'No.',
        'NOMBRES Y APELLIDOS COMPLETOS DEL PROFESOR',
        'PROGRAMA (CASILLA PARA CURSOS DE CBSH)',
        'CÓDIGO DEL CURSO',
        'NOMBRE DEL CURSO',
        'SEMESTRE',
        'GRUPO',
        'HORARIO DE CLASE',
        'FRANJA HORARIA (Elegir 1)',
        'No. DE ESTUDIANTES PROYECTADOS',
        'No. HORAS AULA',
        'No. OTRAS ACTIVIDADES',
        'TOTAL HORAS',
        'OBSERVACIONES (Descripción de las otras Actividades)',
        'LINEAMIENTO APLICADO AL PROFESOR',
    ]
    header_row = 5
    for col, title in enumerate(headers, 1):
        c = ws.cell(row=header_row, column=col, value=title)
        c.font = est['th_font']
        c.border = est['border']
        if col == 3:
            c.fill = est['fill_th_yellow']
            c.alignment = est['center']
        elif col == 13:
            c.fill = est['fill_th_blue']
            c.alignment = est['vertical']
        elif col == 15:
            c.fill = est['fill_white']
            c.alignment = est['center']
        else:
            c.fill = est['fill_th_blue']
            c.alignment = est['center']
    ws.row_dimensions[header_row].height = 54

    # Filas de datos por profesor
    row = header_row
    for idx_prof, info in enumerate(resumen, 1):
        p = info['profesor']
        cursos = info['cursos']
        horas_otras = info['horas_otras']
        desc_otras = (info['descripcion_actividad'] or '').strip()
        tiene_otras = (horas_otras > Decimal('0.00')) or bool(desc_otras)
        lineamiento = _lineamiento_profesor(p)
        total_h_val = _num_limpio(info['total_horas'])

        start_r = row + 1

        if not cursos:
            row += 1
            vals = [
                idx_prof,
                p.nombres,
                '',
                '',
                'OTRAS ACTIVIDADES' if tiene_otras else 'Sin cursos asignados en este periodo',
                '',
                '',
                '',
                '',
                '',
                '',
                _num_limpio(horas_otras) if horas_otras > Decimal('0.00') else '',
                total_h_val,
                desc_otras,
                lineamiento,
            ]
            for col, val in enumerate(vals, 1):
                c = ws.cell(row=row, column=col, value=val)
                c.font = est['info_bold'] if col in (1, 11, 12, 13) else est['info']
                c.alignment = est['center'] if col in (1, 4, 6, 7, 9, 10, 11, 12, 13) else est['left']
                c.border = est['border_prof_end']
            ws.row_dimensions[row].height = 24
            continue

        # Filas de cursos asignados
        for k, cur in enumerate(cursos):
            row += 1
            vals = [
                idx_prof if k == 0 else '',
                p.nombres if k == 0 else '',
                cur['programa'],
                cur['codigo'],
                cur['nombre'],
                cur['semestre'],
                cur['grupo'],
                cur['horario'],
                cur['franja'],
                cur['estudiantes_proyectados'],
                _num_limpio(cur['horas_curso']),
                '',
                total_h_val if k == 0 else '',
                '',
                lineamiento if k == 0 else '',
            ]
            for col, val in enumerate(vals, 1):
                c = ws.cell(row=row, column=col, value=val)
                c.font = est['info_bold'] if col in (1, 11, 13) else est['info']
                c.alignment = est['center'] if col in (1, 4, 6, 7, 9, 10, 11, 12, 13) else est['left']
                c.border = est['border']
            ws.row_dimensions[row].height = 22

        # Fila dedicada de Otras Actividades si tiene horas o descripción (igual al formato institucional)
        if tiene_otras:
            row += 1
            vals_ot = [
                '',
                '',
                '',
                '',
                'OTRAS ACTIVIDADES',
                '',
                '',
                '',
                '',
                '',
                '',
                _num_limpio(horas_otras) if horas_otras > Decimal('0.00') else '',
                '',
                desc_otras,
                '',
            ]
            for col, val in enumerate(vals_ot, 1):
                c = ws.cell(row=row, column=col, value=val)
                c.font = est['info_bold'] if col in (5, 12) else est['info']
                c.alignment = est['center'] if col in (1, 4, 6, 7, 9, 10, 11, 12, 13) else est['left']
                c.fill = est['fill_otras']
                c.border = est['border']
            ws.row_dimensions[row].height = max(24, min(60, (desc_otras.count('\n') + 1) * 16))

        end_r = row

        # Borde inferior más grueso para separar visualmente cada profesor
        for col in range(1, 16):
            ws.cell(row=end_r, column=col).border = est['border_prof_end']

        # Combinar verticalmente No. (A), Profesor (B), TOTAL HORAS (M) y LINEAMIENTO (O)
        if end_r > start_r:
            for col_merge in (1, 2, 13, 15):
                ws.merge_cells(start_row=start_r, start_column=col_merge, end_row=end_r, end_column=col_merge)
            ws.cell(row=start_r, column=1).alignment = est['center']
            ws.cell(row=start_r, column=2).alignment = est['left']
            ws.cell(row=start_r, column=13).alignment = est['center']
            ws.cell(row=start_r, column=15).alignment = est['left']

    # Fila final de TOTAL GENERAL
    row += 1
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=9)
    ws.cell(row=row, column=1, value=f"TOTAL GENERAL ({totales['total_profesores']} profesores · {totales['total_cursos']} cursos)").font = est['total_font']
    ws.cell(row=row, column=1).alignment = est['center']

    ws.cell(row=row, column=10, value=totales['total_estudiantes']).font = est['total_font']
    ws.cell(row=row, column=11, value=_num_limpio(totales['horas_aula'])).font = est['total_font']
    ws.cell(row=row, column=12, value=_num_limpio(totales['horas_otras'])).font = est['total_font']
    ws.cell(row=row, column=13, value=_num_limpio(totales['total_horas'])).font = est['total_font']

    ws.merge_cells(start_row=row, start_column=14, end_row=row, end_column=15)
    ws.cell(row=row, column=14, value=f"Generado: {date.today().strftime('%d/%m/%Y')} — Horas Aula + Otras Actividades").font = est['info_bold']
    ws.cell(row=row, column=14).alignment = est['center']

    for col in range(1, 16):
        c = ws.cell(row=row, column=col)
        c.fill = est['fill_total']
        c.border = est['border']
        if col in (10, 11, 12, 13):
            c.alignment = est['center']
    ws.row_dimensions[row].height = 24

    widths = [5, 28, 24, 13, 28, 10, 8, 22, 20, 14, 12, 14, 9, 34, 28]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    ws.freeze_panes = 'C6'
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def generar_excel_funciones_general(resumen, totales, periodo_texto, filtros_texto, buffer=None):
    """Reporte General de Funciones Adicionales con el FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA."""
    if buffer is None:
        buffer = io.BytesIO()

    est = _estilos()
    wb = Workbook()

    # HOJA 1: FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA
    ws = wb.active
    ws.title = 'Proyección Asignación'
    _construir_hoja_formato_proyeccion(ws, resumen, totales, periodo_texto, filtros_texto, est)

    # HOJA 2: RESUMEN CONSOLIDADO POR PROFESOR
    ws2 = wb.create_sheet(title='Resumen por Profesor')
    ws2.merge_cells('A1:I1')
    ws2['A1'] = f'RESUMEN CONSOLIDADO DE HORAS POR PROFESOR — {periodo_texto}'
    ws2['A1'].font = est['titulo_verde']
    ws2['A1'].alignment = est['center']

    headers2 = [
        '#', 'Profesor', 'Documento', 'Vinculación', 'Cursos',
        'Est. Proyectados', 'Horas Aula', 'Horas Otras Act.', 'Total Horas'
    ]
    for col, title in enumerate(headers2, 1):
        c = ws2.cell(row=3, column=col, value=title)
        c.font = est['th_white']
        c.fill = est['fill_verde']
        c.alignment = est['center']
        c.border = est['border']
    ws2.row_dimensions[3].height = 24

    r2 = 3
    for idx, info in enumerate(resumen, 1):
        r2 += 1
        p = info['profesor']
        vals2 = [
            idx, p.nombres, p.documento_completo, p.get_tipo_vinculacion_display(),
            info['num_cursos'], info['total_estudiantes'],
            _num_limpio(info['horas_clase']), _num_limpio(info['horas_otras']), _num_limpio(info['total_horas']),
        ]
        for col, val in enumerate(vals2, 1):
            c = ws2.cell(row=r2, column=col, value=val)
            c.font = est['info']
            c.border = est['border']
            c.alignment = est['center'] if col != 2 else est['left']
            if idx % 2 == 0:
                c.fill = est['fill_alt']

    r2 += 1
    ws2.merge_cells(start_row=r2, start_column=1, end_row=r2, end_column=4)
    ws2.cell(row=r2, column=1, value='TOTAL GENERAL').font = est['total_font']
    ws2.cell(row=r2, column=1).alignment = est['center']
    ws2.cell(row=r2, column=5, value=totales['total_cursos']).font = est['total_font']
    ws2.cell(row=r2, column=6, value=totales['total_estudiantes']).font = est['total_font']
    ws2.cell(row=r2, column=7, value=_num_limpio(totales['horas_aula'])).font = est['total_font']
    ws2.cell(row=r2, column=8, value=_num_limpio(totales['horas_otras'])).font = est['total_font']
    ws2.cell(row=r2, column=9, value=_num_limpio(totales['total_horas'])).font = est['total_font']
    for col in range(1, 10):
        c = ws2.cell(row=r2, column=col)
        c.fill = est['fill_total']
        c.border = est['border']
        c.alignment = est['center']

    widths2 = [5, 32, 18, 16, 10, 16, 14, 16, 14]
    for i, w in enumerate(widths2, 1):
        ws2.column_dimensions[get_column_letter(i)].width = w
    ws2.freeze_panes = 'A4'

    wb.save(buffer)
    buffer.seek(0)
    return buffer


def generar_excel_funciones_profesor(info, buffer=None):
    """Reporte Individual de Funciones Adicionales con el mismo FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA."""
    if buffer is None:
        buffer = io.BytesIO()

    est = _estilos()
    wb = Workbook()
    ws = wb.active
    ws.title = 'Proyección Asignación'

    totales_ind = {
        'total_profesores': 1,
        'total_cursos': info['num_cursos'],
        'total_estudiantes': info['total_estudiantes'],
        'horas_aula': info['horas_clase'],
        'horas_otras': info['horas_otras'],
        'total_horas': info['total_horas'],
    }
    p = info['profesor']
    filtros_ind = f"Profesor: {p.nombres} ({p.documento_completo}) | {p.get_area_display()}"
    _construir_hoja_formato_proyeccion(ws, [info], totales_ind, info['periodo'], filtros_ind, est)

    wb.save(buffer)
    buffer.seek(0)
    return buffer
