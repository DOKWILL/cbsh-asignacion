"""
Generador de reportes PDF institucionales con ReportLab.

Genera:
1. Reporte General de Asignaciones Académicas (horizontal)
2. Horario Semanal Individual por Profesor (horizontal)
"""
import io
import os
from datetime import date
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch, cm
from xml.sax.saxutils import escape as xml_escape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, PageBreak
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from django.conf import settings

from apps.asignaciones.views import DIAS_SEMANA_ORDEN, calcular_horas_asignaciones, construir_matriz_horario

DIA_ORDEN_IDX = {k: i for i, (k, _) in enumerate(DIAS_SEMANA_ORDEN)}


def _encabezado_institucional(elements, styles, subtitulo_doc):
    logo_path = os.path.join(settings.BASE_DIR, 'static', 'img', 'escudo_unisimon.png')
    if os.path.exists(logo_path):
        logo = Image(logo_path, width=0.95 * inch, height=0.95 * inch)
        logo.hAlign = 'CENTER'
        elements.append(logo)
        elements.append(Spacer(1, 4))

    title_style = ParagraphStyle(
        'UniTitle', parent=styles['Heading1'], fontSize=15,
        textColor=colors.HexColor('#09843B'), alignment=TA_CENTER, spaceAfter=2
    )
    subtitle_style = ParagraphStyle(
        'UniSubtitle', parent=styles['Heading2'], fontSize=11,
        textColor=colors.HexColor('#23987E'), alignment=TA_CENTER, spaceAfter=4
    )
    doc_style = ParagraphStyle(
        'DocSubtitle', parent=styles['Normal'], fontSize=9.5,
        textColor=colors.HexColor('#555555'), alignment=TA_CENTER, spaceAfter=10
    )

    elements.append(Paragraph('UNIVERSIDAD SIMÓN BOLÍVAR', title_style))
    elements.append(Paragraph('Departamento de Ciencias Básicas Sociales y Humanas', subtitle_style))
    elements.append(Paragraph(subtitulo_doc, doc_style))


def _pie_pagina(elements, styles):
    elements.append(Spacer(1, 16))
    elements.append(Paragraph(
        f'Universidad Simón Bolívar — Departamento de Ciencias Básicas Sociales y Humanas — Generado el {date.today().strftime("%d/%m/%Y")}',
        ParagraphStyle('Footer', parent=styles['Normal'], fontSize=7.5,
                       alignment=TA_CENTER, textColor=colors.HexColor('#888888'))
    ))


