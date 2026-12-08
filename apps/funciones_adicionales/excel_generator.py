"""Generador de reportes Excel de Funciones Adicionales (General e Individual)."""
import io
from datetime import date
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.utils import get_column_letter


def _estilos():
    return {
        'titulo': Font(name='Calibri', bold=True, size=14, color='09843B'),
        'subtitulo': Font(name='Calibri', bold=True, size=11, color='23987E'),
        'info': Font(name='Calibri', size=10),
        'info_bold': Font(name='Calibri', size=10, bold=True),
        'th_font': Font(name='Calibri', bold=True, size=9.5, color='FFFFFF'),
        'th_fill': PatternFill(start_color='09843B', end_color='09843B', fill_type='solid'),
        'sub_th_fill': PatternFill(start_color='23987E', end_color='23987E', fill_type='solid'),
        'alt_fill': PatternFill(start_color='F4F8F6', end_color='F4F8F6', fill_type='solid'),
        'total_fill': PatternFill(start_color='E8F5E9', end_color='E8F5E9', fill_type='solid'),
        'center': Alignment(horizontal='center', vertical='center', wrap_text=True),
        'left': Alignment(horizontal='left', vertical='center', wrap_text=True),
        'border': Border(
            left=Side(style='thin', color='CCCCCC'),
            right=Side(style='thin', color='CCCCCC'),
            top=Side(style='thin', color='CCCCCC'),
            bottom=Side(style='thin', color='CCCCCC'),
        ),
    }


