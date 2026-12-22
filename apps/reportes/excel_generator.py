"""
Generador de reportes Excel profesionales con openpyxl.

Genera:
1. Reporte General de Asignaciones (con hoja de detalle y hoja resumen por docente/área)
2. Horario Individual por Profesor
"""
import io
import re
import unicodedata
from datetime import date
from decimal import Decimal
from collections import defaultdict
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.utils import get_column_letter

from apps.asignaciones.views import (
    DIAS_SEMANA_ORDEN,
    calcular_horas_asignaciones,
    construir_matriz_horario,
    detectar_cruces_en_lista,
)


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
    ws['A2'] = 'ASIGNACIÓN ACADÉMICA — DEPARTAMENTO DE CIENCIAS BÁSICAS SOCIALES Y HUMANAS'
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
        'Grupos Fusionados', 'Coordinación / Área', 'Profesor', 'Identificación', 'Sede', 'Espacio Físico',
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

    fusion_fill = PatternFill(start_color='F3E8FF', end_color='F3E8FF', fill_type='solid')
    row = header_row
    for idx, a in enumerate(asignaciones_ord, 1):
        row += 1
        horario_txt = f"{a.hora_inicio.strftime('%H:%M')} - {a.hora_fin.strftime('%H:%M')} ({a.duracion_display()})"
        fus_list = a.cursos_fusionados_lista()
        if fus_list:
            fus_txt = 'Fusionado con: ' + ' | '.join(
                f"{mf.codigo} - {mf.nombre} ({mf.programa.nombre if mf.programa else 'Sin programa'} · Sem. {mf.semestre})"
                for mf in fus_list
            )
        else:
            fus_txt = '-'
        vals = [
            idx,
            a.periodo,
            a.materia.codigo,
            a.materia.nombre,
            a.materia.programa.nombre if a.materia.programa else '-',
            a.materia.tipo_malla or '-',
            a.materia.semestre,
            a.grupo or '-',
            fus_txt,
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
            cell.alignment = est['center'] if col in (1, 2, 3, 7, 8, 12, 15, 16, 17, 18) else est['left']
            if fus_list and col == 9:
                cell.fill = fusion_fill
                cell.font = est['info_bold']
            elif idx % 2 == 0:
                cell.fill = est['alt_fill']
            if col == 15 and a.espacio_es_laboratorio:
                cell.fill = est['lab_fill']
                cell.font = est['info_bold']

    col_widths = [5, 11, 12, 28, 26, 22, 10, 8, 36, 19, 26, 15, 20, 22, 14, 12, 22, 24, 40]
    for i, width in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width

    ws.freeze_panes = 'A7'
    ws.auto_filter.ref = f"A6:S{max(6, row)}"

    # =========================================================================
    # HOJA 2: RESUMEN DE CARGA POR DOCENTE
    # =========================================================================
    ws2 = wb.create_sheet(title='Resumen por Profesor')
    ws2.merge_cells('A1:G1')
    ws2['A1'] = 'RESUMEN DE CARGA HORARIA POR PROFESOR'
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
    """Genera el horario semanal individual de un profesor en Excel (Hoja 1: Matriz Días x Horas; Hoja 2: Detalle)."""
    if buffer is None:
        buffer = io.BytesIO()

    est = _estilos_base()
    wb = Workbook()
    ws = wb.active
    ws.title = 'Horario Semanal'

    matriz = construir_matriz_horario(asignaciones)
    dias_cols = matriz['dias_columnas']
    total_cols = len(dias_cols) + 1
    last_col_letter = get_column_letter(total_cols)

    ws.merge_cells(f'A1:{last_col_letter}1')
    ws['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR — SEDE CÚCUTA'
    ws['A1'].font = est['titulo']
    ws['A1'].alignment = est['center']

    ws.merge_cells(f'A2:{last_col_letter}2')
    ws['A2'] = f'HORARIO SEMANAL DEL PROFESOR (DÍAS × HORAS) — DEPARTAMENTO DE CIENCIAS BÁSICAS SOCIALES Y HUMANAS | Periodo: {periodo_texto}'
    ws['A2'].font = est['subtitulo']
    ws['A2'].alignment = est['center']

    horas_acad_str = f"{matriz['total_horas_acad_txt']}h"

    info_rows = [
        ('Profesor:', profesor.nombres, 'Documento:', profesor.documento_completo),
        ('Área:', profesor.get_area_display(), 'Vinculación:', profesor.get_tipo_vinculacion_display()),
        ('Formación:', profesor.get_nivel_formacion_display(), 'Categoría 894-833:', profesor.get_categoria_894_833_display()),
        ('Periodo:', periodo_texto, 'Carga semanal:', f"{horas_acad_str} ({len(asignaciones)} bloque(s))"),
    ]
    r = 4
    mid_col = max(3, total_cols // 2)
    for l1, v1, l2, v2 in info_rows:
        ws.cell(row=r, column=1, value=l1).font = est['info_bold']
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=mid_col)
        ws.cell(row=r, column=2, value=v1).font = est['info']
        ws.cell(row=r, column=mid_col + 1, value=l2).font = est['info_bold']
        if mid_col + 2 <= total_cols:
            ws.merge_cells(start_row=r, start_column=mid_col + 2, end_row=r, end_column=total_cols)
            ws.cell(row=r, column=mid_col + 2, value=v2).font = est['info']
        r += 1

    header_row = r + 1
    # Encabezado: HORA | LUNES | MARTES | ...
    c_hora = ws.cell(row=header_row, column=1, value='HORA')
    c_hora.font = est['th_font']
    c_hora.fill = est['th_fill']
    c_hora.alignment = est['center']
    c_hora.border = est['border']

    for idx_d, d in enumerate(dias_cols, start=2):
        lbl = f"{d['nombre'].upper()}\n({d['horas_texto']})" if d['tiene_clases'] else d['nombre'].upper()
        c = ws.cell(row=header_row, column=idx_d, value=lbl)
        c.font = est['th_font']
        c.fill = est['th_fill']
        c.alignment = est['center']
        c.border = est['border']
    ws.row_dimensions[header_row].height = 28

    sec_fill = PatternFill(start_color='E8F5E9', end_color='E8F5E9', fill_type='solid')
    clase_fill = PatternFill(start_color='F0FDF4', end_color='F0FDF4', fill_type='solid')
    hora_fill = PatternFill(start_color='F8FAF9', end_color='F8FAF9', fill_type='solid')

    row = header_row
    for seccion in matriz['secciones']:
        row += 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=total_cols)
        sc = ws.cell(row=row, column=1, value=seccion['titulo'])
        sc.font = est['info_bold']
        sc.fill = sec_fill
        sc.alignment = est['left']
        for col_i in range(1, total_cols + 1):
            ws.cell(row=row, column=col_i).border = est['border']
            ws.cell(row=row, column=col_i).fill = sec_fill
        ws.row_dimensions[row].height = 19

        sec_start_row = row + 1
        for f_idx, fila in enumerate(seccion['filas']):
            row += 1
            ch = ws.cell(row=row, column=1, value=fila['etiqueta'])
            ch.font = est['info_bold']
            ch.fill = hora_fill
            ch.alignment = est['center']
            ch.border = est['border']

            max_lines = 2
            for d_idx, celda in enumerate(fila['celdas'], start=2):
                cell = ws.cell(row=row, column=d_idx)
                cell.border = est['border']
                if celda.get('skip'):
                    continue
                asigs = celda.get('asignaciones') or []
                if asigs:
                    bloques_txt = []
                    for a in asigs:
                        prog_s = f"{a.materia.programa.nombre} - Sem {a.materia.semestre}" if a.materia.programa else f"Sem {a.materia.semestre}"
                        aula_s = a.espacio_display
                        bloques_txt.append(
                            f"{a.materia.nombre} ({a.materia.codigo})\n"
                            f"{prog_s}\n"
                            f"Grp: {a.grupo or '-'} | Aula: {aula_s}"
                        )
                    txt_final = '\n---\n'.join(bloques_txt)
                    cell.value = txt_final
                    cell.font = est['info']
                    cell.alignment = est['center']
                    cell.fill = est['lab_fill'] if any(a.espacio_es_laboratorio for a in asigs) else clase_fill
                    span = celda.get('rowspan', 1)
                    if span > 1:
                        ws.merge_cells(start_row=row, start_column=d_idx, end_row=row + span - 1, end_column=d_idx)
                        for mr in range(row, row + span):
                            ws.cell(row=mr, column=d_idx).border = est['border']
                    else:
                        max_lines = max(max_lines, txt_final.count('\n') + 1)
            ws.row_dimensions[row].height = max(28, min(68, max_lines * 13))

    ws.column_dimensions['A'].width = 18
    for col_i in range(2, total_cols + 1):
        ws.column_dimensions[get_column_letter(col_i)].width = 27
    ws.freeze_panes = f'B{header_row + 1}'
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    # Hoja 2: Detalle tabular de bloques
    ws2 = wb.create_sheet(title='Detalle de Bloques')
    headers2 = [
        'Día', 'Hora Inicio', 'Hora Fin', 'Duración', 'Jornada', 'Particularidad',
        'Código', 'Curso', 'Programa', 'Tipo de Malla', 'Grupo', 'Coordinación', 'Sede', 'Espacio Físico (Tipo)'
    ]
    for col, title in enumerate(headers2, 1):
        cell = ws2.cell(row=1, column=col, value=title)
        cell.font = est['th_font']
        cell.fill = est['th_fill']
        cell.alignment = est['center']
        cell.border = est['border']
    ws2.row_dimensions[1].height = 24

    asignaciones_ord = sorted(
        asignaciones,
        key=lambda a: (DIA_ORDEN_IDX.get(a.dia_semana, 99), a.hora_inicio)
    )
    row2 = 1
    for idx, a in enumerate(asignaciones_ord, 1):
        row2 += 1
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
            cell = ws2.cell(row=row2, column=col, value=val)
            cell.font = est['info']
            cell.border = est['border']
            cell.alignment = est['center'] if col in (1, 2, 3, 4, 5, 7, 11) else est['left']
            if idx % 2 == 0:
                cell.fill = est['alt_fill']
            if col == 14 and a.espacio_es_laboratorio:
                cell.fill = est['lab_fill']

    col_widths2 = [12, 11, 11, 11, 22, 36, 12, 26, 24, 22, 8, 19, 20, 26]
    for i, width in enumerate(col_widths2, 1):
        ws2.column_dimensions[get_column_letter(i)].width = width
    ws2.freeze_panes = 'A2'

    wb.save(buffer)
    buffer.seek(0)
    return buffer


def _nombre_hoja_unico(nombre_profesor, usados):
    """Genera un nombre de hoja Excel válido (<=31 caracteres, sin caracteres prohibidos y único)."""
    s = unicodedata.normalize('NFKD', str(nombre_profesor or 'PROFESOR').strip())
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r'[\\/*?:\[\]]', '', s)
    s = re.sub(r'\s+', '_', s).upper().strip('_') or 'PROFESOR'
    base = s[:31]
    cand = base
    n = 2
    while cand.upper() in usados:
        suf = f"_{n}"
        cand = f"{base[:31 - len(suf)]}{suf}"
        n += 1
    usados.add(cand.upper())
    return cand