def generar_pdf_general(asignaciones, filtros_texto='Todas las asignaciones activas', buffer=None):
    """Genera el reporte general de todas las asignaciones en PDF."""
    if buffer is None:
        buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        rightMargin=0.9 * cm,
        leftMargin=0.9 * cm,
        topMargin=0.8 * cm,
        bottomMargin=0.8 * cm,
    )
    styles = getSampleStyleSheet()
    elements = []

    _encabezado_institucional(elements, styles, 'Reporte General de Asignaciones Académicas y Espacios Físicos')

    info_style = ParagraphStyle('Info', parent=styles['Normal'], fontSize=8.5, spaceAfter=2)
    cell_style = ParagraphStyle('Cell', parent=styles['Normal'], fontSize=7.2, leading=9, alignment=TA_LEFT)
    cell_center = ParagraphStyle('CellC', parent=styles['Normal'], fontSize=7.2, leading=9, alignment=TA_CENTER)

    info_table = Table([
        [
            Paragraph(f'<b>Filtros:</b> {filtros_texto}', info_style),
            Paragraph(f'<b>Total asignaciones:</b> {len(asignaciones)} &nbsp;|&nbsp; <b>Fecha:</b> {date.today().strftime("%d/%m/%Y")}', info_style),
        ]
    ], colWidths=[doc.width * 0.65, doc.width * 0.35])
    info_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    elements.append(info_table)

    asignaciones_ord = sorted(
        asignaciones,
        key=lambda a: (a.periodo, DIA_ORDEN_IDX.get(a.dia_semana, 99), a.hora_inicio, a.profesor.nombres)
    )

    headers = [
        '#', 'Periodo', 'Código', 'Curso', 'Grp', 'Coordinación',
        'Profesor', 'Espacio (Sede)', 'Día', 'Horario', 'Jornada y Particularidad'
    ]
    table_data = [headers]

    for idx, a in enumerate(asignaciones_ord, 1):
        horario_str = f"{a.hora_inicio.strftime('%H:%M')}-{a.hora_fin.strftime('%H:%M')}<br/>({a.duracion_display()})"
        espacio_str = (
                f"<b>[{a.espacio.get_tipo_display()}]</b> {a.espacio.nombre}<br/><i>{a.espacio.sede.nombre}</i>"
                if a.espacio else "<b>[Por asignar]</b>"
            )
        jornada_str = f"<b>{a.jornada_nombre}</b><br/>{a.jornada_particularidad}"
        curso_meta = []
        if a.materia.programa:
            curso_meta.append(a.materia.programa.nombre)
        if a.materia.tipo_malla:
            curso_meta.append(a.materia.tipo_malla)
        curso_meta.append(f"Sem. {a.materia.semestre}")
        curso_str = f"<b>{a.materia.nombre}</b><br/><i>{' · '.join(curso_meta)}</i>"
        table_data.append([
            str(idx),
            a.periodo,
            a.materia.codigo,
            Paragraph(curso_str, cell_style),
            a.grupo or '-',
            Paragraph(a.get_area_coordinacion_display(), cell_center),
            Paragraph(a.profesor.nombres, cell_style),
            Paragraph(espacio_str, cell_style),
            a.get_dia_semana_display(),
            Paragraph(horario_str, cell_center),
            Paragraph(jornada_str, cell_style),
        ])

    if not asignaciones_ord:
        table_data.append(['', 'Sin asignaciones para los filtros seleccionados.', '', '', '', '', '', '', '', '', ''])

    col_widths = [
        0.28*inch, 0.54*inch, 0.62*inch, 1.35*inch, 0.38*inch, 0.85*inch,
        1.25*inch, 1.45*inch, 0.62*inch, 0.78*inch, 2.25*inch
    ]
    tabla = Table(table_data, colWidths=col_widths, repeatRows=1)
    tabla.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#09843B')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 7.0),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 7.0),
        ('ALIGN', (0, 1), (2, -1), 'CENTER'),
        ('ALIGN', (4, 1), (4, -1), 'CENTER'),
        ('ALIGN', (8, 1), (9, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cccccc')),
        ('LINEBELOW', (0, 0), (-1, 0), 1.2, colors.HexColor('#065C28')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f4f8f6')]),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
    ]))
    elements.append(tabla)
    elements.append(Spacer(1, 10))

    # Resumen estadístico
    profs_unicos = len({a.profesor_id for a in asignaciones_ord})
    esp_unicos = len({a.espacio_id for a in asignaciones_ord if a.espacio_id})
    labs_cnt = sum(1 for a in asignaciones_ord if a.espacio_es_laboratorio)
    aulas_cnt = sum(1 for a in asignaciones_ord if a.espacio and not a.espacio_es_laboratorio)

    resumen = Table([
        ['Total Asignaciones:', str(len(asignaciones_ord)), 'Profesores asignados:', str(profs_unicos)],
        ['Bloques en Aulas:', str(aulas_cnt), 'Bloques en Laboratorios:', str(labs_cnt)],
        ['Espacios utilizados:', str(esp_unicos), '', ''],
    ], colWidths=[1.8*inch, 1.2*inch, 1.8*inch, 1.2*inch])
    resumen.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
        ('FONTNAME', (2, 0), (2, -1), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8.5),
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f0f4f8')),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#09843B')),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#dddddd')),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
    ]))
    elements.append(resumen)

    _pie_pagina(elements, styles)
    doc.build(elements)
    buffer.seek(0)
    return buffer


