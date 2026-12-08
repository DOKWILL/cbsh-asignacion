"""
Vistas del módulo de Reportes.

Permite:
- Consultar y filtrar el reporte general de todas las asignaciones
- Descargar el reporte general en Excel (.xlsx) o PDF (.pdf)
- Consultar y descargar el horario individual por profesor en Excel (.xlsx) o PDF (.pdf)
"""
import io
from django.shortcuts import render, get_object_or_404
from django.http import HttpResponse

from apps.asignaciones.models import Asignacion
from apps.asignaciones.jornadas import JORNADA_FILTER_CHOICES, JORNADAS_BY_CODE
from apps.profesores.models import Profesor
from apps.espacios.models import Sede, EspacioFisico
from apps.auth_app.decorators import login_required_custom
from .excel_generator import generar_excel_general, generar_excel_horario_profesor
from .pdf_generator import generar_pdf_general, generar_pdf_horario_profesor


def _filtrar_asignaciones_reporte(request):
    """Aplica los filtros de query string y retorna queryset + descripción legible."""
    periodo = request.GET.get('periodo', '').strip()
    area = request.GET.get('area', '').strip()
    profesor_id = request.GET.get('profesor', '').strip()
    sede_id = request.GET.get('sede', '').strip()
    tipo_espacio = request.GET.get('tipo_espacio', '').strip()
    dia = request.GET.get('dia', '').strip()
    jornada = request.GET.get('jornada', '').strip()

    qs = Asignacion.objects.filter(activa=True).select_related(
        'profesor', 'materia', 'materia__programa', 'espacio', 'espacio__sede', 'creado_por'
    )

    partes = []
    if periodo:
        qs = qs.filter(periodo=periodo)
        partes.append(f'Periodo: {periodo}')
    if area:
        qs = qs.filter(area_coordinacion=area)
        area_label = dict(Asignacion.AREA_CHOICES).get(area, area)
        partes.append(f'Coordinación: {area_label}')
    if profesor_id and profesor_id.isdigit():
        qs = qs.filter(profesor_id=int(profesor_id))
        prof_obj = Profesor.objects.filter(pk=int(profesor_id)).first()
        if prof_obj:
            partes.append(f'Profesor: {prof_obj.nombres}')
    if sede_id and sede_id.isdigit():
        qs = qs.filter(espacio__sede_id=int(sede_id))
        sede_obj = Sede.objects.filter(pk=int(sede_id)).first()
        if sede_obj:
            partes.append(f'Sede: {sede_obj.nombre}')
    if tipo_espacio:
        qs = qs.filter(espacio__tipo=tipo_espacio)
        tipo_label = dict(EspacioFisico.TIPO_CHOICES).get(tipo_espacio, tipo_espacio)
        partes.append(f'Tipo espacio: {tipo_label}')
    if dia:
        qs = qs.filter(dia_semana=dia)
        dia_label = dict(Asignacion.DIA_CHOICES).get(dia, dia)
        partes.append(f'Día: {dia_label}')

    asignaciones = list(qs)
    if jornada:
        asignaciones = [a for a in asignaciones if a.jornada_codigo == jornada]
        j_info = JORNADAS_BY_CODE.get(jornada)
        partes.append(f"Jornada: {j_info['nombre'] if j_info else jornada}")

    filtros_texto = ' | '.join(partes) if partes else 'Todas las asignaciones activas'
    filtros_dict = {
        'periodo': periodo,
        'area': area,
        'profesor': profesor_id,
        'sede': sede_id,
        'tipo_espacio': tipo_espacio,
        'dia': dia,
        'jornada': jornada,
    }
    return asignaciones, filtros_texto, filtros_dict


@login_required_custom
def panel_reportes(request):
    """Panel general de reportes con filtros y accesos a descarga Excel / PDF."""
    asignaciones, filtros_texto, filtros = _filtrar_asignaciones_reporte(request)

    periodos = list(
        Asignacion.objects.values_list('periodo', flat=True).distinct().order_by('-periodo')
    )
    profesores = Profesor.objects.filter(activo=True).order_by('nombres')
    sedes = Sede.objects.filter(activa=True).order_by('nombre')

    return render(request, 'reportes/panel_reportes.html', {
        'asignaciones': asignaciones,
        'filtros_texto': filtros_texto,
        'filtros': filtros,
        'query_string': request.GET.urlencode(),
        'periodos': periodos,
        'profesores': profesores,
        'sedes': sedes,
        'areas': Asignacion.AREA_CHOICES,
        'tipos_espacio': EspacioFisico.TIPO_CHOICES,
        'dias': Asignacion.DIA_CHOICES,
        'jornadas': JORNADA_FILTER_CHOICES,
    })


@login_required_custom
def descargar_general_excel(request):
    asignaciones, filtros_texto, _ = _filtrar_asignaciones_reporte(request)
    buffer = io.BytesIO()
    generar_excel_general(asignaciones, filtros_texto=filtros_texto, buffer=buffer)
    content = buffer.getvalue()

    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="Reporte_General_Asignaciones.xlsx"'
    response['Content-Length'] = len(content)
    return response


@login_required_custom
def descargar_general_pdf(request):
    asignaciones, filtros_texto, _ = _filtrar_asignaciones_reporte(request)
    buffer = io.BytesIO()
    generar_pdf_general(asignaciones, filtros_texto=filtros_texto, buffer=buffer)
    content = buffer.getvalue()

    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="Reporte_General_Asignaciones.pdf"'
    response['Content-Length'] = len(content)
    return response


@login_required_custom
def descargar_profesor_excel(request, profesor_id):
    profesor = get_object_or_404(Profesor, pk=profesor_id)
    periodo = request.GET.get('periodo', '').strip()
    qs = Asignacion.objects.filter(profesor=profesor, activa=True).select_related(
        'materia', 'materia__programa', 'espacio', 'espacio__sede'
    )
    if periodo:
        qs = qs.filter(periodo=periodo)
    periodo_texto = periodo if periodo else 'Todos los periodos'

    buffer = io.BytesIO()
    generar_excel_horario_profesor(profesor, list(qs), periodo_texto=periodo_texto, buffer=buffer)
    content = buffer.getvalue()

    safe_name = profesor.identificacion.replace(' ', '_')
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="Horario_Profesor_{safe_name}.xlsx"'
    response['Content-Length'] = len(content)
    return response


@login_required_custom
def descargar_profesor_pdf(request, profesor_id):
    profesor = get_object_or_404(Profesor, pk=profesor_id)
    periodo = request.GET.get('periodo', '').strip()
    qs = Asignacion.objects.filter(profesor=profesor, activa=True).select_related(
        'materia', 'materia__programa', 'espacio', 'espacio__sede'
    )
    if periodo:
        qs = qs.filter(periodo=periodo)
    periodo_texto = periodo if periodo else 'Todos los periodos'

    buffer = io.BytesIO()
    generar_pdf_horario_profesor(profesor, list(qs), periodo_texto=periodo_texto, buffer=buffer)
    content = buffer.getvalue()

    safe_name = profesor.identificacion.replace(' ', '_')
    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="Horario_Profesor_{safe_name}.pdf"'
    response['Content-Length'] = len(content)
    return response
