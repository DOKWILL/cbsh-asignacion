"""
Generador de Informe Ejecutivo de Asignación Académica en PDF para JARVIS CBSH.

Reproduce el diseño editorial institucional de Universidad Simón Bolívar
(Departamento de Ciencias Básicas, Sociales y Humanas):
- Encabezado en todas las páginas con escudo, título del departamento, periodo y línea verde.
- Pie de página con numeración automática 'Página X de Y'.
- Portadilla tipográfica, secciones numeradas en verde institucional (#09843B),
  tablas minimalistas con encabezado verde suave (#E6F4EA), gráficas vectoriales
  en paleta verde institucional y bloque de conclusiones, recomendaciones y firma.
"""
import io
import os
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.db.models import Q, Sum
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm, inch
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (
    HRFlowable,
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.graphics.shapes import Drawing, Line, Rect, String

from apps.asignaciones.models import Asignacion
from apps.asignaciones.views import DIAS_SEMANA_ORDEN, detectar_cruces_en_lista
from apps.auth_app.models import ConfiguracionSistema
from apps.espacios.models import EspacioFisico
from apps.funciones_adicionales.models import FuncionAdicional, ProyeccionAsignacion
from apps.materias.models import Materia, Programa
from apps.profesores.models import Profesor


MESES_ABR = [
    '', 'ENE', 'FEB', 'MAR', 'ABR', 'MAY', 'JUN',
    'JUL', 'AGO', 'SEP', 'OCT', 'NOV', 'DIC',
]

# Paleta editorial institucional (idéntica a Informe..pdf)
VERDE_USB = colors.HexColor('#09843B')
VERDE_MEDIO = colors.HexColor('#2E8B57')
VERDE_SUAVE = colors.HexColor('#9DC8A4')
VERDE_BG_TH = colors.HexColor('#E6F4EA')
TEAL_PERIODO = colors.HexColor('#0E7490')
GRIS_TEXTO = colors.HexColor('#1F2937')
GRIS_SUB = colors.HexColor('#4B5563')
GRIS_MUTED = colors.HexColor('#6B7280')
GRIS_BORDE = colors.HexColor('#D1D5DB')
GRIS_ALT = colors.HexColor('#F8FAFC')
ROJO_ALERTA = colors.HexColor('#B91C1C')
VERDE_OK = colors.HexColor('#15803D')


def _fmt_num(val):
    """Formato numérico estilo español con separador de miles '.' y decimal ','."""
    if isinstance(val, int):
        return f"{val:,}".replace(',', '.')
    d = Decimal(str(val)).quantize(Decimal('0.01'))
    if d == int(d):
        return f"{int(d):,}".replace(',', '.')
    entero, dec = f"{d:,.2f}".split('.')
    return f"{entero.replace(',', '.')},{dec}"


def _fmt_pct(num, den):
    if not den:
        return '0,0 %'
    pct = (float(num) / float(den)) * 100.0
    return f"{pct:.1f}".replace('.', ',') + ' %'


def _trunc(txt, max_len=34):
    s = str(txt or '').strip()
    return s if len(s) <= max_len else s[: max_len - 1].rstrip() + '…'


def construir_contexto_informe(periodo='', coordinacion='', programa_id=None):
    """
    Calcula en tiempo real todos los indicadores, tablas, series para gráficas
    y conclusiones del Informe Ejecutivo de Asignación Académica.
    """
    periodo_activo = ConfiguracionSistema.get_periodo_activo()
    periodo_eff = (periodo or '').strip()
    if periodo_eff == '':
        periodo_lbl = 'Todos los periodos'
    else:
        periodo_lbl = periodo_eff

    prog_obj = None
    if programa_id and str(programa_id).isdigit():
        prog_obj = Programa.objects.filter(pk=int(programa_id)).first()

    area_labels = dict(Asignacion.AREA_CHOICES)
    coord_label = area_labels.get(coordinacion, '') if coordinacion else ''

    qs = Asignacion.objects.filter(activa=True).select_related(
        'profesor', 'materia', 'materia__programa', 'espacio', 'espacio__sede', 'proyeccion'
    ).prefetch_related('materias_fusionadas__programa')

    if periodo_eff:
        qs = qs.filter(periodo=periodo_eff)
    if coordinacion:
        qs = qs.filter(area_coordinacion=coordinacion)
    if prog_obj:
        qs = qs.filter(Q(materia__programa=prog_obj) | Q(materias_fusionadas__programa=prog_obj)).distinct()

    asigs = list(qs)
    cruces, _ = detectar_cruces_en_lista(asigs)

    # Cobertura general
    total_bloques = len(asigs)
    prof_ids_asig = {a.profesor_id for a in asigs}
    mat_ids_asig = {a.materia_id for a in asigs}
    progs_asig = set()
    total_fusionadas = 0
    for a in asigs:
        if a.materia and a.materia.programa_id:
            progs_asig.add(a.materia.programa_id)
        fus = a.cursos_fusionados_lista()
        if fus:
            total_fusionadas += 1
            for mf in fus:
                if mf.programa_id:
                    progs_asig.add(mf.programa_id)

    total_profesores_cat = Profesor.objects.filter(activo=True).count()
    total_profs_con_carga = len(prof_ids_asig)
    profs_sin_carga = max(0, total_profesores_cat - total_profs_con_carga)
    profs_provisionales = Profesor.objects.filter(activo=True, es_por_contratar=True).count()

    total_horas_aula = sum((a.horas_academicas() for a in asigs), Decimal('0.00')).quantize(Decimal('0.01'))

    fa_qs = FuncionAdicional.objects.select_related('profesor')
    if periodo_eff:
        fa_qs = fa_qs.filter(periodo=periodo_eff)
    if coordinacion or prog_obj:
        fa_qs = fa_qs.filter(profesor_id__in=prof_ids_asig)
    fa_list = list(fa_qs)
    total_horas_otras = sum((f.horas_otras_actividades for f in fa_list), Decimal('0.00')).quantize(Decimal('0.01'))
    total_horas_global = (total_horas_aula + total_horas_otras).quantize(Decimal('0.01'))

    asig_ids = [a.pk for a in asigs]
    total_estudiantes = (
        ProyeccionAsignacion.objects.filter(asignacion_id__in=asig_ids).aggregate(t=Sum('estudiantes_proyectados'))['t']
        or 0
    )

    # Espacios
    asig_aulas = sum(1 for a in asigs if a.espacio and not a.espacio.es_laboratorio)
    asig_labs = sum(1 for a in asigs if a.espacio and a.espacio.es_laboratorio)
    asig_sin_salon = sum(1 for a in asigs if not a.espacio)
    total_aulas_cat = EspacioFisico.objects.filter(activo=True, tipo=EspacioFisico.TIPO_AULA).count()
    total_labs_cat = EspacioFisico.objects.filter(activo=True, tipo=EspacioFisico.TIPO_LABORATORIO).count()
    esp_no_disp = EspacioFisico.objects.filter(activo=True, disponible_para_asignacion=False).count()
    esp_parcial = EspacioFisico.objects.filter(activo=True, disponible_para_asignacion=True, controlar_disponibilidad=True).count()

    # 1. Por coordinación
    coord_map = defaultdict(lambda: {'bloques': 0, 'horas': Decimal('0.00'), 'profs': set(), 'cursos': set(), 'sin_salon': 0})
    for a in asigs:
        d = coord_map[a.area_coordinacion]
        d['bloques'] += 1
        d['horas'] += a.horas_academicas()
        d['profs'].add(a.profesor_id)
        d['cursos'].add(a.materia_id)
        if not a.espacio_id:
            d['sin_salon'] += 1

    por_coordinacion = []
    for k, lbl in Asignacion.AREA_CHOICES:
        if k in coord_map:
            d = coord_map[k]
            por_coordinacion.append({
                'key': k,
                'nombre': lbl,
                'bloques': d['bloques'],
                'horas': d['horas'].quantize(Decimal('0.01')),
                'profesores': len(d['profs']),
                'cursos': len(d['cursos']),
                'sin_salon': d['sin_salon'],
            })
    por_coordinacion.sort(key=lambda x: (-x['horas'], -x['bloques']))

    # 2. Por día de la semana
    dia_map = {k: {'nombre': n, 'bloques': 0, 'horas': Decimal('0.00')} for k, n in DIAS_SEMANA_ORDEN[:6]}
    for a in asigs:
        if a.dia_semana in dia_map:
            dia_map[a.dia_semana]['bloques'] += 1
            dia_map[a.dia_semana]['horas'] += a.horas_academicas()
    por_dia = [
        {'nombre': v['nombre'], 'bloques': v['bloques'], 'horas': v['horas'].quantize(Decimal('0.01'))}
        for v in dia_map.values()
    ]

    # 3. Por programa académico (incluyendo fusionados)
    prog_map = defaultdict(lambda: {'nombre': '', 'cursos': set(), 'bloques': 0, 'fusionados': 0, 'horas': Decimal('0.00'), 'est': 0})
    for a in asigs:
        h_a = a.horas_academicas()
        try:
            est_a = a.proyeccion.estudiantes_proyectados
        except ProyeccionAsignacion.DoesNotExist:
            est_a = 0
        if a.materia and a.materia.programa:
            pr = a.materia.programa
            pm = prog_map[pr.pk]
            pm['nombre'] = pr.nombre
            pm['cursos'].add(a.materia_id)
            pm['bloques'] += 1
            pm['horas'] += h_a
            pm['est'] += est_a
        for mf in a.cursos_fusionados_lista():
            if mf.programa:
                pm = prog_map[mf.programa_id]
                pm['nombre'] = mf.programa.nombre
                pm['cursos'].add(mf.pk)
                pm['bloques'] += 1
                pm['fusionados'] += 1
                pm['horas'] += h_a

    por_programa = [
        {
            'nombre': v['nombre'],
            'cursos': len(v['cursos']),
            'bloques': v['bloques'],
            'fusionados': v['fusionados'],
            'horas': v['horas'].quantize(Decimal('0.01')),
            'estudiantes': v['est'],
        }
        for v in sorted(prog_map.values(), key=lambda x: (-x['horas'], -x['bloques'], x['nombre']))
    ]

    # 4. Por semestre y por jornada
    sem_map = {s: {'semestre': s, 'bloques': 0, 'horas': Decimal('0.00')} for s in range(1, 11)}
    jor_map = defaultdict(lambda: {'nombre': '', 'bloques': 0, 'horas': Decimal('0.00')})
    for a in asigs:
        s = a.materia.semestre or 1
        if s in sem_map:
            sem_map[s]['bloques'] += 1
            sem_map[s]['horas'] += a.horas_academicas()
        jc = a.jornada_codigo or 'otra'
        jor_map[jc]['nombre'] = a.jornada_nombre
        jor_map[jc]['bloques'] += 1
        jor_map[jc]['horas'] += a.horas_academicas()

    por_semestre = [
        {'semestre': s, 'label': f'Sem. {s}', 'bloques': v['bloques'], 'horas': v['horas'].quantize(Decimal('0.01'))}
        for s, v in sem_map.items()
    ]
    por_jornada = [
        {'nombre': v['nombre'], 'bloques': v['bloques'], 'horas': v['horas'].quantize(Decimal('0.01'))}
        for v in sorted(jor_map.values(), key=lambda x: (-x['bloques'], -x['horas']))
    ]

    # 5. Por profesor (Horas Aula + Otras Actividades)
    fa_by_prof = defaultdict(lambda: Decimal('0.00'))
    for f in fa_list:
        fa_by_prof[f.profesor_id] += f.horas_otras_actividades

    prof_map = {}
    for a in asigs:
        pid = a.profesor_id
        if pid not in prof_map:
            p = a.profesor
            prof_map[pid] = {
                'nombre': p.nombres,
                'area': p.get_area_display().replace('ÁREA ', ''),
                'vinculacion': p.get_tipo_vinculacion_display(),
                'cursos': set(),
                'bloques': 0,
                'horas_aula': Decimal('0.00'),
                'horas_otras': fa_by_prof[pid].quantize(Decimal('0.01')),
            }
        prof_map[pid]['cursos'].add(a.materia_id)
        prof_map[pid]['bloques'] += 1
        prof_map[pid]['horas_aula'] += a.horas_academicas()

    profesores_stats = []
    for d in prof_map.values():
        ha = d['horas_aula'].quantize(Decimal('0.01'))
        ho = d['horas_otras'].quantize(Decimal('0.01'))
        tot = (ha + ho).quantize(Decimal('0.01'))
        profesores_stats.append({
            'nombre': d['nombre'],
            'area': d['area'],
            'vinculacion': d['vinculacion'],
            'cursos': len(d['cursos']),
            'bloques': d['bloques'],
            'horas_aula': ha,
            'horas_otras': ho,
            'total_horas': tot,
        })

    top_profesores_mayor = sorted(profesores_stats, key=lambda x: (-x['total_horas'], -x['horas_aula'], x['nombre']))[:10]
    profesores_menor_24 = sorted(
        [x for x in profesores_stats if x['horas_aula'] < Decimal('24.00')],
        key=lambda x: (x['horas_aula'], x['total_horas'], x['nombre'])
    )[:10]

    # 6. Top espacios más ocupados
    esp_map = defaultdict(lambda: {'nombre': '', 'tipo': '', 'sede': '', 'cap': 0, 'bloques': 0, 'horas': Decimal('0.00')})
    for a in asigs:
        if a.espacio:
            e = a.espacio
            em = esp_map[e.pk]
            em['nombre'] = e.nombre
            em['tipo'] = e.get_tipo_display()
            em['sede'] = e.sede.nombre if e.sede else '-'
            em['cap'] = e.capacidad
            em['bloques'] += 1
            em['horas'] += a.horas_academicas()
    top_espacios = sorted(esp_map.values(), key=lambda x: (-x['horas'], -x['bloques']))[:8]

    # Alcance y subtítulo dinámico
    alcance_partes = []
    if coord_label:
        alcance_partes.append(f'Coordinación: {coord_label}')
    if prog_obj:
        alcance_partes.append(f'Programa: {prog_obj.nombre}')
    alcance_txt = ' · '.join(alcance_partes) if alcance_partes else 'Consolidado general del Departamento'

    return {
        'periodo': periodo_eff or periodo_activo,
        'periodo_lbl': periodo_lbl,
        'coordinacion': coordinacion,
        'coord_label': coord_label,
        'programa': prog_obj,
        'alcance_txt': alcance_txt,
        'fecha_hoy': date.today(),
        'total_bloques': total_bloques,
        'total_cursos_asig': len(mat_ids_asig),
        'total_programas_asig': len(progs_asig),
        'total_fusionadas': total_fusionadas,
        'total_profesores_cat': total_profesores_cat,
        'total_profs_con_carga': total_profs_con_carga,
        'profs_sin_carga': profs_sin_carga,
        'profs_provisionales': profs_provisionales,
        'total_horas_aula': total_horas_aula,
        'total_horas_otras': total_horas_otras,
        'total_horas_global': total_horas_global,
        'total_estudiantes': total_estudiantes,
        'total_cruces': len(cruces),
        'asig_aulas': asig_aulas,
        'asig_labs': asig_labs,
        'asig_sin_salon': asig_sin_salon,
        'total_aulas_cat': total_aulas_cat,
        'total_labs_cat': total_labs_cat,
        'esp_no_disp': esp_no_disp,
        'esp_parcial': esp_parcial,
        'por_coordinacion': por_coordinacion,
        'por_dia': por_dia,
        'por_programa': por_programa,
        'por_semestre': por_semestre,
        'por_jornada': por_jornada,
        'top_profesores_mayor': top_profesores_mayor,
        'profesores_menor_24': profesores_menor_24,
        'total_menor_24': sum(1 for x in profesores_stats if x['horas_aula'] < Decimal('24.00')),
        'top_espacios': top_espacios,
    }


class _InformeNumberedCanvas(rl_canvas.Canvas):
    """Canvas de dos pasadas para encabezado institucional y pie 'Página X de Y' en todas las páginas."""

    def __init__(self, *args, periodo_hdr='', titulo_corto='Informe de asignación académica', **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []
        self._periodo_hdr = periodo_hdr
        self._titulo_corto = titulo_corto

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._dibujar_encabezado_y_pie(total_pages)
            super().showPage()
        super().save()

    def _dibujar_encabezado_y_pie(self, page_count):
        page_w, page_h = letter
        m_left = 1.8 * cm
        m_right = page_w - 1.8 * cm
        y_line = page_h - 2.15 * cm

        # Escudo y nombre institucional a la izquierda
        logo_path = os.path.join(settings.BASE_DIR, 'static', 'img', 'escudo_unisimon.png')
        if os.path.exists(logo_path):
            try:
                self.drawImage(
                    logo_path,
                    m_left,
                    y_line + 0.18 * cm,
                    width=1.15 * cm,
                    height=1.15 * cm,
                    preserveAspectRatio=True,
                    mask='auto',
                )
            except Exception:
                pass
        x_uni = m_left + 1.32 * cm
        self.setFillColor(VERDE_USB)
        self.setFont('Helvetica-Bold', 9.5)
        self.drawString(x_uni, y_line + 0.92 * cm, 'U N I V E R S I D A D')
        self.setFont('Helvetica-Bold', 12.2)
        self.drawString(x_uni, y_line + 0.45 * cm, 'SIMÓN BOLÍVAR')
        self.setFillColor(GRIS_MUTED)
        self.setFont('Helvetica', 5.2)
        self.drawString(x_uni, y_line + 0.22 * cm, 'BARRANQUILLA Y CÚCUTA - COLOMBIA  |  VIGILADA MINEDUCACIÓN')

        # Encabezado derecho
        self.setFillColor(GRIS_TEXTO)
        self.setFont('Helvetica', 8.5)
        self.drawRightString(m_right, y_line + 0.85 * cm, 'Departamento de Ciencias Básicas, Sociales y Humanas')

        per_txt = f" {self._periodo_hdr}" if self._periodo_hdr else ''
        self.setFont('Helvetica-Bold', 8.5)
        w_per = self.stringWidth(per_txt, 'Helvetica-Bold', 8.5)
        self.setFillColor(TEAL_PERIODO)
        self.drawRightString(m_right, y_line + 0.42 * cm, per_txt)
        self.setFillColor(GRIS_TEXTO)
        self.setFont('Helvetica', 8.5)
        self.drawRightString(m_right - w_per, y_line + 0.42 * cm, self._titulo_corto)

        # Línea horizontal verde institucional
        self.setStrokeColor(VERDE_USB)
        self.setLineWidth(1.1)
        self.line(m_left, y_line, m_right, y_line)

        # Pie de página: Página X de Y
        self.setFillColor(GRIS_MUTED)
        self.setFont('Helvetica', 8)
        self.drawRightString(m_right, 1.05 * cm, f'Página {self._pageNumber} de {page_count}')


def _dibujar_barra_proporcion(label_izq, val_izq, label_der, val_der, width=17.5 * cm):
    """Figura 1: barra horizontal apilada al 100% en verde institucional vs gris oscuro."""
    h = 2.6 * cm
    d = Drawing(width, h)
    total = float(val_izq) + float(val_der)
    bar_x = 0.2 * cm
    bar_w = width - 0.4 * cm
    bar_y = 1.05 * cm
    bar_h = 0.85 * cm

    if total <= 0:
        d.add(Rect(bar_x, bar_y, bar_w, bar_h, fillColor=GRIS_ALT, strokeColor=GRIS_BORDE, strokeWidth=0.5))
        d.add(String(bar_x + bar_w / 2, bar_y + 0.3 * cm, 'Sin horas registradas en el periodo', fontName='Helvetica', fontSize=8, fillColor=GRIS_MUTED, textAnchor='middle'))
        return d

    pct_izq = (float(val_izq) / total) * 100.0
    pct_der = 100.0 - pct_izq
    w_izq = bar_w * (pct_izq / 100.0)
    w_der = bar_w - w_izq

    if w_izq > 0:
        d.add(Rect(bar_x, bar_y, w_izq, bar_h, fillColor=VERDE_USB, strokeWidth=0))
        if w_izq > 2.2 * cm:
            d.add(String(
                bar_x + w_izq / 2, bar_y + 0.32 * cm,
                f"{pct_izq:.1f}% ({_fmt_num(val_izq)} h)".replace('.', ','),
                fontName='Helvetica-Bold', fontSize=8.5, fillColor=colors.white, textAnchor='middle'
            ))
    if w_der > 0:
        d.add(Rect(bar_x + w_izq, bar_y, w_der, bar_h, fillColor=GRIS_SUB, strokeWidth=0))
        if w_der > 2.0 * cm:
            d.add(String(
                bar_x + w_izq + w_der / 2, bar_y + 0.32 * cm,
                f"{pct_der:.1f}% ({_fmt_num(val_der)} h)".replace('.', ','),
                fontName='Helvetica-Bold', fontSize=8, fillColor=colors.white, textAnchor='middle'
            ))

    # Leyenda inferior centrada
    leg_y = 0.35 * cm
    mid = width / 2
    d.add(Rect(mid - 4.2 * cm, leg_y, 0.3 * cm, 0.3 * cm, fillColor=VERDE_USB, strokeWidth=0))
    d.add(String(mid - 3.75 * cm, leg_y + 0.05 * cm, label_izq, fontName='Helvetica', fontSize=8, fillColor=GRIS_TEXTO))
    d.add(Rect(mid + 0.4 * cm, leg_y, 0.3 * cm, 0.3 * cm, fillColor=GRIS_SUB, strokeWidth=0))
    d.add(String(mid + 0.85 * cm, leg_y + 0.05 * cm, label_der, fontName='Helvetica', fontSize=8, fillColor=GRIS_TEXTO))
    return d


def _dibujar_barras_horizontales(items, label_key, val_key, sufijo=' h', width=17.5 * cm, color_bar=VERDE_USB, max_items=12):
    """Gráfica vectorial horizontal estilo Figura 3 / Figura 4 de Informe..pdf."""
    datos = items[:max_items]
    if not datos:
        d = Drawing(width, 1.8 * cm)
        d.add(String(width / 2, 0.8 * cm, 'Sin datos disponibles para esta gráfica.', fontName='Helvetica', fontSize=8.5, fillColor=GRIS_MUTED, textAnchor='middle'))
        return d

    row_h = 0.62 * cm
    top_pad = 0.25 * cm
    bot_pad = 0.55 * cm
    h = len(datos) * row_h + top_pad + bot_pad
    d = Drawing(width, h)

    label_w = 5.4 * cm
    right_pad = 1.8 * cm
    plot_x = label_w
    plot_w = width - label_w - right_pad
    max_val = max((float(x[val_key]) for x in datos), default=1.0) or 1.0

    # Líneas guía verticales suaves
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        gx = plot_x + plot_w * frac
        d.add(Line(gx, bot_pad, gx, h - top_pad, strokeColor=colors.HexColor('#E5E7EB'), strokeWidth=0.5))
        tick_val = max_val * frac
        d.add(String(gx, 0.12 * cm, f"{_fmt_num(round(tick_val, 1))}{sufijo}", fontName='Helvetica', fontSize=6.8, fillColor=GRIS_MUTED, textAnchor='middle'))

    colores_ciclo = [VERDE_USB, VERDE_MEDIO, colors.HexColor('#1D7A46'), colors.HexColor('#3F9B6D')]
    for idx, item in enumerate(datos):
        y_center = h - top_pad - (idx + 0.5) * row_h
        val = float(item[val_key])
        bw = max(0.08 * cm, (val / max_val) * plot_w) if val > 0 else 0
        bar_h = row_h * 0.62
        fill_c = color_bar if color_bar else colores_ciclo[idx % len(colores_ciclo)]

        d.add(String(plot_x - 0.2 * cm, y_center - 0.1 * cm, _trunc(item[label_key], 34), fontName='Helvetica', fontSize=7.5, fillColor=GRIS_TEXTO, textAnchor='end'))
        if bw > 0:
            d.add(Rect(plot_x, y_center - bar_h / 2, bw, bar_h, fillColor=fill_c, strokeWidth=0))
        d.add(String(plot_x + bw + 0.15 * cm, y_center - 0.1 * cm, f"{_fmt_num(val)}{sufijo}", fontName='Helvetica-Bold', fontSize=7.3, fillColor=GRIS_TEXTO))

    return d


def _dibujar_barras_verticales(items, label_key, val_key, sufijo=' h', width=17.5 * cm, height=5.4 * cm):
    """Gráfica vectorial vertical estilo Figura 5 de Informe..pdf (Sem. 1 .. Sem. 10)."""
    d = Drawing(width, height)
    if not items or all(float(x[val_key]) == 0 for x in items):
        d.add(String(width / 2, height / 2, 'Sin datos registrados por semestre.', fontName='Helvetica', fontSize=8.5, fillColor=GRIS_MUTED, textAnchor='middle'))
        return d

    left_pad = 1.1 * cm
    right_pad = 0.3 * cm
    bot_pad = 0.85 * cm
    top_pad = 0.65 * cm
    plot_w = width - left_pad - right_pad
    plot_h = height - bot_pad - top_pad
    max_val = max(float(x[val_key]) for x in items) or 1.0

    # Líneas horizontales
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        gy = bot_pad + plot_h * frac
        d.add(Line(left_pad, gy, width - right_pad, gy, strokeColor=colors.HexColor('#E5E7EB'), strokeWidth=0.5))
        d.add(String(left_pad - 0.15 * cm, gy - 0.08 * cm, _fmt_num(round(max_val * frac, 1)), fontName='Helvetica', fontSize=6.8, fillColor=GRIS_MUTED, textAnchor='end'))

    n = len(items)
    step = plot_w / n
    bar_w = step * 0.56
    for idx, item in enumerate(items):
        val = float(item[val_key])
        bh = (val / max_val) * plot_h if val > 0 else 0
        bx = left_pad + idx * step + (step - bar_w) / 2
        if bh > 0:
            d.add(Rect(bx, bot_pad, bar_w, bh, fillColor=VERDE_USB if idx % 2 == 0 else VERDE_MEDIO, strokeWidth=0))
            d.add(String(bx + bar_w / 2, bot_pad + bh + 0.12 * cm, f"{_fmt_num(val)}", fontName='Helvetica-Bold', fontSize=6.8, fillColor=GRIS_TEXTO, textAnchor='middle'))
        d.add(String(bx + bar_w / 2, 0.32 * cm, str(item[label_key]), fontName='Helvetica', fontSize=7.2, fillColor=GRIS_TEXTO, textAnchor='middle'))

    return d


def _dibujar_barras_apiladas_profesores(profs, width=17.5 * cm):
    """Gráfica vectorial horizontal apilada: Horas Aula (verde) + Otras Actividades (gris oscuro)."""
    datos = profs[:10]
    if not datos:
        d = Drawing(width, 1.8 * cm)
        d.add(String(width / 2, 0.8 * cm, 'Sin profesores con carga asignada.', fontName='Helvetica', fontSize=8.5, fillColor=GRIS_MUTED, textAnchor='middle'))
        return d

    row_h = 0.62 * cm
    top_pad = 0.25 * cm
    bot_pad = 0.95 * cm
    h = len(datos) * row_h + top_pad + bot_pad
    d = Drawing(width, h)

    label_w = 5.4 * cm
    right_pad = 1.6 * cm
    plot_x = label_w
    plot_w = width - label_w - right_pad
    max_val = max(40.0, max(float(p['total_horas']) for p in datos))

    for tick in (0, 10, 20, 30, 40):
        gx = plot_x + (tick / max_val) * plot_w
        st_col = ROJO_ALERTA if tick == 40 else colors.HexColor('#E5E7EB')
        d.add(Line(gx, bot_pad, gx, h - top_pad, strokeColor=st_col, strokeWidth=0.8 if tick == 40 else 0.5))
        d.add(String(gx, bot_pad - 0.32 * cm, f'{tick} h', fontName='Helvetica-Bold' if tick == 40 else 'Helvetica', fontSize=6.8, fillColor=ROJO_ALERTA if tick == 40 else GRIS_MUTED, textAnchor='middle'))

    for idx, p in enumerate(datos):
        y_center = h - top_pad - (idx + 0.5) * row_h
        ha = float(p['horas_aula'])
        ho = float(p['horas_otras'])
        tot = float(p['total_horas'])
        w_ha = (ha / max_val) * plot_w
        w_ho = (ho / max_val) * plot_w
        bar_h = row_h * 0.62

        d.add(String(plot_x - 0.2 * cm, y_center - 0.1 * cm, _trunc(p['nombre'], 34), fontName='Helvetica', fontSize=7.4, fillColor=GRIS_TEXTO, textAnchor='end'))
        if w_ha > 0:
            d.add(Rect(plot_x, y_center - bar_h / 2, w_ha, bar_h, fillColor=VERDE_USB, strokeWidth=0))
        if w_ho > 0:
            d.add(Rect(plot_x + w_ha, y_center - bar_h / 2, w_ho, bar_h, fillColor=GRIS_SUB, strokeWidth=0))
        d.add(String(plot_x + w_ha + w_ho + 0.14 * cm, y_center - 0.1 * cm, f"{_fmt_num(tot)} h", fontName='Helvetica-Bold', fontSize=7.2, fillColor=GRIS_TEXTO))

    # Leyenda inferior
    mid = width / 2
    d.add(Rect(mid - 4.0 * cm, 0.15 * cm, 0.28 * cm, 0.28 * cm, fillColor=VERDE_USB, strokeWidth=0))
    d.add(String(mid - 3.6 * cm, 0.2 * cm, 'Horas Aula', fontName='Helvetica', fontSize=7.5, fillColor=GRIS_TEXTO))
    d.add(Rect(mid - 1.2 * cm, 0.15 * cm, 0.28 * cm, 0.28 * cm, fillColor=GRIS_SUB, strokeWidth=0))
    d.add(String(mid - 0.8 * cm, 0.2 * cm, 'Otras Actividades', fontName='Helvetica', fontSize=7.5, fillColor=GRIS_TEXTO))
    d.add(Line(mid + 2.0 * cm, 0.28 * cm, mid + 2.5 * cm, 0.28 * cm, strokeColor=ROJO_ALERTA, strokeWidth=1.0))
    d.add(String(mid + 2.65 * cm, 0.2 * cm, 'Límite 40 h', fontName='Helvetica', fontSize=7.5, fillColor=ROJO_ALERTA))
    return d


def _estilo_tabla_editorial(num_cols, cols_der=None, cols_centro=None):
    """Estilo de tabla limpia estilo Informe..pdf (header verde suave, líneas horizontales finas)."""
    cmds = [
        ('BACKGROUND', (0, 0), (-1, 0), VERDE_BG_TH),
        ('TEXTCOLOR', (0, 0), (-1, 0), GRIS_TEXTO),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 8.2),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 8.0),
        ('TEXTCOLOR', (0, 1), (-1, -1), GRIS_TEXTO),
        ('LINEABOVE', (0, 0), (-1, 0), 1.0, VERDE_USB),
        ('LINEBELOW', (0, 0), (-1, 0), 0.8, VERDE_USB),
        ('LINEBELOW', (0, 1), (-1, -2), 0.4, GRIS_BORDE),
        ('LINEBELOW', (0, -1), (-1, -1), 1.0, VERDE_USB),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, GRIS_ALT]),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 4.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]
    for c in (cols_der or []):
        cmds.append(('ALIGN', (c, 0), (c, -1), 'RIGHT'))
    for c in (cols_centro or []):
        cmds.append(('ALIGN', (c, 0), (c, -1), 'CENTER'))
    return TableStyle(cmds)