def generar_pdf_horario_profesor(profesor, asignaciones, periodo_texto='Todos los periodos', buffer=None):
    """Genera el horario semanal de un profesor en PDF."""
    if buffer is None:
        buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        rightMargin=1.0 * cm,
        leftMargin=1.0 * cm,
        topMargin=0.8 * cm,
        bottomMargin=0.8 * cm,
    )
    styles = getSampleStyleSheet()
    elements = []

    _encabezado_institucional(elements, styles, 'Horario Semanal del Profesor')

    matriz = construir_matriz_horario(asignaciones)
    dias_cols = matriz['dias_columnas']
    num_dias = len(dias_cols)

    info_style = ParagraphStyle('Info', parent=styles['Normal'], fontSize=8.5, spaceAfter=2)
    cell_style = ParagraphStyle('CellM', parent=styles['Normal'], fontSize=6.4, leading=7.8, alignment=TA_CENTER)
    hora_style = ParagraphStyle('HoraM', parent=styles['Normal'], fontSize=6.6, leading=8, alignment=TA_CENTER)

    horas_str = f"{matriz['total_horas_acad_txt']}h"

    info_table = Table([
        [
            Paragraph(f'<b>Profesor:</b> {profesor.nombres}', info_style),
            Paragraph(f'<b>Documento:</b> {profesor.documento_completo}', info_style),
        ],
        [
            Paragraph(f'<b>Área:</b> {profesor.get_area_display()}', info_style),
            Paragraph(f'<b>Vinculación:</b> {profesor.get_tipo_vinculacion_display()} &nbsp;|&nbsp; <b>Formación:</b> {profesor.get_nivel_formacion_display()}', info_style),
        ],
        [
            Paragraph(f'<b>Categoría 894-833:</b> {profesor.get_categoria_894_833_display()} &nbsp;|&nbsp; <b>Correo:</b> {profesor.correo or "-"}', info_style),
            Paragraph(f'<b>Periodo:</b> {periodo_texto} &nbsp;|&nbsp; <b>Carga semanal:</b> {horas_str} ({len(asignaciones)} bloque(s))', info_style),
        ],
    ], colWidths=[doc.width / 2] * 2)
    info_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f4f8f6')),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#09843B')),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
    ]))
    elements.append(info_table)
    elements.append(Spacer(1, 6))

    # Matriz Días (horizontal) x Horas (vertical)
    headers = ['HORA'] + [
        f"{d['nombre'].upper()}\n({d['horas_texto']})" if d['tiene_clases'] else d['nombre'].upper()
        for d in dias_cols
    ]
    table_data = [headers]
    style_cmds = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#09843B')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 7.2),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cccccc')),
        ('TOPPADDING', (0, 0), (-1, -1), 2.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
    ]

    cur_row = 0
    for seccion in matriz['secciones']:
        cur_row += 1
        table_data.append([seccion['titulo']] + [''] * num_dias)
        style_cmds.append(('SPAN', (0, cur_row), (num_dias, cur_row)))
        style_cmds.append(('BACKGROUND', (0, cur_row), (num_dias, cur_row), colors.HexColor('#e8f5e9')))
        style_cmds.append(('TEXTCOLOR', (0, cur_row), (num_dias, cur_row), colors.HexColor('#065C28')))
        style_cmds.append(('FONTNAME', (0, cur_row), (num_dias, cur_row), 'Helvetica-Bold'))
        style_cmds.append(('FONTSIZE', (0, cur_row), (num_dias, cur_row), 6.8))
        style_cmds.append(('ALIGN', (0, cur_row), (num_dias, cur_row), 'LEFT'))

        for fila in seccion['filas']:
            cur_row += 1
            row_vals = [Paragraph(f"<b>{fila['etiqueta']}</b>", hora_style)]
            style_cmds.append(('BACKGROUND', (0, cur_row), (0, cur_row), colors.HexColor('#f8faf9')))

            for d_idx, celda in enumerate(fila['celdas'], start=1):
                if celda.get('skip'):
                    row_vals.append('')
                    continue
                asigs = celda.get('asignaciones') or []
                if asigs:
                    partes = []
                    for a in asigs:
                        prog_txt = f"{a.materia.programa.nombre} (S{a.materia.semestre})" if a.materia.programa else f"Sem {a.materia.semestre}"
                        partes.append(
                            f"<b>{a.materia.nombre}</b> ({a.materia.codigo})<br/>"
                            f"<i>{prog_txt}</i><br/>"
                            f"Grp: {a.grupo or '-'} | {a.espacio_display}"
                        )
                    row_vals.append(Paragraph('<br/>---<br/>'.join(partes), cell_style))
                    bg = colors.HexColor('#fff8e1') if any(a.espacio_es_laboratorio for a in asigs) else colors.HexColor('#f0fdf4')
                    span = celda.get('rowspan', 1)
                    if span > 1:
                        style_cmds.append(('SPAN', (d_idx, cur_row), (d_idx, cur_row + span - 1)))
                        style_cmds.append(('BACKGROUND', (d_idx, cur_row), (d_idx, cur_row + span - 1), bg))
                    else:
                        style_cmds.append(('BACKGROUND', (d_idx, cur_row), (d_idx, cur_row), bg))
                else:
                    row_vals.append('')

            table_data.append(row_vals)

    hora_col_w = 1.05 * inch
    dia_col_w = (doc.width - hora_col_w) / num_dias
    col_widths = [hora_col_w] + [dia_col_w] * num_dias

    tabla = Table(table_data, colWidths=col_widths, repeatRows=1)
    tabla.setStyle(TableStyle(style_cmds))
    elements.append(tabla)

    _pie_pagina(elements, styles)
    doc.build(elements)
    buffer.seek(0)
    return buffer


