"""
Generador de reportes Excel profesionales con openpyxl.

Genera:
1. Reporte General de Asignaciones (con hoja de detalle y hoja resumen por docente/área)
2. Horario Individual por Profesor
"""
import io
from datetime import date
from collections import defaultdict
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.utils import get_column_letter

from apps.asignaciones.views import DIAS_SEMANA_ORDEN, calcular_horas_asignaciones


DIA_ORDEN_IDX = {k: i for i, (k, _) in enumerate(DIAS_SEMANA_ORDEN)}


def _estilos_base():
    return {
        'titulo': Font(name='Calibri', bold=True, size=14, color='09843B'),
        'subtitulo': Font(name='Calibri', bold=True, size=11, color='23987E'),
        'info': Font(name='Calibri', size=10),
        'info_bold': Font(name='Calibri', size=10, bold=True),
        'th_font': Font(name='Calibri', bold=True, size=10, color='FFFFFF'),
        'th_fill': PatternFill(start_color='09843B', end_color='09843B', fill_type='solid'),
        'sub_th_fill': PatternFill(start_color='23987E', end_color='23987E', fill_type='solid'),
        'alt_fill': PatternFill(start_color='F4F8F6', end_color='F4F8F6', fill_type='solid'),
        'lab_fill': PatternFill(start_color='FFF8E1', end_color='FFF8E1', fill_type='solid'),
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


def generar_excel_general(asignaciones, filtros_texto='Todas las asignaciones activas', buffer=None):
    """Genera el reporte general de asignaciones académicas en Excel."""
    if buffer is None:
        buffer = io.BytesIO()

    est = _estilos_base()
    wb = Workbook()

    # =========================================================================
    # HOJA 1: ASIGNACIONES GENERALES
    # =========================================================================
    ws = wb.active
    ws.title = 'Asignaciones Generales'

    ws.merge_cells('A1:R1')
    ws['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR'
    ws['A1'].font = est['titulo']
    ws['A1'].alignment = est['center']

    ws.merge_cells('A2:R2')
    ws['A2'] = 'ASIGNACIÓN ACADÉMICA — CBSH'
    ws['A2'].font = est['subtitulo']
    ws['A2'].alignment = est['center']

    ws['A4'] = 'Filtros aplicados:'
    ws['A4'].font = est['info_bold']
    ws.merge_cells('B4:L4')
    ws['B4'] = filtros_texto
    ws['B4'].font = est['info']

    ws['N4'] = 'Fecha de generación:'
    ws['N4'].font = est['info_bold']
    ws['O4'] = date.today().strftime('%d/%m/%Y')
    ws['O4'].font = est['info']

    ws['P4'] = 'Total registros:'
    ws['P4'].font = est['info_bold']
    ws['Q4'] = len(asignaciones)
    ws['Q4'].font = est['info_bold']

    headers = [
        '#', 'Periodo', 'Código', 'Curso', 'Programa', 'Tipo de Malla', 'Semestre', 'Grupo',
        'Coordinación / Área', 'Profesor', 'Identificación', 'Sede', 'Espacio Físico',
        'Tipo Espacio', 'Día', 'Horario (Duración)', 'Jornada', 'Particularidad'
    ]

    header_row = 6
    for col, title in enumerate(headers, 1):
        cell = ws.cell(row=header_row, column=col, value=title)
        cell.font = est['th_font']
        cell.fill = est['th_fill']
        cell.alignment = est['center']
        cell.border = est['border']
    ws.row_dimensions[header_row].height = 24

    asignaciones_ord = sorted(
        asignaciones,
        key=lambda a: (a.periodo, DIA_ORDEN_IDX.get(a.dia_semana, 99), a.hora_inicio, a.profesor.nombres)
    )

    row = header_row
    for idx, a in enumerate(asignaciones_ord, 1):
        row += 1
        horario_txt = f"{a.hora_inicio.strftime('%H:%M')} - {a.hora_fin.strftime('%H:%M')} ({a.duracion_display()})"
        vals = [
            idx,
            a.periodo,
            a.materia.codigo,
            a.materia.nombre,
            a.materia.programa.nombre if a.materia.programa else '-',
            a.materia.tipo_malla or '-',
            a.materia.semestre,
            a.grupo or '-',
            a.get_area_coordinacion_display(),
            a.profesor.nombres,
            a.profesor.identificacion,
            a.espacio_sede_nombre,
            a.espacio_nombre,
            a.espacio_tipo_display,
            a.get_dia_semana_display(),
            horario_txt,
            a.jornada_nombre,
            a.jornada_particularidad,
        ]
        for col, val in enumerate(vals, 1):
            cell = ws.cell(row=row, column=col, value=val)
            cell.font = est['info']
            cell.border = est['border']
            cell.alignment = est['center'] if col in (1, 2, 3, 7, 8, 11, 14, 15, 16, 17) else est['left']
            if idx % 2 == 0:
                cell.fill = est['alt_fill']
            if col == 14 and a.espacio_es_laboratorio:
                cell.fill = est['lab_fill']
                cell.font = est['info_bold']

    col_widths = [5, 11, 12, 28, 26, 22, 10, 8, 19, 26, 15, 20, 22, 14, 12, 22, 24, 40]
    for i, width in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width

    ws.freeze_panes = 'A7'
    ws.auto_filter.ref = f"A6:R{max(6, row)}"

    # =========================================================================
    # HOJA 2: RESUMEN DE CARGA POR DOCENTE
    # =========================================================================
    ws2 = wb.create_sheet(title='Resumen por Docente')
    ws2.merge_cells('A1:G1')
    ws2['A1'] = 'RESUMEN DE CARGA HORARIA POR DOCENTE'
    ws2['A1'].font = est['titulo']
    ws2['A1'].alignment = est['center']

    ws2.merge_cells('A2:G2')
    ws2['A2'] = filtros_texto
    ws2['A2'].font = est['subtitulo']
    ws2['A2'].alignment = est['center']

    headers2 = ['#', 'Profesor', 'Identificación', 'Asignaciones', 'Horas Semanales', 'Días Activos', 'Coordinaciones']
    for col, title in enumerate(headers2, 1):
        cell = ws2.cell(row=4, column=col, value=title)
        cell.font = est['th_font']
        cell.fill = est['sub_th_fill']
        cell.alignment = est['center']
        cell.border = est['border']
    ws2.row_dimensions[4].height = 22

    por_profesor = defaultdict(list)
    for a in asignaciones_ord:
        por_profesor[a.profesor].append(a)

    row2 = 4
    for idx, (prof, asigs) in enumerate(sorted(por_profesor.items(), key=lambda x: x[0].nombres), 1):
        row2 += 1
        h, m, _ = calcular_horas_asignaciones(asigs)
        horas_str = f"{h}h {m:02d}min" if m else f"{h}h"
        dias_cnt = len({a.dia_semana for a in asigs})
        areas_str = ', '.join(sorted({a.get_area_coordinacion_display() for a in asigs}))
        vals2 = [idx, prof.nombres, prof.identificacion, len(asigs), horas_str, dias_cnt, areas_str]
        for col, val in enumerate(vals2, 1):
            cell = ws2.cell(row=row2, column=col, value=val)
            cell.font = est['info']
            cell.border = est['border']
            cell.alignment = est['center'] if col in (1, 3, 4, 5, 6) else est['left']
            if idx % 2 == 0:
                cell.fill = est['alt_fill']

    widths2 = [5, 32, 16, 15, 18, 14, 38]
    for i, width in enumerate(widths2, 1):
        ws2.column_dimensions[get_column_letter(i)].width = width
    ws2.freeze_panes = 'A5'

    wb.save(buffer)
    buffer.seek(0)
    return buffer


def generar_excel_horario_profesor(profesor, asignaciones, periodo_texto='Todos los periodos', buffer=None):
    """Genera el horario semanal individual de un profesor en Excel."""
    if buffer is None:
        buffer = io.BytesIO()

    est = _estilos_base()
    wb = Workbook()
    ws = wb.active
    ws.title = 'Horario Docente'

    ws.merge_cells('A1:N1')
    ws['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR'
    ws['A1'].font = est['titulo']
    ws['A1'].alignment = est['center']

    ws.merge_cells('A2:N2')
    ws['A2'] = 'HORARIO SEMANAL DOCENTE — CBSH'
    ws['A2'].font = est['subtitulo']
    ws['A2'].alignment = est['center']

    horas_tot, min_tot, _ = calcular_horas_asignaciones(asignaciones)
    horas_str = f"{horas_tot}h {min_tot:02d}min" if min_tot else f"{horas_tot}h"

    info_rows = [
        ('Profesor:', profesor.nombres, 'Documento:', profesor.documento_completo),
        ('Área:', profesor.get_area_display(), 'Vinculación:', profesor.get_tipo_vinculacion_display()),
        ('Nivel de formación:', profesor.get_nivel_formacion_display(), 'Categoría 894-833:', profesor.get_categoria_894_833_display()),
        ('Periodo:', periodo_texto, 'Carga semanal:', f"{horas_str} ({len(asignaciones)} bloque(s))"),
        ('Fecha de generación:', date.today().strftime('%d/%m/%Y'), 'Correo:', profesor.correo or '-'),
    ]
    r = 4
    for l1, v1, l2, v2 in info_rows:
        ws.cell(row=r, column=1, value=l1).font = est['info_bold']
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=7)
        ws.cell(row=r, column=2, value=v1).font = est['info']
        if l2:
            ws.cell(row=r, column=8, value=l2).font = est['info_bold']
            ws.merge_cells(start_row=r, start_column=9, end_row=r, end_column=14)
            ws.cell(row=r, column=9, value=v2).font = est['info']
        r += 1

    header_row = r + 1
    headers = [
        'Día', 'Hora Inicio', 'Hora Fin', 'Duración', 'Jornada', 'Particularidad',
        'Código', 'Curso', 'Programa', 'Tipo de Malla', 'Grupo', 'Coordinación', 'Sede', 'Espacio Físico (Tipo)'
    ]
    for col, title in enumerate(headers, 1):
        cell = ws.cell(row=header_row, column=col, value=title)
        cell.font = est['th_font']
        cell.fill = est['th_fill']
        cell.alignment = est['center']
        cell.border = est['border']
    ws.row_dimensions[header_row].height = 24

    row = header_row
    asignaciones_ord = sorted(
        asignaciones,
        key=lambda a: (DIA_ORDEN_IDX.get(a.dia_semana, 99), a.hora_inicio)
    )

    if not asignaciones_ord:
        row += 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=14)
        c = ws.cell(row=row, column=1, value='Sin asignaciones registradas para el periodo seleccionado.')
        c.font = est['info']
        c.alignment = est['center']
    else:
        for idx, a in enumerate(asignaciones_ord, 1):
            row += 1
            vals = [
                a.get_dia_semana_display(),
                a.hora_inicio.strftime('%H:%M'),
                a.hora_fin.strftime('%H:%M'),
                a.duracion_display(),
                a.jornada_nombre,
                a.jornada_particularidad,
                a.materia.codigo,
                a.materia.nombre,
                a.materia.programa.nombre if a.materia.programa else '-',
                a.materia.tipo_malla or '-',
                a.grupo or '-',
                a.get_area_coordinacion_display(),
                a.espacio_sede_nombre,
                f"{a.espacio_nombre} ({a.espacio_tipo_display})" if a.espacio else 'Por asignar',
            ]
            for col, val in enumerate(vals, 1):
                cell = ws.cell(row=row, column=col, value=val)
                cell.font = est['info']
                cell.border = est['border']
                cell.alignment = est['center'] if col in (1, 2, 3, 4, 5, 7, 11) else est['left']
                if idx % 2 == 0:
                    cell.fill = est['alt_fill']
                if col == 14 and a.espacio_es_laboratorio:
                    cell.fill = est['lab_fill']

    # Fila total
    row += 1
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=3)
    c_lbl = ws.cell(row=row, column=1, value='TOTAL CARGA SEMANAL:')
    c_lbl.font = est['info_bold']
    c_lbl.alignment = est['center']
    c_lbl.fill = est['total_fill']

    c_tot = ws.cell(row=row, column=4, value=horas_str)
    c_tot.font = est['info_bold']
    c_tot.alignment = est['center']
    c_tot.fill = est['total_fill']
    for col in range(1, 15):
        cell = ws.cell(row=row, column=col)
        cell.border = est['border']
        cell.fill = est['total_fill']

    col_widths = [12, 11, 11, 11, 22, 36, 12, 26, 24, 22, 8, 19, 20, 26]
    for i, width in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = f'A{header_row + 1}'

    wb.save(buffer)
    buffer.seek(0)
    return buffer


