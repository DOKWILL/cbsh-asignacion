"""Generador de reportes PDF de Funciones Adicionales (General e Individual)."""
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


def _encabezado(elements, styles, subtitulo_doc):
    logo_path = os.path.join(settings.BASE_DIR, 'static', 'img', 'escudo_unisimon.png')
    if os.path.exists(logo_path):
        logo = Image(logo_path, width=0.85 * inch, height=0.85 * inch)
        logo.hAlign = 'CENTER'
        elements.append(logo)
        elements.append(Spacer(1, 4))

    elements.append(Paragraph('UNIVERSIDAD SIMÓN BOLÍVAR', ParagraphStyle(
        'UniT', parent=styles['Heading1'], fontSize=14,
        textColor=colors.HexColor('#09843B'), alignment=TA_CENTER, spaceAfter=2
    )))
    elements.append(Paragraph('CBSH — FUNCIONES ADICIONALES', ParagraphStyle(
        'UniS', parent=styles['Heading2'], fontSize=11,
        textColor=colors.HexColor('#23987E'), alignment=TA_CENTER, spaceAfter=3
    )))
    elements.append(Paragraph(subtitulo_doc, ParagraphStyle(
        'DocS', parent=styles['Normal'], fontSize=9,
        textColor=colors.HexColor('#555555'), alignment=TA_CENTER, spaceAfter=8
    )))


def _pie(elements, styles):
    elements.append(Spacer(1, 14))
    elements.append(Paragraph(
        f'Universidad Simón Bolívar — Ing. Wilson Castellanos — CBSH — Generado el {date.today().strftime("%d/%m/%Y")}',
        ParagraphStyle('Ft', parent=styles['Normal'], fontSize=7.5,
                       alignment=TA_CENTER, textColor=colors.HexColor('#888888'))
    ))


def generar_pdf_funciones_general(resumen, totales, periodo_texto, filtros_texto, buffer=None):
    """Genera el reporte general de Funciones Adicionales de todos los profesores en PDF."""
    if buffer is None:
        buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(letter),
        rightMargin=0.7 * cm, leftMargin=0.7 * cm, topMargin=0.7 * cm, bottomMargin=0.7 * cm,
    )
    styles = getSampleStyleSheet()
    elements = []

    _encabezado(elements, styles, f'Reporte General de Funciones Adicionales y Carga Docente ({periodo_texto})')

    info_st = ParagraphStyle('In', parent=styles['Normal'], fontSize=8.5, spaceAfter=2)
    cell_l = ParagraphStyle('CL', parent=styles['Normal'], fontSize=6.6, leading=8.2, alignment=TA_LEFT)
    cell_c = ParagraphStyle('CC', parent=styles['Normal'], fontSize=6.6, leading=8.2, alignment=TA_CENTER)

    elements.append(Table([
        [
            Paragraph(f'<b>Filtros:</b> {filtros_texto}', info_st),
            Paragraph(f'<b>Profesores:</b> {totales["total_profesores"]} &nbsp;|&nbsp; <b>Fecha:</b> {date.today().strftime("%d/%m/%Y")}', info_st),
        ]
    ], colWidths=[doc.width * 0.65, doc.width * 0.35]))
    elements.append(Spacer(1, 6))

    headers = [
        '#', 'Profesor', 'Curso (Cód. / Sem. / Créd.)', 'Programa / Malla / Grp',
        'Horario y Franja', 'Est.\nProy.', 'H. Aula', 'H. Otras', 'Total H.', 'Descripción Otras Actividades'
    ]
    data = [headers]

    for idx, info in enumerate(resumen, 1):
        p = info['profesor']
        if not info['cursos']:
            data.append([
                str(idx),
                Paragraph(f"<b>{p.nombres}</b>", cell_l),
                Paragraph('<i>Sin cursos asignados</i>', cell_l),
                '-',
                '-',
                '0',
                f"{info['horas_clase']}",
                f"{info['horas_otras']}",
                f"{info['total_horas']}",
                Paragraph(info['descripcion_actividad'] or '-', cell_l),
            ])
        else:
            cursos_txt = '<br/>'.join(
                f"<b>{c['codigo']}</b> {c['nombre']} (S{c['semestre']}, {c['creditos']}cr)"
                for c in info['cursos']
            )
            prog_txt = '<br/>'.join(
                f"{c['programa']} | {c['malla']} | {c['grupo']}"
                for c in info['cursos']
            )
            hor_txt = '<br/>'.join(
                f"{c['horario']} <i>[{c['franja']}]</i>"
                for c in info['cursos']
            )
            data.append([
                str(idx),
                Paragraph(f"<b>{p.nombres}</b><br/><i>{p.get_tipo_vinculacion_display()}</i>", cell_l),
                Paragraph(cursos_txt, cell_l),
                Paragraph(prog_txt, cell_l),
                Paragraph(hor_txt, cell_l),
                str(info['total_estudiantes']),
                f"{info['horas_clase']}",
                f"{info['horas_otras']}",
                f"{info['total_horas']}",
                Paragraph(info['descripcion_actividad'] or '-', cell_l),
            ])

    # Fila de totales al final de la tabla
    data.append([
        '',
        Paragraph('<b>TOTAL GENERAL</b>', cell_c),
        Paragraph(f"<b>{totales['total_cursos']} curso(s) asignado(s)</b>", cell_l),
        '',
        '',
        Paragraph(f"<b>{totales['total_estudiantes']}</b>", cell_c),
        Paragraph(f"<b>{totales['horas_aula']}</b>", cell_c),
        Paragraph(f"<b>{totales['horas_otras']}</b>", cell_c),
        Paragraph(f"<b>{totales['total_horas']}</b>", cell_c),
        Paragraph(f"<b>Total Horas Aula: {totales['horas_aula']}h | Otras Act.: {totales['horas_otras']}h</b>", cell_l),
    ])

    col_widths = [
        0.25*inch, 1.30*inch, 1.80*inch, 1.65*inch, 1.50*inch,
        0.48*inch, 0.55*inch, 0.58*inch, 0.58*inch, 1.75*inch
    ]
    tabla = Table(data, colWidths=col_widths, repeatRows=1)
    tabla.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#09843B')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 6.8),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('FONTNAME', (0, 1), (-1, -2), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -2), 6.6),
        ('ALIGN', (0, 1), (0, -1), 'CENTER'),
        ('ALIGN', (5, 1), (8, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cccccc')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, colors.HexColor('#f4f8f6')]),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#e8f5e9')),
        ('LINEABOVE', (0, -1), (-1, -1), 1.2, colors.HexColor('#09843B')),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
    ]))
    elements.append(tabla)

    _pie(elements, styles)
    doc.build(elements)
    buffer.seek(0)
    return buffer