def generar_informe_ejecutivo_pdf(ctx, buffer=None, firmante='Oscar Valbuena Prada'):
    """
    Genera el Informe Ejecutivo de Asignación Académica en PDF usando exactamente
    la plantilla institucional del Departamento de Ciencias Básicas, Sociales y Humanas.
    """
    if buffer is None:
        buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=2.6 * cm,
        bottomMargin=1.7 * cm,
        title=f"Informe de Asignación Académica {ctx['periodo_lbl']}",
        author='Departamento de Ciencias Básicas, Sociales y Humanas — Universidad Simón Bolívar',
    )

    styles = getSampleStyleSheet()
    st_eyebrow = ParagraphStyle(
        'Eyebrow', parent=styles['Normal'], fontName='Helvetica-Bold',
        fontSize=8.5, textColor=GRIS_SUB, spaceAfter=4, leading=11,
    )
    st_h0 = ParagraphStyle(
        'MainTitle', parent=styles['Heading1'], fontName='Helvetica-Bold',
        fontSize=19, textColor=VERDE_USB, spaceAfter=4, leading=23,
    )
    st_subtitle = ParagraphStyle(
        'MainSub', parent=styles['Normal'], fontName='Helvetica-Bold',
        fontSize=10.5, textColor=GRIS_TEXTO, spaceAfter=14, leading=14,
    )
    st_sec = ParagraphStyle(
        'SecH', parent=styles['Heading2'], fontName='Helvetica-Bold',
        fontSize=13, textColor=VERDE_USB, spaceBefore=12, spaceAfter=6, leading=16, keepWithNext=True,
    )
    st_sub = ParagraphStyle(
        'SubH', parent=styles['Normal'], fontName='Helvetica-Bold',
        fontSize=9.5, textColor=GRIS_TEXTO, spaceBefore=7, spaceAfter=3, leading=12, keepWithNext=True,
    )
    st_cap = ParagraphStyle(
        'Caption', parent=styles['Normal'], fontName='Helvetica-Bold',
        fontSize=8.8, textColor=GRIS_TEXTO, spaceBefore=6, spaceAfter=4, leading=11.5, keepWithNext=True,
    )
    st_body = ParagraphStyle(
        'Body', parent=styles['Normal'], fontName='Helvetica',
        fontSize=9.3, textColor=GRIS_TEXTO, spaceAfter=6, leading=13.5, alignment=TA_JUSTIFY,
    )
    st_item = ParagraphStyle(
        'ListItem', parent=st_body, leftIndent=14, firstLineIndent=-14, spaceAfter=5,
    )
    st_cell = ParagraphStyle('CellL', parent=styles['Normal'], fontName='Helvetica', fontSize=8.0, leading=10.2, textColor=GRIS_TEXTO)
    st_cell_b = ParagraphStyle('CellB', parent=st_cell, fontName='Helvetica-Bold')

    el = []
    hoy = ctx['fecha_hoy']
    fecha_fmt = f"{hoy.day:02d} {MESES_ABR[hoy.month]} {hoy.year}"

    # =========================================================================
    # PORTADILLA EDITORIAL (Página 1)
    # =========================================================================
    el.append(Paragraph(f"CBSH / ASIGNACIÓN ACADÉMICA &nbsp;&nbsp;&nbsp; {ctx['periodo_lbl']} · {fecha_fmt}", st_eyebrow))
    titulo_doc = 'Informe de asignación académica'
    if ctx['coord_label']:
        titulo_doc += f" — {ctx['coord_label']}"
    elif ctx['programa']:
        titulo_doc += f" — {ctx['programa'].nombre}"
    el.append(Paragraph(titulo_doc, st_h0))
    el.append(Paragraph(
        f"Análisis integral de carga docente, programas, semestres y espacios físicos &nbsp;|&nbsp; Periodo {ctx['periodo_lbl']}",
        st_subtitle,
    ))

    # =========================================================================
    # 1. PRESENTACIÓN
    # =========================================================================
    el.append(Paragraph('1. Presentación', st_sec))
    el.append(Paragraph(
        f"El presente informe consolida la programación académica del periodo <b>{ctx['periodo_lbl']}</b> en los cursos orientados por el "
        f"Departamento de Ciencias Básicas, Sociales y Humanas ({ctx['alcance_txt']}). Su propósito es ofrecer una visión clara y oportuna "
        f"sobre la distribución de la carga horaria docente, las funciones adicionales, los cursos fusionados entre programas y la ocupación "
        f"de aulas y laboratorios, facilitando la toma de decisiones administrativas y académicas.",
        st_body,
    ))

    el.append(Paragraph('Alcance', st_sub))
    el.append(Paragraph(
        "El informe caracteriza las asignaciones activas por coordinación, programa académico, semestre, jornada horaria, profesor y espacio físico. "
        "Incluye los bloques de clase programados, la proyección de estudiantes por grupo, las horas asignadas a otras actividades (con límite máximo "
        "institucional de 40 horas semanales por profesor) y el estado de disponibilidad de aulas y laboratorios.",
        st_body,
    ))

    el.append(Paragraph('Nota sobre la cobertura de los datos', st_sub))
    prov_nota = f" y {_fmt_num(ctx['profs_provisionales'])} provisionales por contratar" if ctx['profs_provisionales'] else ''
    el.append(Paragraph(
        f"El consolidado reporta <b>{_fmt_num(ctx['total_bloques'])} bloques de clase</b> correspondientes a "
        f"<b>{_fmt_num(ctx['total_cursos_asig'])} cursos</b> en <b>{_fmt_num(ctx['total_programas_asig'])} programas académicos</b>, "
        f"a cargo de <b>{_fmt_num(ctx['total_profs_con_carga'])} profesores</b> activos de un total de "
        f"{_fmt_num(ctx['total_profesores_cat'])} registrados en el Departamento ({_fmt_num(ctx['profs_sin_carga'])} sin carga en este filtro"
        f"{prov_nota}). "
        f"Se contabilizan <b>{_fmt_num(ctx['total_fusionadas'])} bloques con fusión de cursos entre programas</b>, "
        f"<b>{_fmt_num(ctx['total_estudiantes'])} estudiantes proyectados</b> y "
        f"<b>{_fmt_num(ctx['total_cruces'])} cruces de horario activos</b>.",
        st_body,
    ))

    # =========================================================================
    # 2. RESULTADOS GENERALES
    # =========================================================================
    el.append(Paragraph('2. Resultados generales', st_sec))
    el.append(Paragraph('Tabla 1. Consolidado general de carga académica por coordinación', st_cap))

    t1_data = [['Coordinación', 'Profesores', 'Cursos', 'Bloques', 'Horas Aula', '% Horas', 'Sin salón']]
    for c in ctx['por_coordinacion']:
        t1_data.append([
            Paragraph(c['nombre'], st_cell),
            _fmt_num(c['profesores']),
            _fmt_num(c['cursos']),
            _fmt_num(c['bloques']),
            _fmt_num(c['horas']),
            _fmt_pct(c['horas'], ctx['total_horas_aula']),
            _fmt_num(c['sin_salon']),
        ])
    t1_data.append([
        Paragraph('<b>Total consolidado</b>', st_cell_b),
        _fmt_num(ctx['total_profs_con_carga']),
        _fmt_num(ctx['total_cursos_asig']),
        _fmt_num(ctx['total_bloques']),
        _fmt_num(ctx['total_horas_aula']),
        '100,0 %' if ctx['total_horas_aula'] > 0 else '0,0 %',
        _fmt_num(ctx['asig_sin_salon']),
    ])
    t1 = Table(t1_data, colWidths=[5.1 * cm, 2.0 * cm, 1.8 * cm, 1.9 * cm, 2.4 * cm, 2.2 * cm, 2.1 * cm], repeatRows=1)
    t1_style = _estilo_tabla_editorial(7, cols_der=[1, 2, 3, 4, 5, 6])
    t1_style.add('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold')
    t1_style.add('BACKGROUND', (0, -1), (-1, -1), VERDE_BG_TH)
    t1.setStyle(t1_style)
    el.append(t1)
    el.append(Spacer(1, 7))

    el.append(Paragraph(
        f"En el periodo <b>{ctx['periodo_lbl']}</b> se registran <b>{_fmt_num(ctx['total_horas_aula'])} horas aula</b> y "
        f"<b>{_fmt_num(ctx['total_horas_otras'])} horas de otras actividades</b>, para un gran total de "
        f"<b>{_fmt_num(ctx['total_horas_global'])} horas semanales</b> distribuidas en la planta docente. "
        f"Respecto a los espacios físicos, <b>{_fmt_num(ctx['asig_aulas'] + ctx['asig_labs'])} bloques</b> "
        f"({_fmt_pct(ctx['asig_aulas'] + ctx['asig_labs'], ctx['total_bloques'])}) cuentan con aula o laboratorio asignado y "
        f"<b>{_fmt_num(ctx['asig_sin_salon'])} bloques</b> ({_fmt_pct(ctx['asig_sin_salon'], ctx['total_bloques'])}) "
        f"se encuentran pendientes de salón (<i>Por asignar</i>).",
        st_body,
    ))

    # Figura 1: Proporción Horas Aula vs Otras Actividades
    el.append(KeepTogether([
        Paragraph('Figura 1. Distribución porcentual entre horas aula y horas de otras actividades', st_cap),
        _dibujar_barra_proporcion('Horas Aula', ctx['total_horas_aula'], 'Otras Actividades', ctx['total_horas_otras'], width=doc.width),
        Spacer(1, 6),
    ]))

    # Figura 2: Distribución por día de la semana
    el.append(KeepTogether([
        Paragraph('Figura 2. Distribución de horas aula por día de la semana', st_cap),
        _dibujar_barras_verticales(ctx['por_dia'], 'nombre', 'horas', sufijo=' h', width=doc.width, height=4.8 * cm),
        Spacer(1, 6),
    ]))

    # =========================================================================
    # 3. RESULTADOS POR PROGRAMA ACADÉMICO
    # =========================================================================
    el.append(Paragraph('3. Resultados por programa académico', st_sec))
    el.append(KeepTogether([
        Paragraph('Figura 3. Horas aula asignadas por programa académico (top 12)', st_cap),
        _dibujar_barras_horizontales(ctx['por_programa'], 'nombre', 'horas', sufijo=' h', width=doc.width, max_items=12),
        Spacer(1, 6),
    ]))

    if ctx['por_programa']:
        top_p = ctx['por_programa'][:3]
        top_txt = ', '.join(f"<b>{p['nombre']}</b> ({_fmt_num(p['horas'])} h)" for p in top_p)
        el.append(Paragraph(
            f"Los programas con mayor volumen de horas académicas orientadas por el Departamento son {top_txt}. "
            f"En la Tabla 2 se resume la cobertura de cursos, bloques, fusiones y estudiantes proyectados por programa.",
            st_body,
        ))
        el.append(Paragraph('Tabla 2. Consolidado de asignación académica por programa', st_cap))
        t2_data = [['Programa académico', 'Cursos', 'Bloques', 'Fusionados', 'Horas Aula', '% Horas', 'Est. Proy.']]
        for p in ctx['por_programa'][:15]:
            t2_data.append([
                Paragraph(p['nombre'], st_cell),
                _fmt_num(p['cursos']),
                _fmt_num(p['bloques']),
                _fmt_num(p['fusionados']),
                _fmt_num(p['horas']),
                _fmt_pct(p['horas'], ctx['total_horas_aula']),
                _fmt_num(p['estudiantes']),
            ])
        t2 = Table(t2_data, colWidths=[6.2 * cm, 1.6 * cm, 1.7 * cm, 2.0 * cm, 2.2 * cm, 1.9 * cm, 1.9 * cm], repeatRows=1)
        t2.setStyle(_estilo_tabla_editorial(7, cols_der=[1, 2, 3, 4, 5, 6]))
        el.append(t2)
        el.append(Spacer(1, 6))

    # =========================================================================
    # 4. RESULTADOS POR SEMESTRE Y JORNADA
    # =========================================================================
    el.append(Paragraph('4. Resultados por semestre y jornada horaria', st_sec))
    el.append(KeepTogether([
        Paragraph('Figura 4. Distribución de horas aula por semestre académico', st_cap),
        _dibujar_barras_verticales(ctx['por_semestre'], 'label', 'horas', sufijo=' h', width=doc.width, height=4.8 * cm),
        Spacer(1, 6),
    ]))

    if ctx['por_jornada']:
        el.append(Paragraph('Tabla 3. Distribución de bloques y horas por jornada horaria', st_cap))
        t3_data = [['Jornada horaria', 'Bloques', '% Bloques', 'Horas Aula', '% Horas']]
        for j in ctx['por_jornada']:
            t3_data.append([
                Paragraph(j['nombre'], st_cell),
                _fmt_num(j['bloques']),
                _fmt_pct(j['bloques'], ctx['total_bloques']),
                _fmt_num(j['horas']),
                _fmt_pct(j['horas'], ctx['total_horas_aula']),
            ])
        t3 = Table(t3_data, colWidths=[7.3 * cm, 2.4 * cm, 2.6 * cm, 2.6 * cm, 2.6 * cm], repeatRows=1)
        t3.setStyle(_estilo_tabla_editorial(5, cols_der=[1, 2, 3, 4]))
        el.append(t3)
        el.append(Spacer(1, 6))

    # =========================================================================
    # 5. RESULTADOS POR PROFESOR Y CARGA HORARIA
    # =========================================================================
    el.append(Paragraph('5. Carga horaria por profesor y funciones adicionales', st_sec))
    el.append(KeepTogether([
        Paragraph('Figura 5. Profesores con mayor carga semanal total (Horas Aula + Otras Actividades)', st_cap),
        _dibujar_barras_apiladas_profesores(ctx['top_profesores_mayor'], width=doc.width),
        Spacer(1, 6),
    ]))

    if ctx['top_profesores_mayor']:
        el.append(Paragraph('Tabla 4. Profesores con mayor carga horaria semanal consolidada', st_cap))
        t4_data = [['Profesor', 'Área', 'Vinc.', 'Cursos', 'H. Aula', 'H. Otras', 'Total H.']]
        for p in ctx['top_profesores_mayor']:
            t4_data.append([
                Paragraph(p['nombre'], st_cell),
                Paragraph(_trunc(p['area'], 22), st_cell),
                p['vinculacion'],
                _fmt_num(p['cursos']),
                _fmt_num(p['horas_aula']),
                _fmt_num(p['horas_otras']),
                _fmt_num(p['total_horas']),
            ])
        t4 = Table(t4_data, colWidths=[5.1 * cm, 3.6 * cm, 2.0 * cm, 1.4 * cm, 1.8 * cm, 1.8 * cm, 1.8 * cm], repeatRows=1)
        t4.setStyle(_estilo_tabla_editorial(7, cols_der=[3, 4, 5, 6]))
        el.append(t4)
        el.append(Spacer(1, 6))

    if ctx['profesores_menor_24']:
        el.append(Paragraph(
            f"Se identificaron <b>{_fmt_num(ctx['total_menor_24'])} profesores</b> con carga en aula inferior a 24 horas semanales, "
            f"lo cual constituye disponibilidad potencial para atender nuevos grupos, reemplazos o cursos transversales.",
            st_body,
        ))
        el.append(Paragraph('Tabla 5. Profesores con menor carga en aula (< 24 h semanales)', st_cap))
        t5_data = [['Profesor', 'Área', 'Vinc.', 'H. Aula', 'H. Otras', 'Total H.', 'Disp. 40h']]
        for p in ctx['profesores_menor_24']:
            disp_40 = max(Decimal('0.00'), Decimal('40.00') - p['total_horas'])
            t5_data.append([
                Paragraph(p['nombre'], st_cell),
                Paragraph(_trunc(p['area'], 22), st_cell),
                p['vinculacion'],
                _fmt_num(p['horas_aula']),
                _fmt_num(p['horas_otras']),
                _fmt_num(p['total_horas']),
                _fmt_num(disp_40),
            ])
        t5 = Table(t5_data, colWidths=[5.0 * cm, 3.5 * cm, 2.0 * cm, 1.7 * cm, 1.7 * cm, 1.8 * cm, 1.8 * cm], repeatRows=1)
        t5.setStyle(_estilo_tabla_editorial(7, cols_der=[3, 4, 5, 6]))
        el.append(t5)
        el.append(Spacer(1, 6))

    # =========================================================================
    # 6. ESPACIOS FÍSICOS Y DISPONIBILIDAD
    # =========================================================================
    el.append(Paragraph('6. Uso y disponibilidad de aulas y laboratorios', st_sec))
    el.append(Paragraph(
        f"El inventario activo comprende <b>{_fmt_num(ctx['total_aulas_cat'])} aulas</b> y "
        f"<b>{_fmt_num(ctx['total_labs_cat'])} laboratorios</b> "
        f"({_fmt_num(ctx['esp_parcial'])} configurados con disponibilidad por franjas y "
        f"{_fmt_num(ctx['esp_no_disp'])} marcados como no disponibles). "
        f"De los bloques programados, {_fmt_num(ctx['asig_aulas'])} se dictan en aulas, "
        f"{_fmt_num(ctx['asig_labs'])} en laboratorios y {_fmt_num(ctx['asig_sin_salon'])} continúan sin espacio asignado.",
        st_body,
    ))
    if ctx['top_espacios']:
        el.append(Paragraph('Tabla 6. Espacios físicos con mayor ocupación semanal', st_cap))
        t6_data = [['Espacio físico', 'Tipo', 'Sede', 'Capacidad', 'Bloques', 'Horas/Sem']]
        for e in ctx['top_espacios']:
            t6_data.append([
                Paragraph(e['nombre'], st_cell),
                e['tipo'],
                Paragraph(e['sede'], st_cell),
                _fmt_num(e['cap']),
                _fmt_num(e['bloques']),
                _fmt_num(e['horas']),
            ])
        t6 = Table(t6_data, colWidths=[4.8 * cm, 2.5 * cm, 4.2 * cm, 2.0 * cm, 1.9 * cm, 2.1 * cm], repeatRows=1)
        t6.setStyle(_estilo_tabla_editorial(6, cols_der=[3, 4, 5]))
        el.append(t6)
        el.append(Spacer(1, 6))

    # =========================================================================
    # 7. CONCLUSIONES
    # =========================================================================
    el.append(Paragraph('7. Conclusiones', st_sec))
    conclusiones = [
        (
            f"Durante el periodo <b>{ctx['periodo_lbl']}</b> se programaron <b>{_fmt_num(ctx['total_bloques'])} bloques</b> "
            f"({ _fmt_num(ctx['total_horas_aula']) } h aula y { _fmt_num(ctx['total_horas_otras']) } h en otras actividades, "
            f"totalizando <b>{_fmt_num(ctx['total_horas_global'])} horas</b>) a cargo de {_fmt_num(ctx['total_profs_con_carga'])} profesores "
            f"en {_fmt_num(ctx['total_programas_asig'])} programas académicos."
        ),
        (
            f"La coordinación con mayor participación es <b>{ctx['por_coordinacion'][0]['nombre']}</b> "
            f"({_fmt_num(ctx['por_coordinacion'][0]['horas'])} h; {_fmt_pct(ctx['por_coordinacion'][0]['horas'], ctx['total_horas_aula'])})"
            if ctx['por_coordinacion']
            else "Aún no se registran asignaciones activas por coordinación para el periodo analizado."
        ) + (
            f", mientras que por programa sobresale <b>{ctx['por_programa'][0]['nombre']}</b> ({_fmt_num(ctx['por_programa'][0]['horas'])} h)."
            if ctx['por_programa'] else "."
        ),
        (
            f"Se mantienen <b>{_fmt_num(ctx['total_cruces'])} cruces de horario activos</b> y "
            f"<b>{_fmt_num(ctx['asig_sin_salon'])} bloques pendientes de asignación de salón</b>. "
            f"Adicionalmente, se optimizaron <b>{_fmt_num(ctx['total_fusionadas'])} bloques</b> mediante fusión de cursos entre programas."
        ),
    ]
    for i, c_txt in enumerate(conclusiones, 1):
        el.append(Paragraph(f"<b>{i}.</b> &nbsp;{c_txt}", st_item))

    # =========================================================================
    # 8. RECOMENDACIONES
    # =========================================================================
    el.append(Paragraph('8. Recomendaciones', st_sec))
    recomendaciones = []
    if ctx['asig_sin_salon'] > 0:
        recomendaciones.append(
            f"Priorizar la asignación de aula o laboratorio para los <b>{_fmt_num(ctx['asig_sin_salon'])} bloques</b> actualmente en estado "
            f"<i>Por asignar</i>, utilizando la matriz en tiempo real de Disponibilidad Aulas y Labs y la edición directa en el Reporte por Semestre."
        )
    if ctx['total_cruces'] > 0:
        recomendaciones.append(
            f"Resolver de manera inmediata los <b>{_fmt_num(ctx['total_cruces'])} cruces activos</b> detectados entre coordinaciones antes del inicio de clases."
        )
    else:
        recomendaciones.append(
            "Mantener el control global de cruces y disponibilidad de espacios en tiempo real para conservar en cero los solapamientos de docente, curso y salón."
        )
    if ctx['total_menor_24'] > 0:
        recomendaciones.append(
            f"Revisar en comité de coordinaciones la redistribución de nuevos grupos o reemplazos apoyándose en los "
            f"<b>{_fmt_num(ctx['total_menor_24'])} profesores</b> con menos de 24 horas aula, respetando el límite máximo de 40 horas totales."
        )
    if ctx['profs_provisionales'] > 0:
        recomendaciones.append(
            f"Hacer seguimiento a la contratación y actualización de datos reales de los <b>{_fmt_num(ctx['profs_provisionales'])} profesores provisionales</b> registrados."
        )
    recomendaciones.append(
        "Consolidar la proyección de estudiantes y las horas de otras actividades en el módulo de Funciones Adicionales para mantener actualizado el Formato de Proyección de Asignación Académica."
    )
    for i, r_txt in enumerate(recomendaciones, 1):
        el.append(Paragraph(f"<b>{i}.</b> &nbsp;{r_txt}", st_item))

    # Bloque de firma institucional (exacto al pie de página 10 de Informe..pdf)
    el.append(Spacer(1, 26))
    el.append(KeepTogether([
        HRFlowable(width=6.8 * cm, thickness=0.7, color=GRIS_TEXTO, hAlign='LEFT', spaceAfter=5),
        Paragraph(f"<b>{firmante}</b>", ParagraphStyle('FirmN', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=9.5, textColor=GRIS_TEXTO, leading=12)),
        Paragraph(
            'Jefe de Departamento de Ciencias Básicas, Sociales y Humanas',
            ParagraphStyle('FirmC', parent=styles['Normal'], fontName='Helvetica', fontSize=9.0, textColor=GRIS_SUB, leading=12),
        ),
    ]))

    def _canvas_factory(*args, **kwargs):
        return _InformeNumberedCanvas(
            *args,
            periodo_hdr=ctx['periodo_lbl'],
            titulo_corto='Informe de asignación académica',
            **kwargs,
        )

    doc.build(el, canvasmaker=_canvas_factory)
    buffer.seek(0)
    return buffer