def generar_pdf_consolidado_profesores(profesores_info, filtros_texto='Todos los profesores', buffer=None):
    """Genera el Consolidado General de Profesores en PDF horizontal."""
    if buffer is None:
        buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        rightMargin=0.8 * cm,
        leftMargin=0.8 * cm,
        topMargin=0.8 * cm,
        bottomMargin=0.8 * cm,
    )
    styles = getSampleStyleSheet()
    elements = []

    _encabezado_institucional(elements, styles, 'Consolidado General de Profesores')

    info_style = ParagraphStyle('InfoP', parent=styles['Normal'], fontSize=8.5, spaceAfter=2)
    cell_style = ParagraphStyle('CellP', parent=styles['Normal'], fontSize=6.8, leading=8.5, alignment=TA_LEFT)
    cell_center = ParagraphStyle('CellPC', parent=styles['Normal'], fontSize=6.8, leading=8.5, alignment=TA_CENTER)

    info_table = Table([
        [
            Paragraph(f'<b>Filtros:</b> {filtros_texto}', info_style),
            Paragraph(f'<b>Total profesores:</b> {len(profesores_info)} &nbsp;|&nbsp; <b>Fecha:</b> {date.today().strftime("%d/%m/%Y")}', info_style),
        ]
    ], colWidths=[doc.width * 0.65, doc.width * 0.35])
    info_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    elements.append(info_table)

    headers = [
        '#', 'Nombres y Apellidos', 'Documento', 'Área / Especialidad',
        'Cumpleaños', 'Vinculación', 'Formación', 'Cat. 894-833',
        'Contacto', 'Carga Sem.', 'Estado'
    ]
    table_data = [headers]

    if not profesores_info:
        table_data.append(['', 'No hay profesores para los filtros seleccionados.', '', '', '', '', '', '', '', '', ''])
    else:
        for idx, item in enumerate(profesores_info, 1):
            p = item['profesor']
            h, m = item['horas'], item['minutos']
            horas_str = f"{h}h {m:02d}m" if m else f"{h}h"
            contacto = '<br/>'.join(v for v in [p.correo, p.telefono] if v) or '-'
            area_esp = p.get_area_display()
            if p.especialidad:
                area_esp += f"<br/><i>{p.especialidad}</i>"
            cump_str = p.fecha_cumpleanos.strftime('%d/%m/%Y') if p.fecha_cumpleanos else '-'
            table_data.append([
                str(idx),
                Paragraph(f"<b>{p.nombres}</b>", cell_style),
                Paragraph(p.documento_completo, cell_center),
                Paragraph(area_esp, cell_style),
                Paragraph(cump_str, cell_center),
                Paragraph(p.get_tipo_vinculacion_display(), cell_center),
                Paragraph(p.get_nivel_formacion_display(), cell_center),
                Paragraph(p.get_categoria_894_833_display(), cell_center),
                Paragraph(contacto, cell_style),
                Paragraph(f"{horas_str}<br/>({item['bloques']} blq)", cell_center),
                'Activo' if p.activo else 'Inactivo',
            ])

    col_widths = [
        0.26*inch, 1.45*inch, 0.85*inch, 1.65*inch,
        0.72*inch, 0.72*inch, 0.90*inch, 0.76*inch,
        1.58*inch, 0.68*inch, 0.53*inch
    ]
    tabla = Table(table_data, colWidths=col_widths, repeatRows=1)
    tabla.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#09843B')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 7.0),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 6.8),
        ('ALIGN', (0, 1), (0, -1), 'CENTER'),
        ('ALIGN', (9, 1), (9, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cccccc')),
        ('LINEBELOW', (0, 0), (-1, 0), 1.2, colors.HexColor('#065C28')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f4f8f6')]),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
    ]))
    elements.append(tabla)

    _pie_pagina(elements, styles)
    doc.build(elements)
    buffer.seek(0)
    return buffer