def _poblar_hoja_horario_matriz(
    ws,
    profesor,
    asignaciones,
    periodo_texto,
    est,
    horas_otras=None,
    descripcion_otras='',
    enlace_resumen=False,
):
    """Llena una hoja de Excel con el horario semanal en matriz (Días horizontal × Horas vertical)."""
    matriz = construir_matriz_horario(asignaciones)
    dias_cols = matriz['dias_columnas']
    total_cols = len(dias_cols) + 1
    last_col_letter = get_column_letter(total_cols)

    ws.merge_cells(f'A1:{last_col_letter}1')
    ws['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR — SEDE CÚCUTA'
    ws['A1'].font = est['titulo']
    ws['A1'].alignment = est['center']

    ws.merge_cells(f'A2:{last_col_letter}2')
    ws['A2'] = f'HORARIO SEMANAL DEL PROFESOR (DÍAS × HORAS) — DEPARTAMENTO DE CIENCIAS BÁSICAS SOCIALES Y HUMANAS | Periodo: {periodo_texto}'
    ws['A2'].font = est['subtitulo']
    ws['A2'].alignment = est['center']

    if enlace_resumen:
        c_back = ws.cell(row=3, column=1, value='← Volver al RESUMEN')
        c_back.hyperlink = "#'RESUMEN'!A1"
        c_back.font = Font(name='Calibri', size=9, bold=True, color='09843B', underline='single')

    horas_acad = matriz['total_horas_acad']
    horas_acad_str = f"{matriz['total_horas_acad_txt']}h"
    if horas_otras is not None:
        h_otras_d = Decimal(horas_otras).quantize(Decimal('0.01'))
        h_otras_txt = f"{int(h_otras_d)}h" if h_otras_d == int(h_otras_d) else f"{h_otras_d}h"
        h_tot_d = (horas_acad + h_otras_d).quantize(Decimal('0.01'))
        h_tot_txt = f"{int(h_tot_d)}h" if h_tot_d == int(h_tot_d) else f"{h_tot_d}h"
        carga_resumen = f"Clase: {horas_acad_str} | Otras: {h_otras_txt} | Total: {h_tot_txt}"
    else:
        carga_resumen = f"{horas_acad_str} ({len(asignaciones)} bloque(s))"

    info_rows = [
        ('Profesor:', profesor.nombres, 'Documento:', profesor.documento_completo),
        ('Área:', profesor.get_area_display(), 'Vinculación:', profesor.get_tipo_vinculacion_display()),
        ('Formación:', profesor.get_nivel_formacion_display(), 'Categoría 894-833:', profesor.get_categoria_894_833_display()),
        ('Periodo:', periodo_texto, 'Carga semanal:', carga_resumen),
    ]
    r = 4
    mid_col = max(3, total_cols // 2)
    for l1, v1, l2, v2 in info_rows:
        ws.cell(row=r, column=1, value=l1).font = est['info_bold']
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=mid_col)
        ws.cell(row=r, column=2, value=v1).font = est['info']
        ws.cell(row=r, column=mid_col + 1, value=l2).font = est['info_bold']
        if mid_col + 2 <= total_cols:
            ws.merge_cells(start_row=r, start_column=mid_col + 2, end_row=r, end_column=total_cols)
            ws.cell(row=r, column=mid_col + 2, value=v2).font = est['info']
        r += 1

    header_row = r + 1
    c_hora = ws.cell(row=header_row, column=1, value='HORA')
    c_hora.font = est['th_font']
    c_hora.fill = est['th_fill']
    c_hora.alignment = est['center']
    c_hora.border = est['border']

    for idx_d, d in enumerate(dias_cols, start=2):
        lbl = f"{d['nombre'].upper()}\n({d['horas_texto']})" if d['tiene_clases'] else d['nombre'].upper()
        c = ws.cell(row=header_row, column=idx_d, value=lbl)
        c.font = est['th_font']
        c.fill = est['th_fill']
        c.alignment = est['center']
        c.border = est['border']
    ws.row_dimensions[header_row].height = 28

    sec_fill = PatternFill(start_color='E8F5E9', end_color='E8F5E9', fill_type='solid')
    clase_fill = PatternFill(start_color='F0FDF4', end_color='F0FDF4', fill_type='solid')
    hora_fill = PatternFill(start_color='F8FAF9', end_color='F8FAF9', fill_type='solid')

    row = header_row
    for seccion in matriz['secciones']:
        row += 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=total_cols)
        sc = ws.cell(row=row, column=1, value=seccion['titulo'])
        sc.font = est['info_bold']
        sc.fill = sec_fill
        sc.alignment = est['left']
        for col_i in range(1, total_cols + 1):
            ws.cell(row=row, column=col_i).border = est['border']
            ws.cell(row=row, column=col_i).fill = sec_fill
        ws.row_dimensions[row].height = 19

        for fila in seccion['filas']:
            row += 1
            ch = ws.cell(row=row, column=1, value=fila['etiqueta'])
            ch.font = est['info_bold']
            ch.fill = hora_fill
            ch.alignment = est['center']
            ch.border = est['border']

            max_lines = 2
            for d_idx, celda in enumerate(fila['celdas'], start=2):
                cell = ws.cell(row=row, column=d_idx)
                cell.border = est['border']
                if celda.get('skip'):
                    continue
                asigs = celda.get('asignaciones') or []
                if asigs:
                    bloques_txt = []
                    for a in asigs:
                        prog_s = f"{a.materia.programa.nombre} - Sem {a.materia.semestre}" if a.materia.programa else f"Sem {a.materia.semestre}"
                        aula_s = a.espacio_display
                        bloques_txt.append(
                            f"{a.materia.nombre} ({a.materia.codigo})\n"
                            f"{prog_s}\n"
                            f"Grp: {a.grupo or '-'} | Aula: {aula_s}"
                        )
                    txt_final = '\n---\n'.join(bloques_txt)
                    cell.value = txt_final
                    cell.font = est['info']
                    cell.alignment = est['center']
                    cell.fill = est['lab_fill'] if any(a.espacio_es_laboratorio for a in asigs) else clase_fill
                    span = celda.get('rowspan', 1)
                    if span > 1:
                        ws.merge_cells(start_row=row, start_column=d_idx, end_row=row + span - 1, end_column=d_idx)
                        for mr in range(row, row + span):
                            ws.cell(row=mr, column=d_idx).border = est['border']
                    else:
                        max_lines = max(max_lines, txt_final.count('\n') + 1)
            ws.row_dimensions[row].height = max(28, min(68, max_lines * 13))

    if horas_otras is not None and (Decimal(horas_otras) > 0 or descripcion_otras):
        row += 2
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=total_cols)
        c_ot = ws.cell(row=row, column=1, value=f'OTRAS ACTIVIDADES ({horas_otras} h semanales)')
        c_ot.font = est['info_bold']
        c_ot.fill = est['total_fill']
        for col_i in range(1, total_cols + 1):
            ws.cell(row=row, column=col_i).border = est['border']
            ws.cell(row=row, column=col_i).fill = est['total_fill']
        row += 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=total_cols)
        c_desc = ws.cell(row=row, column=1, value=descripcion_otras or 'Sin detalle registrado.')
        c_desc.font = est['info']
        c_desc.alignment = est['left']
        for col_i in range(1, total_cols + 1):
            ws.cell(row=row, column=col_i).border = est['border']
        lineas_d = max(2, (descripcion_otras or '').count('\n') + 1)
        ws.row_dimensions[row].height = min(140, lineas_d * 15)

    ws.column_dimensions['A'].width = 18
    for col_i in range(2, total_cols + 1):
        ws.column_dimensions[get_column_letter(col_i)].width = 27
    ws.freeze_panes = f'B{header_row + 1}'
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    return matriz