def generar_excel_funciones_general(resumen, totales, periodo_texto, filtros_texto, buffer=None):
    """Reporte General de Funciones Adicionales de todos los profesores en Excel."""
    if buffer is None:
        buffer = io.BytesIO()

    est = _estilos()
    wb = Workbook()

    # =========================================================================
    # HOJA 1: DETALLE COMPLETO POR PROFESOR Y CURSO
    # =========================================================================
    ws = wb.active
    ws.title = 'Detalle Funciones Adicionales'

    ws.merge_cells('A1:P1')
    ws['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR — CBSH'
    ws['A1'].font = est['titulo']
    ws['A1'].alignment = est['center']

    ws.merge_cells('A2:P2')
    ws['A2'] = f'REPORTE GENERAL DE FUNCIONES ADICIONALES Y CARGA DOCENTE — {periodo_texto}'
    ws['A2'].font = est['subtitulo']
    ws['A2'].alignment = est['center']

    ws['A4'] = 'Filtros:'
    ws['A4'].font = est['info_bold']
    ws.merge_cells('B4:J4')
    ws['B4'] = filtros_texto
    ws['B4'].font = est['info']

    ws['M4'] = 'Fecha:'
    ws['M4'].font = est['info_bold']
    ws['N4'] = date.today().strftime('%d/%m/%Y')
    ws['N4'].font = est['info']

    ws['O4'] = 'Profesores:'
    ws['O4'].font = est['info_bold']
    ws['P4'] = totales['total_profesores']
    ws['P4'].font = est['info_bold']

    headers = [
        '#', 'Profesor', 'Código Curso', 'Curso', 'Sem.', 'Créd.',
        'Programa', 'Grupo', 'Malla', 'Horario del Curso', 'Franja Horaria',
        'Est. Proyectados', 'Horas Aula', 'Horas Otras Act.', 'Total Horas',
        'Descripción de Otras Actividades'
    ]
    header_row = 6
    for col, title in enumerate(headers, 1):
        c = ws.cell(row=header_row, column=col, value=title)
        c.font = est['th_font']
        c.fill = est['th_fill']
        c.alignment = est['center']
        c.border = est['border']
    ws.row_dimensions[header_row].height = 25

    row = header_row
    idx_prof = 0
    for info in resumen:
        idx_prof += 1
        p = info['profesor']
        cursos = info['cursos']

        if not cursos:
            row += 1
            vals = [
                idx_prof, p.nombres, '-', 'Sin cursos asignados en este periodo', '-', '-',
                '-', '-', '-', '-', '-',
                0, float(info['horas_clase']), float(info['horas_otras']), float(info['total_horas']),
                info['descripcion_actividad'] or '-'
            ]
            for col, val in enumerate(vals, 1):
                c = ws.cell(row=row, column=col, value=val)
                c.font = est['info']
                c.border = est['border']
                c.alignment = est['center'] if col in (1, 3, 5, 6, 8, 12, 13, 14, 15) else est['left']
                if idx_prof % 2 == 0:
                    c.fill = est['alt_fill']
            continue

        start_r = row + 1
        for k, cur in enumerate(cursos):
            row += 1
            vals = [
                idx_prof if k == 0 else '',
                p.nombres if k == 0 else '',
                cur['codigo'],
                cur['nombre'],
                cur['semestre'],
                cur['creditos'],
                cur['programa'],
                cur['grupo'],
                cur['malla'],
                cur['horario'],
                cur['franja'],
                cur['estudiantes_proyectados'],
                float(cur['horas_curso']),
                float(info['horas_otras']) if k == 0 else '',
                float(info['total_horas']) if k == 0 else '',
                (info['descripcion_actividad'] or '-') if k == 0 else '',
            ]
            for col, val in enumerate(vals, 1):
                c = ws.cell(row=row, column=col, value=val)
                c.font = est['info']
                c.border = est['border']
                c.alignment = est['center'] if col in (1, 3, 5, 6, 8, 11, 12, 13, 14, 15) else est['left']
                if idx_prof % 2 == 0:
                    c.fill = est['alt_fill']
        end_r = row
        if end_r > start_r:
            for col_merge in (1, 2, 14, 15, 16):
                ws.merge_cells(start_row=start_r, start_column=col_merge, end_row=end_r, end_column=col_merge)

    # FILA DE TOTALES GENERALES AL FINAL
    row += 1
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=11)
    ws.cell(row=row, column=1, value='TOTAL GENERAL').font = est['info_bold']
    ws.cell(row=row, column=1).alignment = est['center']

    ws.cell(row=row, column=12, value=totales['total_estudiantes']).font = est['info_bold']
    ws.cell(row=row, column=13, value=float(totales['horas_aula'])).font = est['info_bold']
    ws.cell(row=row, column=14, value=float(totales['horas_otras'])).font = est['info_bold']
    ws.cell(row=row, column=15, value=float(totales['total_horas'])).font = est['info_bold']
    ws.cell(row=row, column=16, value=f"{totales['total_cursos']} curso(s) / {totales['total_profesores']} profesor(es)").font = est['info_bold']

    for col in range(1, 17):
        c = ws.cell(row=row, column=col)
        c.fill = est['total_fill']
        c.border = est['border']
        if col in (12, 13, 14, 15):
            c.alignment = est['center']
            if col >= 13:
                c.number_format = '0.00'

    widths = [5, 28, 13, 28, 7, 7, 24, 8, 22, 22, 22, 15, 13, 15, 13, 36]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = 'A7'

    # =========================================================================
    # HOJA 2: RESUMEN CONSOLIDADO POR PROFESOR
    # =========================================================================
    ws2 = wb.create_sheet(title='Resumen por Profesor')
    ws2.merge_cells('A1:I1')
    ws2['A1'] = f'RESUMEN CONSOLIDADO DE HORAS POR PROFESOR — {periodo_texto}'
    ws2['A1'].font = est['titulo']
    ws2['A1'].alignment = est['center']

    headers2 = [
        '#', 'Profesor', 'Documento', 'Vinculación', 'Cursos',
        'Est. Proyectados', 'Horas Aula', 'Horas Otras Act.', 'Total Horas'
    ]
    for col, title in enumerate(headers2, 1):
        c = ws2.cell(row=3, column=col, value=title)
        c.font = est['th_font']
        c.fill = est['sub_th_fill']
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
            float(info['horas_clase']), float(info['horas_otras']), float(info['total_horas']),
        ]
        for col, val in enumerate(vals2, 1):
            c = ws2.cell(row=r2, column=col, value=val)
            c.font = est['info']
            c.border = est['border']
            c.alignment = est['center'] if col != 2 else est['left']
            if col >= 7:
                c.number_format = '0.00'
            if idx % 2 == 0:
                c.fill = est['alt_fill']

    # Total hoja 2
    r2 += 1
    ws2.merge_cells(start_row=r2, start_column=1, end_row=r2, end_column=4)
    ws2.cell(row=r2, column=1, value='TOTAL GENERAL').font = est['info_bold']
    ws2.cell(row=r2, column=1).alignment = est['center']
    ws2.cell(row=r2, column=5, value=totales['total_cursos']).font = est['info_bold']
    ws2.cell(row=r2, column=6, value=totales['total_estudiantes']).font = est['info_bold']
    ws2.cell(row=r2, column=7, value=float(totales['horas_aula'])).font = est['info_bold']
    ws2.cell(row=r2, column=8, value=float(totales['horas_otras'])).font = est['info_bold']
    ws2.cell(row=r2, column=9, value=float(totales['total_horas'])).font = est['info_bold']
    for col in range(1, 10):
        c = ws2.cell(row=r2, column=col)
        c.fill = est['total_fill']
        c.border = est['border']
        c.alignment = est['center']
        if col >= 7:
            c.number_format = '0.00'

    widths2 = [5, 32, 18, 16, 10, 16, 14, 16, 14]
    for i, w in enumerate(widths2, 1):
        ws2.column_dimensions[get_column_letter(i)].width = w
    ws2.freeze_panes = 'A4'

    wb.save(buffer)
    buffer.seek(0)
    return buffer