def generar_pdf_horario_programa(programa, asignaciones, periodo_texto='Todos los periodos', buffer=None):
    """
    Genera el horario semanal de un Programa Académico en PDF horizontal,
    separando cada semestre en su propia página y destacando los cursos fusionados.
    """
    from collections import defaultdict

    if buffer is None:
        buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        rightMargin=0.9 * cm,
        leftMargin=0.9 * cm,
        topMargin=0.8 * cm,
        bottomMargin=0.8 * cm,
    )
    styles = getSampleStyleSheet()
    elements = []

    info_style = ParagraphStyle('InfoP', parent=styles['Normal'], fontSize=8.3, spaceAfter=2)
    cell_style = ParagraphStyle('CellP', parent=styles['Normal'], fontSize=6.2, leading=7.5, alignment=TA_CENTER)
    hora_style = ParagraphStyle('HoraP', parent=styles['Normal'], fontSize=6.4, leading=7.8, alignment=TA_CENTER)

    por_semestre = defaultdict(list)
    info_por_asig = {}
    for a in asignaciones:
        ip = a.info_para_programa(programa.pk)
        info_por_asig[a.pk] = ip
        sem = ip['curso_local'].semestre or 1
        por_semestre[sem].append(a)

    semestres_orden = sorted(por_semestre.keys())

    if not semestres_orden:
        _encabezado_institucional(elements, styles, f'Horario por Programa — {programa.nombre}')
        elements.append(Spacer(1, 14))
        elements.append(Paragraph(
            f'No hay bloques de horario registrados para <b>{xml_escape(programa.nombre)}</b> ({xml_escape(periodo_texto)}).',
            info_style,
        ))
        _pie_pagina(elements, styles)
        doc.build(elements)
        buffer.seek(0)
        return buffer

    for idx_sem, sem in enumerate(semestres_orden):
        if idx_sem > 0:
            elements.append(PageBreak())

        asigs_sem = por_semestre[sem]
        matriz = construir_matriz_horario(asigs_sem)
        dias_cols = matriz['dias_columnas']
        num_dias = len(dias_cols)
        fus_sem = sum(1 for a in asigs_sem if info_por_asig[a.pk]['es_fusionado'])

        _encabezado_institucional(elements, styles, f'Horario por Programa — {programa.nombre} · Semestre {sem}')

        info_table = Table([
            [
                Paragraph(f'<b>Programa:</b> {xml_escape(programa.nombre)} ({xml_escape(programa.codigo)})', info_style),
                Paragraph(f'<b>Semestre:</b> {sem} &nbsp;|&nbsp; <b>Periodo:</b> {xml_escape(periodo_texto)}', info_style),
            ],
            [
                Paragraph(f'<b>Bloques asignados:</b> {len(asigs_sem)} &nbsp;|&nbsp; <b>Cursos fusionados:</b> {fus_sem}', info_style),
                Paragraph(f'<b>Total horas clase:</b> {matriz["total_horas_acad_txt"]}h', info_style),
            ],
        ], colWidths=[doc.width * 0.58, doc.width * 0.42])
        info_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f4f8f6')),
            ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#09843B')),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ]))
        elements.append(info_table)
        elements.append(Spacer(1, 5))

        headers = ['HORA'] + [
            f"{d['nombre'].upper()}\n({d['horas_texto']})" if d['tiene_clases'] else d['nombre'].upper()
            for d in dias_cols
        ]
        table_data = [headers]
        style_cmds = [
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#09843B')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 7.0),
            ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cccccc')),
            ('TOPPADDING', (0, 0), (-1, -1), 2.5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ]

        cur_row = 0
        for seccion in matriz['secciones']:
            cur_row += 1
            table_data.append([seccion['titulo']] + [''] * num_dias)
            style_cmds.append(('SPAN', (0, cur_row), (num_dias, cur_row)))
            style_cmds.append(('BACKGROUND', (0, cur_row), (num_dias, cur_row), colors.HexColor('#e8f5e9')))
            style_cmds.append(('TEXTCOLOR', (0, cur_row), (num_dias, cur_row), colors.HexColor('#065C28')))
            style_cmds.append(('FONTNAME', (0, cur_row), (num_dias, cur_row), 'Helvetica-Bold'))
            style_cmds.append(('FONTSIZE', (0, cur_row), (num_dias, cur_row), 6.6))
            style_cmds.append(('ALIGN', (0, cur_row), (num_dias, cur_row), 'LEFT'))

            for fila in seccion['filas']:
                cur_row += 1
                row_vals = [Paragraph(f"<b>{xml_escape(fila['etiqueta'])}</b>", hora_style)]
                style_cmds.append(('BACKGROUND', (0, cur_row), (0, cur_row), colors.HexColor('#f8faf9')))

                for d_idx, celda in enumerate(fila['celdas'], start=1):
                    if celda.get('skip'):
                        row_vals.append('')
                        continue
                    asigs_c = celda.get('asignaciones') or []
                    if asigs_c:
                        partes = []
                        hay_fusion = False
                        for a in asigs_c:
                            ip = info_por_asig[a.pk]
                            cur = ip['curso_local']
                            fus_html = ''
                            if ip['es_fusionado']:
                                hay_fusion = True
                                fus_html = f"<br/><font color='#6d28d9'><b>{xml_escape(ip['fusion_con_texto'])}</b></font>"
                            partes.append(
                                f"<b>{xml_escape(cur.nombre)}</b> ({xml_escape(cur.codigo)})<br/>"
                                f"<i>{xml_escape(a.profesor.nombres)}</i><br/>"
                                f"Grp: {xml_escape(a.grupo or '-')} | {xml_escape(a.espacio_display)}{fus_html}"
                            )
                        row_vals.append(Paragraph('<br/>---<br/>'.join(partes), cell_style))
                        if hay_fusion:
                            bg = colors.HexColor('#f3e8ff')
                        elif any(a.espacio_es_laboratorio for a in asigs_c):
                            bg = colors.HexColor('#fff8e1')
                        else:
                            bg = colors.HexColor('#f0fdf4')
                        span = celda.get('rowspan', 1)
                        if span > 1:
                            style_cmds.append(('SPAN', (d_idx, cur_row), (d_idx, cur_row + span - 1)))
                            style_cmds.append(('BACKGROUND', (d_idx, cur_row), (d_idx, cur_row + span - 1), bg))
                        else:
                            style_cmds.append(('BACKGROUND', (d_idx, cur_row), (d_idx, cur_row), bg))
                    else:
                        row_vals.append('')

                table_data.append(row_vals)

        hora_col_w = 1.0 * inch
        dia_col_w = (doc.width - hora_col_w) / num_dias
        col_widths = [hora_col_w] + [dia_col_w] * num_dias

        tabla = Table(table_data, colWidths=col_widths, repeatRows=1)
        tabla.setStyle(TableStyle(style_cmds))
        elements.append(tabla)
        _pie_pagina(elements, styles)

    doc.build(elements)
    buffer.seek(0)
    return buffer
