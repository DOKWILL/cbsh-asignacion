"""
Generador de reportes PDF de Funciones Adicionales (General e Individual)
con el diseño oficial: FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA (Universidad Simón Bolívar).
"""
import io
import os
from datetime import date
from decimal import Decimal
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch, cm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from django.conf import settings

from .excel_generator import _fechas_por_periodo, _num_limpio, _lineamiento_profesor


def _construir_pdf_formato_proyeccion(resumen, totales, periodo_texto, filtros_texto, buffer=None):
    """Construye el PDF horizontal con el FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA."""
    if buffer is None:
        buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(letter),
        rightMargin=0.5 * cm, leftMargin=0.5 * cm, topMargin=0.5 * cm, bottomMargin=0.5 * cm,
    )
    styles = getSampleStyleSheet()
    elements = []

    # 1. Encabezado superior: Logo izquierdo + FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA
    logo_path = os.path.join(settings.BASE_DIR, 'static', 'img', 'escudo_unisimon.png')
    logo_cell = Paragraph(
        '<b>UNIVERSIDAD SIMÓN BOLÍVAR</b>',
        ParagraphStyle('UniLbl', parent=styles['Normal'], fontSize=10, textColor=colors.HexColor('#09843B'), alignment=TA_LEFT),
    )
    if os.path.exists(logo_path):
        try:
            logo_cell = Image(logo_path, width=0.65 * inch, height=0.65 * inch)
            logo_cell.hAlign = 'LEFT'
        except Exception:
            pass

    titulo_p = Paragraph(
        '<b>FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA</b>',
        ParagraphStyle('TitFmt', parent=styles['Heading1'], fontSize=12.5, textColor=colors.black, alignment=TA_CENTER),
    )
    top_tbl = Table([[logo_cell, titulo_p]], colWidths=[doc.width * 0.18, doc.width * 0.82])
    top_tbl.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    elements.append(top_tbl)

    # 2. Bloque de metadatos institucionales (Dependencia, Periodo, Fecha Inicio, Fecha Fin)
    f_ini, f_fin = _fechas_por_periodo(periodo_texto)
    dep_texto = f'Departamento de Ciencias Básicas Sociales y Humanas — {filtros_texto}' if filtros_texto else 'Departamento de Ciencias Básicas Sociales y Humanas'
    st_meta_b = ParagraphStyle('MB', parent=styles['Normal'], fontSize=7, leading=8.5, alignment=TA_CENTER, textColor=colors.black)
    st_meta_l = ParagraphStyle('ML', parent=styles['Normal'], fontSize=7, leading=8.5, alignment=TA_LEFT, textColor=colors.black)

    meta_data = [
        [
            Paragraph('<b>PROGRAMA ACADEMICO Y/O DEPENDENCIA:</b>', st_meta_b), '', '',
            Paragraph(f'<b>{dep_texto}</b>', st_meta_l), '', '',
        ],
        [
            Paragraph('<b>PERIODO ACADÉMICO:</b>', st_meta_b),
            Paragraph(f'<b>{periodo_texto}</b>', st_meta_b),
            Paragraph('<b>FECHA DE INICIO</b>', st_meta_b),
            Paragraph(f'<b>{f_ini}</b>', st_meta_b),
            Paragraph('<b>FECHA FIN</b>', st_meta_b),
            Paragraph(f'<b>{f_fin}</b>', st_meta_b),
        ],
    ]
    meta_widths = [doc.width * 0.14, doc.width * 0.11, doc.width * 0.11, doc.width * 0.27, doc.width * 0.10, doc.width * 0.27]
    meta_tbl = Table(meta_data, colWidths=meta_widths)
    meta_tbl.setStyle(TableStyle([
        ('SPAN', (0, 0), (2, 0)),
        ('SPAN', (3, 0), (5, 0)),
        ('BACKGROUND', (0, 0), (2, 0), colors.HexColor('#A6A6A6')),
        ('BACKGROUND', (3, 0), (5, 0), colors.HexColor('#E7E6E6')),
        ('BACKGROUND', (0, 1), (0, 1), colors.HexColor('#D9D9D9')),
        ('BACKGROUND', (2, 1), (2, 1), colors.HexColor('#D9D9D9')),
        ('BACKGROUND', (4, 1), (4, 1), colors.HexColor('#D9D9D9')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
    ]))
    elements.append(meta_tbl)

    # 3. Tabla principal de 15 columnas exactas del formato institucional
    th_st = ParagraphStyle('TH', parent=styles['Normal'], fontSize=5.8, leading=7.0, alignment=TA_CENTER, textColor=colors.black)
    cell_l = ParagraphStyle('CL', parent=styles['Normal'], fontSize=5.8, leading=7.0, alignment=TA_LEFT, textColor=colors.black)
    cell_c = ParagraphStyle('CC', parent=styles['Normal'], fontSize=5.8, leading=7.0, alignment=TA_CENTER, textColor=colors.black)
    cell_cb = ParagraphStyle('CCB', parent=styles['Normal'], fontSize=6.0, leading=7.2, alignment=TA_CENTER, textColor=colors.black)

    headers = [
        Paragraph('<b>No.</b>', th_st),
        Paragraph('<b>NOMBRES Y APELLIDOS COMPLETOS DEL PROFESOR</b>', th_st),
        Paragraph('<b>PROGRAMA<br/>(CASILLA PARA CURSOS DE CBSH)</b>', th_st),
        Paragraph('<b>CÓDIGO DEL CURSO</b>', th_st),
        Paragraph('<b>NOMBRE DEL CURSO</b>', th_st),
        Paragraph('<b>SEM.</b>', th_st),
        Paragraph('<b>GRUPO</b>', th_st),
        Paragraph('<b>HORARIO DE CLASE</b>', th_st),
        Paragraph('<b>FRANJA HORARIA (Elegir 1)</b>', th_st),
        Paragraph('<b>No. EST. PROY.</b>', th_st),
        Paragraph('<b>No. HORAS AULA</b>', th_st),
        Paragraph('<b>No. OTRAS ACT.</b>', th_st),
        Paragraph('<b>TOTAL HORAS</b>', th_st),
        Paragraph('<b>OBSERVACIONES (Descripción de las otras Actividades)</b>', th_st),
        Paragraph('<b>LINEAMIENTO APLICADO AL PROFESOR</b>', th_st),
    ]

    data = [headers]
    extra_cmds = []

    for idx_prof, info in enumerate(resumen, 1):
        p = info['profesor']
        cursos = info['cursos']
        horas_otras = info['horas_otras']
        desc_otras = (info['descripcion_actividad'] or '').strip()
        tiene_otras = (horas_otras > Decimal('0.00')) or bool(desc_otras)
        lineamiento = _lineamiento_profesor(p)
        total_txt = str(_num_limpio(info['total_horas']))

        start_r = len(data)
        if not cursos:
            data.append([
                Paragraph(f'<b>{idx_prof}</b>', cell_cb),
                Paragraph(p.nombres, cell_l),
                '',
                '',
                Paragraph('<b>OTRAS ACTIVIDADES</b>' if tiene_otras else '<i>Sin cursos asignados</i>', cell_l),
                '', '', '', '', '', '',
                Paragraph(f'<b>{_num_limpio(horas_otras)}</b>' if horas_otras > Decimal('0.00') else '', cell_cb),
                Paragraph(f'<b>{total_txt}</b>', cell_cb),
                Paragraph(desc_otras, cell_l),
                Paragraph(lineamiento, cell_l),
            ])
        else:
            for k, cur in enumerate(cursos):
                data.append([
                    Paragraph(f'<b>{idx_prof}</b>', cell_cb) if k == 0 else '',
                    Paragraph(p.nombres, cell_l) if k == 0 else '',
                    Paragraph(cur['programa'], cell_l),
                    Paragraph(str(cur['codigo']), cell_c),
                    Paragraph(cur['nombre'], cell_l),
                    Paragraph(str(cur['semestre']), cell_c),
                    Paragraph(str(cur['grupo']), cell_c),
                    Paragraph(cur['horario'], cell_l),
                    Paragraph(cur['franja'], cell_c),
                    Paragraph(str(cur['estudiantes_proyectados']), cell_c),
                    Paragraph(f"<b>{_num_limpio(cur['horas_curso'])}</b>", cell_cb),
                    '',
                    Paragraph(f'<b>{total_txt}</b>', cell_cb) if k == 0 else '',
                    '',
                    Paragraph(lineamiento, cell_l) if k == 0 else '',
                ])
            if tiene_otras:
                ot_row_idx = len(data)
                data.append([
                    '', '', '', '',
                    Paragraph('<b>OTRAS ACTIVIDADES</b>', cell_l),
                    '', '', '', '', '', '',
                    Paragraph(f'<b>{_num_limpio(horas_otras)}</b>' if horas_otras > Decimal('0.00') else '', cell_cb),
                    '',
                    Paragraph(desc_otras, cell_l),
                    '',
                ])
                extra_cmds.append(('BACKGROUND', (2, ot_row_idx), (13, ot_row_idx), colors.HexColor('#F8FAFC')))

        end_r = len(data) - 1
        if end_r > start_r:
            for col_m in (0, 1, 12, 14):
                extra_cmds.append(('SPAN', (col_m, start_r), (col_m, end_r)))
        extra_cmds.append(('LINEBELOW', (0, end_r), (-1, end_r), 1.0, colors.black))

    # Fila TOTAL GENERAL
    tot_r = len(data)
    data.append([
        Paragraph(f"<b>TOTAL GENERAL ({totales['total_profesores']} prof. · {totales['total_cursos']} cursos)</b>", cell_cb),
        '', '', '', '', '', '', '', '',
        Paragraph(f"<b>{totales['total_estudiantes']}</b>", cell_cb),
        Paragraph(f"<b>{_num_limpio(totales['horas_aula'])}</b>", cell_cb),
        Paragraph(f"<b>{_num_limpio(totales['horas_otras'])}</b>", cell_cb),
        Paragraph(f"<b>{_num_limpio(totales['total_horas'])}</b>", cell_cb),
        Paragraph('<b>Horas Aula + Otras Actividades</b>', cell_cb),
        '',
    ])
    extra_cmds.extend([
        ('SPAN', (0, tot_r), (8, tot_r)),
        ('SPAN', (13, tot_r), (14, tot_r)),
        ('BACKGROUND', (0, tot_r), (-1, tot_r), colors.HexColor('#D9E1F2')),
    ])

    # Anchos proporcionales para 15 columnas en Landscape Letter (~26.9 cm útiles)
    col_ratios = [0.025, 0.105, 0.095, 0.045, 0.105, 0.030, 0.035, 0.085, 0.075, 0.042, 0.042, 0.042, 0.044, 0.125, 0.105]
    col_widths = [doc.width * r for r in col_ratios]

    t = Table(data, colWidths=col_widths, repeatRows=1)
    base_style = [
        ('BACKGROUND', (0, 0), (13, 0), colors.HexColor('#D9E1F2')),
        ('BACKGROUND', (2, 0), (2, 0), colors.HexColor('#FFFF00')),  # PROGRAMA amarillo
        ('BACKGROUND', (14, 0), (14, 0), colors.white),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.black),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 2.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
    ] + extra_cmds
    t.setStyle(TableStyle(base_style))
    elements.append(t)

    elements.append(Spacer(1, 8))
    elements.append(Paragraph(
        f'Universidad Simón Bolívar — Ing. Wilson Castellanos — Departamento de Ciencias Básicas Sociales y Humanas — Generado el {date.today().strftime("%d/%m/%Y")}',
        ParagraphStyle('Ft', parent=styles['Normal'], fontSize=7, alignment=TA_CENTER, textColor=colors.HexColor('#666666')),
    ))

    doc.build(elements)
    buffer.seek(0)
    return buffer


def generar_pdf_funciones_general(resumen, totales, periodo_texto, filtros_texto, buffer=None):
    """Genera el reporte general de Funciones Adicionales en PDF con el FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA."""
    return _construir_pdf_formato_proyeccion(resumen, totales, periodo_texto, filtros_texto, buffer=buffer)


def generar_pdf_funciones_profesor(info, buffer=None):
    """Genera el reporte individual de Funciones Adicionales en PDF con el mismo formato institucional."""
    p = info['profesor']
    totales_ind = {
        'total_profesores': 1,
        'total_cursos': info['num_cursos'],
        'total_estudiantes': info['total_estudiantes'],
        'horas_aula': info['horas_clase'],
        'horas_otras': info['horas_otras'],
        'total_horas': info['total_horas'],
    }
    filtros_ind = f"Profesor: {p.nombres} ({p.documento_completo}) | {p.get_area_display()}"
    return _construir_pdf_formato_proyeccion([info], totales_ind, info['periodo'], filtros_ind, buffer=buffer)