def generar_excel_horarios_todos_profesores(
    profesores_datos,
    periodo_texto='Todos los periodos',
    filtros_texto='Todos los profesores',
    buffer=None,
):
    """
    Genera un libro Excel con:
    - Hoja 1 (RESUMEN): consolidado de todos los profesores con horas clase, otras actividades,
      total horas, control de cruces e hipervínculo directo a la hoja de cada profesor.
    - Hojas 2..N: una hoja por cada profesor con su horario semanal en matriz (Días × Horas).
    """
    if buffer is None:
        buffer = io.BytesIO()

    est = _estilos_base()
    wb = Workbook()
    ws_res = wb.active
    ws_res.title = 'RESUMEN'

    ws_res.merge_cells('A1:J1')
    ws_res['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR — SEDE CÚCUTA'
    ws_res['A1'].font = est['titulo']
    ws_res['A1'].alignment = est['center']

    ws_res.merge_cells('A2:J2')
    ws_res['A2'] = f'LIBRO DE HORARIOS POR PROFESOR (1 HOJA POR PROFESOR) — {periodo_texto}'
    ws_res['A2'].font = est['subtitulo']
    ws_res['A2'].alignment = est['center']

    ws_res.merge_cells('A3:J3')
    ws_res['A3'] = f'{filtros_texto} | Generado: {date.today().strftime("%d/%m/%Y")}'
    ws_res['A3'].font = est['info']
    ws_res['A3'].alignment = est['center']

    headers = [
        'No.', 'Profesor', 'Documento', 'Área', 'Bloques',
        'Horas Clase', 'Otras Actividades', 'Total Horas', 'Cruces', 'Hoja de Horario'
    ]
    header_row = 5
    for col, title in enumerate(headers, 1):
        cell = ws_res.cell(row=header_row, column=col, value=title)
        cell.font = est['th_font']
        cell.fill = est['th_fill']
        cell.alignment = est['center']
        cell.border = est['border']
    ws_res.row_dimensions[header_row].height = 24

    hojas_usadas = {'RESUMEN'}
    link_font = Font(name='Calibri', size=9, bold=True, color='09843B', underline='single')

    row = header_row
    tot_bloques = 0
    tot_clase = Decimal('0.00')
    tot_otras = Decimal('0.00')

    for idx, item in enumerate(profesores_datos, 1):
        prof = item['profesor']
        asigs = item['asignaciones']
        h_otras = Decimal(item.get('horas_otras', Decimal('0.00'))).quantize(Decimal('0.01'))
        desc_otras = item.get('descripcion_otras', '')

        sheet_name = _nombre_hoja_unico(prof.nombres, hojas_usadas)
        ws_prof = wb.create_sheet(title=sheet_name)
        matriz = _poblar_hoja_horario_matriz(
            ws_prof,
            prof,
            asigs,
            periodo_texto=periodo_texto,
            est=est,
            horas_otras=h_otras,
            descripcion_otras=desc_otras,
            enlace_resumen=True,
        )

        h_clase = matriz['total_horas_acad']
        h_total = (h_clase + h_otras).quantize(Decimal('0.01'))
        cruces, _ = detectar_cruces_en_lista(asigs)

        tot_bloques += len(asigs)
        tot_clase += h_clase
        tot_otras += h_otras

        row += 1
        vals = [
            idx,
            prof.nombres,
            prof.documento_completo,
            prof.get_area_display(),
            len(asigs),
            float(h_clase),
            float(h_otras),
            float(h_total),
            'Sin cruces' if not cruces else f'{len(cruces)} cruce(s)',
            sheet_name,
        ]
        for col, val in enumerate(vals, 1):
            cell = ws_res.cell(row=row, column=col, value=val)
            cell.font = est['info']
            cell.border = est['border']
            cell.alignment = est['center'] if col in (1, 3, 5, 6, 7, 8, 9, 10) else est['left']
            if idx % 2 == 0:
                cell.fill = est['alt_fill']
            if col in (6, 7, 8):
                cell.number_format = '0.00'
            if col == 10:
                cell.hyperlink = f"#'{sheet_name}'!A1"
                cell.font = link_font

    # Fila TOTAL GENERAL
    row += 1
    ws_res.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
    c_tot_lbl = ws_res.cell(row=row, column=1, value=f'TOTAL GENERAL ({len(profesores_datos)} profesores):')
    c_tot_lbl.font = est['info_bold']
    c_tot_lbl.alignment = est['center']

    tot_vals = {
        5: tot_bloques,
        6: float(tot_clase.quantize(Decimal('0.01'))),
        7: float(tot_otras.quantize(Decimal('0.01'))),
        8: float((tot_clase + tot_otras).quantize(Decimal('0.01'))),
    }
    for col in range(1, 11):
        cell = ws_res.cell(row=row, column=col)
        if col in tot_vals:
            cell.value = tot_vals[col]
            cell.alignment = est['center']
            if col in (6, 7, 8):
                cell.number_format = '0.00'
        cell.font = est['info_bold']
        cell.fill = est['total_fill']
        cell.border = est['border']

    widths = [6, 34, 18, 34, 10, 13, 16, 13, 13, 28]
    for i, w in enumerate(widths, 1):
        ws_res.column_dimensions[get_column_letter(i)].width = w
    ws_res.freeze_panes = 'A6'
    ws_res.auto_filter.ref = f"A5:J{max(5, row - 1)}"
    ws_res.page_setup.orientation = ws_res.ORIENTATION_LANDSCAPE
    ws_res.page_setup.fitToWidth = 1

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

    ws.merge_cells('A1:O1')
    ws['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR'
    ws['A1'].font = est['titulo']
    ws['A1'].alignment = est['center']

    ws.merge_cells('A2:O2')
    ws['A2'] = 'CONSOLIDADO DE PROFESORES — DEPARTAMENTO DE CIENCIAS BÁSICAS SOCIALES Y HUMANAS'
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
        'Especialidad', 'Cumpleaños', 'Teléfono', 'Correo Electrónico',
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
            p.fecha_cumpleanos.strftime('%d/%m/%Y') if p.fecha_cumpleanos else '-',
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
            cell.alignment = est['center'] if col in (1, 3, 4, 6, 8, 10, 11, 13, 14, 15) else est['left']
            if idx % 2 == 0:
                cell.fill = est['alt_fill']

    col_widths = [5, 32, 10, 16, 36, 18, 22, 18, 22, 14, 15, 28, 14, 15, 11]
    for i, width in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width

    ws.freeze_panes = 'A7'
    ws.auto_filter.ref = f"A6:O{max(6, row)}"

    wb.save(buffer)
    buffer.seek(0)
    return buffer


def generar_excel_horario_programa(programa, asignaciones, periodo_texto='Todos los periodos', buffer=None):
    """
    Genera un libro Excel de Horarios por Programa Académico:
    - Hoja 1: 'RESUMEN' con totales por semestre y enlaces directos a cada hoja.
    - 1 hoja por cada semestre con horarios asignados ('Semestre 1', 'Semestre 2', ...),
      con matriz semanal Días × Horas (celdas combinadas), etiqueta de curso fusionado
      con otros programas, y tabla detallada debajo.
    """
    if buffer is None:
        buffer = io.BytesIO()

    est = _estilos_base()
    wb = Workbook()

    # Agrupar asignaciones por semestre del curso perteneciente a este programa
    por_semestre = defaultdict(list)
    info_por_asig = {}
    for a in asignaciones:
        ip = a.info_para_programa(programa.pk)
        info_por_asig[a.pk] = ip
        sem = ip['curso_local'].semestre or 1
        por_semestre[sem].append(a)

    semestres_orden = sorted(por_semestre.keys())

    sec_fill = PatternFill(start_color='E8F5E9', end_color='E8F5E9', fill_type='solid')
    clase_fill = PatternFill(start_color='F0FDF4', end_color='F0FDF4', fill_type='solid')
    fusion_fill = PatternFill(start_color='F3E8FF', end_color='F3E8FF', fill_type='solid')
    hora_fill = PatternFill(start_color='F8FAF9', end_color='F8FAF9', fill_type='solid')
    total_fill = PatternFill(start_color='DCFCE7', end_color='DCFCE7', fill_type='solid')
    link_font = Font(name='Calibri', size=10, color='09843B', underline='single', bold=True)

    # =========================================================================
    # HOJA 1: RESUMEN POR SEMESTRE
    # =========================================================================
    ws_res = wb.active
    ws_res.title = 'RESUMEN'

    ws_res.merge_cells('A1:F1')
    ws_res['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR — SEDE CÚCUTA'
    ws_res['A1'].font = est['titulo']
    ws_res['A1'].alignment = est['center']

    ws_res.merge_cells('A2:F2')
    ws_res['A2'] = f'HORARIOS POR PROGRAMA ACADÉMICO (1 HOJA POR SEMESTRE) — DEPARTAMENTO DE CIENCIAS BÁSICAS SOCIALES Y HUMANAS | Periodo: {periodo_texto}'
    ws_res['A2'].font = est['subtitulo']
    ws_res['A2'].alignment = est['center']

    total_bloques_all = len(asignaciones)
    total_fusion_all = sum(1 for a in asignaciones if info_por_asig[a.pk]['es_fusionado'])
    total_horas_all = sum((a.horas_academicas() for a in asignaciones), Decimal('0.00')).quantize(Decimal('0.01'))
    total_horas_all_txt = f"{int(total_horas_all)}" if total_horas_all == int(total_horas_all) else f"{total_horas_all}"

    meta_rows = [
        ('Programa:', programa.nombre, 'Código:', programa.codigo),
        ('Periodo:', periodo_texto, 'Semestres con horario:', str(len(semestres_orden))),
        ('Total bloques:', str(total_bloques_all), 'Cursos fusionados:', f"{total_fusion_all} · Total horas: {total_horas_all_txt}h"),
    ]
    r_m = 4
    for l1, v1, l2, v2 in meta_rows:
        ws_res.cell(row=r_m, column=1, value=l1).font = est['info_bold']
        ws_res.merge_cells(start_row=r_m, start_column=2, end_row=r_m, end_column=3)
        ws_res.cell(row=r_m, column=2, value=v1).font = est['info']
        ws_res.cell(row=r_m, column=4, value=l2).font = est['info_bold']
        ws_res.merge_cells(start_row=r_m, start_column=5, end_row=r_m, end_column=6)
        ws_res.cell(row=r_m, column=5, value=v2).font = est['info']
        r_m += 1

    res_headers = ['#', 'Semestre', 'Bloques Programados', 'Cursos Fusionados', 'Horas Clase', 'Hoja de Horario']
    hdr_row = r_m + 1
    for col, title in enumerate(res_headers, 1):
        c = ws_res.cell(row=hdr_row, column=col, value=title)
        c.font = est['th_font']
        c.fill = est['th_fill']
        c.alignment = est['center']
        c.border = est['border']
    ws_res.row_dimensions[hdr_row].height = 24

    r_cur = hdr_row
    for idx, sem in enumerate(semestres_orden, 1):
        r_cur += 1
        asigs_sem = por_semestre[sem]
        hoja_nom = f'Semestre {sem}'
        fus_cnt = sum(1 for a in asigs_sem if info_por_asig[a.pk]['es_fusionado'])
        h_sem = sum((a.horas_academicas() for a in asigs_sem), Decimal('0.00')).quantize(Decimal('0.01'))
        h_sem_txt = f"{int(h_sem)}h" if h_sem == int(h_sem) else f"{h_sem}h"
        vals = [idx, f'Semestre {sem}', len(asigs_sem), fus_cnt, h_sem_txt, 'Abrir horario']
        for col, val in enumerate(vals, 1):
            c = ws_res.cell(row=r_cur, column=col, value=val)
            c.font = est['info']
            c.border = est['border']
            c.alignment = est['center']
            if idx % 2 == 0:
                c.fill = est['alt_fill']
            if col == 6:
                c.hyperlink = f"#'{hoja_nom}'!A1"
                c.font = link_font

    if semestres_orden:
        r_cur += 1
        tot_vals = ['', 'TOTAL GENERAL', total_bloques_all, total_fusion_all, f'{total_horas_all_txt}h', '']
        for col, val in enumerate(tot_vals, 1):
            c = ws_res.cell(row=r_cur, column=col, value=val)
            c.font = est['info_bold']
            c.fill = total_fill
            c.alignment = est['center']
            c.border = est['border']
    else:
        r_cur += 1
        ws_res.merge_cells(start_row=r_cur, start_column=1, end_row=r_cur, end_column=6)
        c = ws_res.cell(row=r_cur, column=1, value=f'No hay horarios asignados para {programa.nombre} en {periodo_texto}.')
        c.font = est['info']
        c.alignment = est['center']
        c.border = est['border']

    for col_i, width in enumerate([6, 22, 22, 20, 16, 18], 1):
        ws_res.column_dimensions[get_column_letter(col_i)].width = width
    ws_res.freeze_panes = f'A{hdr_row + 1}'

    # =========================================================================
    # HOJAS POR SEMESTRE (1 HOJA POR SEMESTRE)
    # =========================================================================
    for sem in semestres_orden:
        asigs_sem = por_semestre[sem]
        ws = wb.create_sheet(title=f'Semestre {sem}')

        matriz = construir_matriz_horario(asigs_sem)
        dias_cols = matriz['dias_columnas']
        total_cols = len(dias_cols) + 1
        last_col_letter = get_column_letter(total_cols)

        ws.merge_cells(f'A1:{last_col_letter}1')
        ws['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR — SEDE CÚCUTA'
        ws['A1'].font = est['titulo']
        ws['A1'].alignment = est['center']

        ws.merge_cells(f'A2:{last_col_letter}2')
        ws['A2'] = f'HORARIO SEMANAL — {programa.nombre.upper()} · SEMESTRE {sem} | Periodo: {periodo_texto}'
        ws['A2'].font = est['subtitulo']
        ws['A2'].alignment = est['center']

        c_back = ws.cell(row=3, column=1, value='← Volver al Resumen')
        c_back.hyperlink = "#'RESUMEN'!A1"
        c_back.font = link_font

        fus_sem = sum(1 for a in asigs_sem if info_por_asig[a.pk]['es_fusionado'])
        ws.merge_cells(f'B3:{last_col_letter}3')
        ws['B3'] = (
            f"Código Programa: {programa.codigo}  |  Bloques: {len(asigs_sem)}  |  "
            f"Fusionados: {fus_sem}  |  Total Horas: {matriz['total_horas_acad_txt']}h"
        )
        ws['B3'].font = est['info_bold']
        ws['B3'].alignment = Alignment(horizontal='right', vertical='center', wrap_text=True)

        header_row = 5
        c_hora = ws.cell(row=header_row, column=1, value='HORA')
        c_hora.font = est['th_font']
        c_hora.fill = est['th_fill']
        c_hora.alignment = est['center']
        c_hora.border = est['border']

        for idx_d, d in enumerate(dias_cols, start=2):
            lbl = f"{d['nombre'].upper()}\n({d['horas_texto']})" if d['tiene_clases'] else d['nombre'].upper()
            c = ws.cell(row=header_row, column=idx_d, value=lbl)
            c.font = est['th_font']
            c.fill = est['th_fill']
            c.alignment = est['center']
            c.border = est['border']
        ws.row_dimensions[header_row].height = 28

        row = header_row
        for seccion in matriz['secciones']:
            row += 1
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=total_cols)
            sc = ws.cell(row=row, column=1, value=seccion['titulo'])
            sc.font = est['info_bold']
            sc.fill = sec_fill
            sc.alignment = est['left']
            for col_i in range(1, total_cols + 1):
                ws.cell(row=row, column=col_i).border = est['border']
                ws.cell(row=row, column=col_i).fill = sec_fill
            ws.row_dimensions[row].height = 19

            for fila in seccion['filas']:
                row += 1
                ch = ws.cell(row=row, column=1, value=fila['etiqueta'])
                ch.font = est['info_bold']
                ch.fill = hora_fill
                ch.alignment = est['center']
                ch.border = est['border']

                max_lines = 2
                for d_idx, celda in enumerate(fila['celdas'], start=2):
                    cell = ws.cell(row=row, column=d_idx)
                    cell.border = est['border']
                    if celda.get('skip'):
                        continue
                    asigs_c = celda.get('asignaciones') or []
                    if asigs_c:
                        bloques_txt = []
                        hay_fusion = False
                        for a in asigs_c:
                            ip = info_por_asig[a.pk]
                            cur = ip['curso_local']
                            linea_fus = f"\n★ {ip['fusion_con_texto']}" if ip['es_fusionado'] else ''
                            if ip['es_fusionado']:
                                hay_fusion = True
                            malla_s = f" | {cur.tipo_malla}" if cur.tipo_malla else ''
                            bloques_txt.append(
                                f"{cur.nombre} ({cur.codigo}){malla_s}\n"
                                f"Prof: {a.profesor.nombres}\n"
                                f"Grp: {a.grupo or '-'} | Aula: {a.espacio_display}{linea_fus}"
                            )
                        txt_final = '\n---\n'.join(bloques_txt)
                        cell.value = txt_final
                        cell.font = est['info']
                        cell.alignment = est['center']
                        if hay_fusion:
                            cell.fill = fusion_fill
                        elif any(a.espacio_es_laboratorio for a in asigs_c):
                            cell.fill = est['lab_fill']
                        else:
                            cell.fill = clase_fill

                        span = celda.get('rowspan', 1)
                        if span > 1:
                            ws.merge_cells(start_row=row, start_column=d_idx, end_row=row + span - 1, end_column=d_idx)
                            for mr in range(row, row + span):
                                ws.cell(row=mr, column=d_idx).border = est['border']
                        else:
                            max_lines = max(max_lines, txt_final.count('\n') + 1)
                ws.row_dimensions[row].height = max(30, min(80, max_lines * 13))

        # Tabla detallada del semestre debajo de la matriz
        row += 2
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=total_cols)
        ct = ws.cell(row=row, column=1, value=f'DETALLE DE CURSOS — {programa.nombre.upper()} · SEMESTRE {sem}')
        ct.font = est['info_bold']
        ct.fill = sec_fill
        ct.alignment = est['left']
        ws.row_dimensions[row].height = 20

        det_headers = ['Código', 'Curso', 'Malla', 'Grupo', 'Profesor', 'Horario', 'Salón / Fusión']
        row += 1
        for col_i, title in enumerate(det_headers[:total_cols], 1):
            c = ws.cell(row=row, column=col_i, value=title)
            c.font = est['th_font']
            c.fill = est['sub_th_fill']
            c.alignment = est['center']
            c.border = est['border']
        ws.row_dimensions[row].height = 22

        asigs_ord = sorted(asigs_sem, key=lambda a: (DIA_ORDEN_IDX.get(a.dia_semana, 99), a.hora_inicio))
        for idx_a, a in enumerate(asigs_ord, 1):
            row += 1
            ip = info_por_asig[a.pk]
            cur = ip['curso_local']
            salon_fus = f"{a.espacio_display} | {ip['fusion_con_texto']}" if ip['es_fusionado'] else a.espacio_display
            vals_d = [
                cur.codigo,
                cur.nombre,
                cur.tipo_malla or '-',
                a.grupo or '-',
                a.profesor.nombres,
                a.horario_display(),
                salon_fus,
            ]
            for col_i, val in enumerate(vals_d[:total_cols], 1):
                c = ws.cell(row=row, column=col_i, value=val)
                c.font = est['info']
                c.border = est['border']
                c.alignment = est['center'] if col_i in (1, 4, 6) else est['left']
                if ip['es_fusionado']:
                    c.fill = fusion_fill
                elif idx_a % 2 == 0:
                    c.fill = est['alt_fill']

        ws.column_dimensions['A'].width = 18
        for col_i in range(2, total_cols + 1):
            ws.column_dimensions[get_column_letter(col_i)].width = 28
        ws.freeze_panes = f'B{header_row + 1}'
        ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True

    wb.save(buffer)
    buffer.seek(0)
    return buffer


def generar_excel_franjas_por_semestre(filas_franjas, filtros_texto='Todos los semestres', buffer=None):
    """
    Genera un archivo Excel consolidado por (Curso, Grupo, Periodo) filtrado por semestre
    para facilitar la creación de franjas horarias en el sistema institucional.
    Columnas principales: Código del Curso, Nombre del Curso, Grupo, Horario y Grupos Fusionados.
    """
    if buffer is None:
        buffer = io.BytesIO()

    est = _estilos_base()
    wb = Workbook()
    ws = wb.active
    ws.title = 'Franjas por Semestre'

    ws.merge_cells('A1:K1')
    ws['A1'] = 'UNIVERSIDAD SIMÓN BOLÍVAR — SEDE CÚCUTA'
    ws['A1'].font = est['titulo']
    ws['A1'].alignment = est['center']

    ws.merge_cells('A2:K2')
    ws['A2'] = 'DEPARTAMENTO DE CIENCIAS BÁSICAS SOCIALES Y HUMANAS — REPORTE DE CURSOS, GRUPOS, HORARIOS Y FUSIONES POR SEMESTRE'
    ws['A2'].font = est['subtitulo']
    ws['A2'].alignment = est['center']

    ws['A4'] = 'Filtros:'
    ws['A4'].font = est['info_bold']
    ws.merge_cells('B4:G4')
    ws['B4'] = filtros_texto
    ws['B4'].font = est['info']

    ws['H4'] = 'Fecha:'
    ws['H4'].font = est['info_bold']
    ws['I4'] = date.today().strftime('%d/%m/%Y')
    ws['I4'].font = est['info']

    ws['J4'] = 'Total cursos/grupos:'
    ws['J4'].font = est['info_bold']
    ws['K4'] = len(filas_franjas)
    ws['K4'].font = est['info_bold']
    ws['K4'].alignment = est['center']

    headers = [
        'Código del Curso',
        'Nombre del Curso',
        'Grupo',
        'Horario',
        'Grupos Fusionados',
        'Programa',
        'Semestre',
        'Tipo de Malla',
        'Profesor',
        'Aula / Laboratorio',
        'Periodo',
    ]
    header_row = 6
    for col, title in enumerate(headers, 1):
        cell = ws.cell(row=header_row, column=col, value=title)
        cell.font = est['th_font']
        cell.fill = est['th_fill'] if col <= 5 else est['sub_th_fill']
        cell.alignment = est['center']
        cell.border = est['border']
    ws.row_dimensions[header_row].height = 25

    row = header_row
    bold_font = Font(name='Calibri', size=10, bold=True)
    fusion_fill = PatternFill(start_color='F3E8FF', end_color='F3E8FF', fill_type='solid')
    fusion_font = Font(name='Calibri', size=10, bold=True, color='581C87')
    for idx, item in enumerate(filas_franjas, 1):
        row += 1
        es_fus = bool(item.get('es_fusionado'))
        vals = [
            item['codigo'],
            item['nombre'],
            item['grupo'],
            item['horario'],
            item.get('fusionados_texto', '-'),
            item['programa'],
            item['semestre'],
            item['tipo_malla'],
            item['profesor'],
            item['espacio'],
            item['periodo'],
        ]
        for col, val in enumerate(vals, 1):
            cell = ws.cell(row=row, column=col, value=val)
            cell.border = est['border']
            cell.alignment = est['center'] if col in (1, 3, 7, 11) else est['left']
            if es_fus:
                cell.fill = fusion_fill
                cell.font = fusion_font if col in (1, 3, 5) else est['info']
            else:
                cell.font = bold_font if col in (1, 3) else est['info']
                if idx % 2 == 0:
                    cell.fill = est['alt_fill']
        lineas = max(1, str(item['horario']).count('\n') + 1, 2 if es_fus else 1)
        ws.row_dimensions[row].height = max(20, min(65, lineas * 16))

    if not filas_franjas:
        row += 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=11)
        c_empty = ws.cell(row=row, column=1, value='No hay cursos asignados para los filtros seleccionados.')
        c_empty.font = est['info']
        c_empty.alignment = est['center']

    col_widths = [18, 34, 11, 44, 44, 28, 11, 22, 26, 24, 12]
    for i, width in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width

    ws.freeze_panes = 'A7'
    ws.auto_filter.ref = f"A6:K{max(6, row)}"
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    wb.save(buffer)
    buffer.seek(0)
    return buffer