def generar_excel_consolidado_profesores(profesores_info, filtros_texto='Todos los profesores', buffer=None):
    """Genera el Consolidado General de Profesores en Excel."""
    if buffer is None:
        buffer = io.BytesIO()

    est = _estilos_base()
    wb = Workbook()
    ws = wb.active
    ws.title = 'Consolidado Profesores'

    ws.merge_cells('A1:N1')
    ws['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR'
    ws['A1'].font = est['titulo']
    ws['A1'].alignment = est['center']

    ws.merge_cells('A2:N2')
    ws['A2'] = 'CONSOLIDADO DE PROFESORES — CBSH'
    ws['A2'].font = est['subtitulo']
    ws['A2'].alignment = est['center']

    ws['A4'] = 'Filtros:'
    ws['A4'].font = est['info_bold']
    ws.merge_cells('B4:I4')
    ws['B4'] = filtros_texto
    ws['B4'].font = est['info']

    ws['K4'] = 'Fecha:'
    ws['K4'].font = est['info_bold']
    ws['L4'] = date.today().strftime('%d/%m/%Y')
    ws['L4'].font = est['info']

    ws['M4'] = 'Total:'
    ws['M4'].font = est['info_bold']
    ws['N4'] = len(profesores_info)
    ws['N4'].font = est['info_bold']

    headers = [
        '#', 'Nombres y Apellidos', 'Tipo Doc.', 'N° Documento', 'Área',
        'Tipo de Vinculación', 'Nivel de Formación', 'Categoría 894-833',
        'Especialidad', 'Teléfono', 'Correo Electrónico',
        'Bloques Asignados', 'Horas Semanales', 'Estado'
    ]
    header_row = 6
    for col, title in enumerate(headers, 1):
        cell = ws.cell(row=header_row, column=col, value=title)
        cell.font = est['th_font']
        cell.fill = est['th_fill']
        cell.alignment = est['center']
        cell.border = est['border']
    ws.row_dimensions[header_row].height = 24

    row = header_row
    for idx, item in enumerate(profesores_info, 1):
        row += 1
        p = item['profesor']
        h, m = item['horas'], item['minutos']
        horas_str = f"{h}h {m:02d}min" if m else f"{h}h"
        vals = [
            idx,
            p.nombres,
            p.get_tipo_documento_display(),
            p.identificacion,
            p.get_area_display(),
            p.get_tipo_vinculacion_display(),
            p.get_nivel_formacion_display(),
            p.get_categoria_894_833_display(),
            p.especialidad or '-',
            p.telefono or '-',
            p.correo or '-',
            item['bloques'],
            horas_str,
            'Activo' if p.activo else 'Inactivo',
        ]
        for col, val in enumerate(vals, 1):
            cell = ws.cell(row=row, column=col, value=val)
            cell.font = est['info']
            cell.border = est['border']
            cell.alignment = est['center'] if col in (1, 3, 4, 6, 8, 10, 12, 13, 14) else est['left']
            if idx % 2 == 0:
                cell.fill = est['alt_fill']

    col_widths = [5, 32, 10, 16, 36, 18, 22, 18, 22, 15, 28, 14, 15, 11]
    for i, width in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width

    ws.freeze_panes = 'A7'
    ws.auto_filter.ref = f"A6:N{max(6, row)}"

    wb.save(buffer)
    buffer.seek(0)
    return buffer