def generar_pdf_funciones_profesor(info, buffer=None):
    """Genera el reporte individual de Funciones Adicionales de un profesor en PDF."""
    if buffer is None:
        buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(letter),
        rightMargin=0.9 * cm, leftMargin=0.9 * cm, topMargin=0.8 * cm, bottomMargin=0.8 * cm,
    )
    styles = getSampleStyleSheet()
    elements = []
    p = info['profesor']

    _encabezado(elements, styles, f"Reporte Individual de Funciones Adicionales — Periodo {info['periodo']}")

    info_st = ParagraphStyle('InP', parent=styles['Normal'], fontSize=8.5, spaceAfter=2)
    cell_l = ParagraphStyle('CLP', parent=styles['Normal'], fontSize=7.4, leading=9.2, alignment=TA_LEFT)
    cell_c = ParagraphStyle('CCP', parent=styles['Normal'], fontSize=7.4, leading=9.2, alignment=TA_CENTER)

    ficha = Table([
        [Paragraph(f'<b>Profesor:</b> {p.nombres}', info_st), Paragraph(f'<b>Documento:</b> {p.documento_completo}', info_st)],
        [Paragraph(f'<b>Área:</b> {p.get_area_display()}', info_st), Paragraph(f'<b>Vinculación:</b> {p.get_tipo_vinculacion_display()} | <b>Formación:</b> {p.get_nivel_formacion_display()}', info_st)],
        [Paragraph(f'<b>Categoría 894-833:</b> {p.get_categoria_894_833_display()}', info_st), Paragraph(f'<b>Periodo:</b> {info["periodo"]}', info_st)],
    ], colWidths=[doc.width / 2] * 2)
    ficha.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f4f8f6')),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#09843B')),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
    ]))
    elements.append(ficha)
    elements.append(Spacer(1, 8))

    headers = [
        'Código', 'Curso', 'Sem.', 'Créd.', 'Programa', 'Grp',
        'Malla', 'Horario', 'Franja Horaria', 'Est.\nProy.', 'Horas\nClase'
    ]
    data = [headers]
    if not info['cursos']:
        data.append(['', 'Sin cursos asignados en este periodo.', '', '', '', '', '', '', '', '0', '0.00'])
    else:
        for c in info['cursos']:
            data.append([
                c['codigo'],
                Paragraph(c['nombre'], cell_l),
                str(c['semestre']),
                str(c['creditos']),
                Paragraph(c['programa'], cell_l),
                c['grupo'],
                Paragraph(c['malla'], cell_l),
                Paragraph(c['horario'], cell_c),
                Paragraph(c['franja'], cell_c),
                str(c['estudiantes_proyectados']),
                f"{c['horas_curso']}",
            ])

    col_widths = [
        0.65*inch, 1.55*inch, 0.42*inch, 0.42*inch, 1.35*inch, 0.45*inch,
        1.25*inch, 1.15*inch, 1.25*inch, 0.60*inch, 0.65*inch
    ]
    tabla = Table(data, colWidths=col_widths, repeatRows=1)
    tabla.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#09843B')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 7.4),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 7.4),
        ('ALIGN', (0, 1), (0, -1), 'CENTER'),
        ('ALIGN', (2, 1), (3, -1), 'CENTER'),
        ('ALIGN', (5, 1), (5, -1), 'CENTER'),
        ('ALIGN', (9, 1), (10, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cccccc')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f4f8f6')]),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    elements.append(tabla)
    elements.append(Spacer(1, 10))

    resumen_tbl = Table([
        [Paragraph('<b>Total Horas Aula (Clase):</b>', info_st), f"{info['horas_clase']} h",
         Paragraph('<b>Horas Otras Actividades:</b>', info_st), f"{info['horas_otras']} h"],
        [Paragraph('<b>TOTAL HORAS SEMANALES (Máx. 40h):</b>', info_st), Paragraph(f"<b>{info['total_horas']} h</b>", info_st),
         Paragraph('<b>Total Estudiantes Proyectados:</b>', info_st), str(info['total_estudiantes'])],
        [Paragraph('<b>Descripción de Otras Actividades:</b>', info_st),
         Paragraph(info['descripcion_actividad'] or 'Sin descripción registrada', info_st), '', ''],
    ], colWidths=[2.3*inch, 2.5*inch, 2.3*inch, 2.6*inch])
    resumen_tbl.setStyle(TableStyle([
        ('SPAN', (1, 2), (3, 2)),
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#e8f5e9')),
        ('BOX', (0, 0), (-1, -1), 0.7, colors.HexColor('#09843B')),
        ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#cccccc')),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    elements.append(resumen_tbl)

    _pie(elements, styles)
    doc.build(elements)
    buffer.seek(0)
    return buffer
