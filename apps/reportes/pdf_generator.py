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
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from django.conf import settings

from apps.asignaciones.views import DIAS_SEMANA_ORDEN, calcular_horas_asignaciones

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
    elements.append(Paragraph('CBSH', subtitle_style))
    elements.append(Paragraph(subtitulo_doc, doc_style))


def _pie_pagina(elements, styles):
    elements.append(Spacer(1, 16))
    elements.append(Paragraph(
        f'Universidad Simón Bolívar — Sistema de Asignación Académica (CBSH) — Generado el {date.today().strftime("%d/%m/%Y")}',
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

    _encabezado_institucional(elements, styles, 'Horario Semanal Docente')

    info_style = ParagraphStyle('Info', parent=styles['Normal'], fontSize=9, spaceAfter=2)
    cell_style = ParagraphStyle('Cell', parent=styles['Normal'], fontSize=8, leading=10, alignment=TA_LEFT)
    cell_center = ParagraphStyle('CellC', parent=styles['Normal'], fontSize=8, leading=10, alignment=TA_CENTER)

    horas_tot, min_tot, _ = calcular_horas_asignaciones(asignaciones)
    horas_str = f"{horas_tot}h {min_tot:02d}min" if min_tot else f"{horas_tot}h"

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
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
    ]))
    elements.append(info_table)
    elements.append(Spacer(1, 10))

    asignaciones_ord = sorted(
        asignaciones,
        key=lambda a: (DIA_ORDEN_IDX.get(a.dia_semana, 99), a.hora_inicio)
    )

    headers = ['Día', 'Horario', 'Jornada y Particularidad', 'Código', 'Curso', 'Grp', 'Coordinación', 'Espacio Físico (Sede)']
    table_data = [headers]

    if not asignaciones_ord:
        table_data.append(['Sin clases programadas para este periodo.', '', '', '', '', '', '', ''])
    else:
        for a in asignaciones_ord:
            horario_str = f"{a.hora_inicio.strftime('%H:%M')} - {a.hora_fin.strftime('%H:%M')}<br/>({a.duracion_display()})"
            jornada_str = f"<b>{a.jornada_nombre}</b><br/>{a.jornada_particularidad}"
            espacio_str = (
                f"<b>[{a.espacio.get_tipo_display()}]</b> {a.espacio.nombre}<br/><i>{a.espacio.sede.nombre}</i>"
                if a.espacio else "<b>[Por asignar]</b>"
            )
            curso_meta = []
            if a.materia.programa:
                curso_meta.append(a.materia.programa.nombre)
            if a.materia.tipo_malla:
                curso_meta.append(a.materia.tipo_malla)
            curso_meta.append(f"Sem. {a.materia.semestre}")
            curso_str = f"<b>{a.materia.nombre}</b><br/><i>{' · '.join(curso_meta)}</i>"
            table_data.append([
                a.get_dia_semana_display(),
                Paragraph(horario_str, cell_center),
                Paragraph(jornada_str, cell_style),
                a.materia.codigo,
                Paragraph(curso_str, cell_style),
                a.grupo or '-',
                Paragraph(a.get_area_coordinacion_display(), cell_center),
                Paragraph(espacio_str, cell_style),
            ])

    col_widths = [
        0.75*inch, 0.95*inch, 2.30*inch, 0.72*inch, 1.65*inch,
        0.45*inch, 1.05*inch, 2.15*inch
    ]
    tabla = Table(table_data, colWidths=col_widths, repeatRows=1)
    tabla.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#09843B')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 7.8),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 7.6),
        ('ALIGN', (0, 1), (1, -1), 'CENTER'),
        ('ALIGN', (3, 1), (3, -1), 'CENTER'),
        ('ALIGN', (5, 1), (5, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cccccc')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f4f8f6')]),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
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
        '#', 'Nombres y Apellidos', 'Documento', 'Área',
        'Vinculación', 'Formación', 'Cat. 894-833',
        'Contacto', 'Carga Sem.', 'Estado'
    ]
    table_data = [headers]

    if not profesores_info:
        table_data.append(['', 'No hay profesores para los filtros seleccionados.', '', '', '', '', '', '', '', ''])
    else:
        for idx, item in enumerate(profesores_info, 1):
            p = item['profesor']
            h, m = item['horas'], item['minutos']
            horas_str = f"{h}h {m:02d}m" if m else f"{h}h"
            contacto = '<br/>'.join(v for v in [p.correo, p.telefono] if v) or '-'
            table_data.append([
                str(idx),
                Paragraph(f"<b>{p.nombres}</b>", cell_style),
                Paragraph(p.documento_completo, cell_center),
                Paragraph(p.get_area_display(), cell_style),
                Paragraph(p.get_tipo_vinculacion_display(), cell_center),
                Paragraph(p.get_nivel_formacion_display(), cell_center),
                Paragraph(p.get_categoria_894_833_display(), cell_center),
                Paragraph(contacto, cell_style),
                Paragraph(f"{horas_str}<br/>({item['bloques']} blq)", cell_center),
                'Activo' if p.activo else 'Inactivo',
            ])

    col_widths = [
        0.28*inch, 1.55*inch, 0.90*inch, 1.85*inch,
        0.75*inch, 0.95*inch, 0.80*inch,
        1.75*inch, 0.72*inch, 0.55*inch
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