def generar_excel_funciones_profesor(info, buffer=None):
    """Reporte Individual de Funciones Adicionales de un profesor en Excel."""
    if buffer is None:
        buffer = io.BytesIO()

    est = _estilos()
    wb = Workbook()
    ws = wb.active
    ws.title = 'Funciones Adicionales'
    p = info['profesor']

    ws.merge_cells('A1:K1')
    ws['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR — CBSH'
    ws['A1'].font = est['titulo']
    ws['A1'].alignment = est['center']

    ws.merge_cells('A2:K2')
    ws['A2'] = f"REPORTE INDIVIDUAL DE FUNCIONES ADICIONALES — PERIODO {info['periodo']}"
    ws['A2'].font = est['subtitulo']
    ws['A2'].alignment = est['center']

    ficha = [
        ('Profesor:', p.nombres, 'Documento:', p.documento_completo),
        ('Área:', p.get_area_display(), 'Vinculación:', p.get_tipo_vinculacion_display()),
        ('Nivel de formación:', p.get_nivel_formacion_display(), 'Categoría 894-833:', p.get_categoria_894_833_display()),
        ('Fecha:', date.today().strftime('%d/%m/%Y'), 'Periodo:', info['periodo']),
    ]
    r = 4
    for l1, v1, l2, v2 in ficha:
        ws.cell(row=r, column=1, value=l1).font = est['info_bold']
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)
        ws.cell(row=r, column=2, value=v1).font = est['info']
        ws.cell(row=r, column=7, value=l2).font = est['info_bold']
        ws.merge_cells(start_row=r, start_column=8, end_row=r, end_column=11)
        ws.cell(row=r, column=8, value=v2).font = est['info']
        r += 1

    header_row = r + 1
    headers = [
        'Código', 'Curso que orienta', 'Sem.', 'Créd.', 'Programa',
        'Grupo', 'Malla', 'Horario', 'Franja Horaria', 'Est. Proyectados', 'Horas Clase'
    ]
    for col, title in enumerate(headers, 1):
        c = ws.cell(row=header_row, column=col, value=title)
        c.font = est['th_font']
        c.fill = est['th_fill']
        c.alignment = est['center']
        c.border = est['border']
    ws.row_dimensions[header_row].height = 24

    row = header_row
    if not info['cursos']:
        row += 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=11)
        c = ws.cell(row=row, column=1, value='Sin cursos asignados en este periodo.')
        c.alignment = est['center']
        c.font = est['info']
    else:
        for idx, cur in enumerate(info['cursos'], 1):
            row += 1
            vals = [
                cur['codigo'], cur['nombre'], cur['semestre'], cur['creditos'],
                cur['programa'], cur['grupo'], cur['malla'], cur['horario'],
                cur['franja'], cur['estudiantes_proyectados'], float(cur['horas_curso']),
            ]
            for col, val in enumerate(vals, 1):
                c = ws.cell(row=row, column=col, value=val)
                c.font = est['info']
                c.border = est['border']
                c.alignment = est['center'] if col in (1, 3, 4, 6, 9, 10, 11) else est['left']
                if col == 11:
                    c.number_format = '0.00'
                if idx % 2 == 0:
                    c.fill = est['alt_fill']

    # Resumen de horas y descripción de otras actividades
    row += 2
    resumen_rows = [
        ('Total Estudiantes Proyectados:', info['total_estudiantes']),
        ('Total Horas Aula (Clase):', float(info['horas_clase'])),
        ('Horas para Otras Actividades:', float(info['horas_otras'])),
        ('TOTAL HORAS SEMANALES (Máx. 40h):', float(info['total_horas'])),
        ('Descripción de Otras Actividades:', info['descripcion_actividad'] or 'Sin descripción registrada'),
    ]
    for lbl, val in resumen_rows:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=3)
        c1 = ws.cell(row=row, column=1, value=lbl)
        c1.font = est['info_bold']
        c1.fill = est['total_fill']
        c1.border = est['border']

        ws.merge_cells(start_row=row, start_column=4, end_row=row, end_column=11)
        c2 = ws.cell(row=row, column=4, value=val)
        c2.font = est['info_bold'] if 'TOTAL HORAS' in lbl else est['info']
        c2.alignment = est['left']
        if isinstance(val, float):
            c2.number_format = '0.00'
        for col in range(1, 12):
            cell = ws.cell(row=row, column=col)
            cell.border = est['border']
            if 'TOTAL HORAS' in lbl:
                cell.fill = est['total_fill']
        row += 1

    widths = [12, 28, 7, 7, 24, 9, 22, 22, 22, 16, 13]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    wb.save(buffer)
    buffer.seek(0)
    return buffer
