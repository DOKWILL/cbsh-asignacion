"""
Vistas del módulo Funciones Adicionales.

- Muestra cada profesor con todos sus cursos asignados (código, curso, semestre, créditos,
  programa, grupo, malla, horario, franja horaria y horas de clase).
- Permite ingresar N° de estudiantes proyectados por curso, horas para otras actividades
  y descripción de la actividad.
- Valida estrictamente que Horas de clase + Horas de otras actividades <= 40 horas semanales.
- Genera reportes web, Excel y PDF individuales por profesor y general de todos los profesores
  con totales finales de Horas Aula y Horas Otras Actividades.
"""
import io
from decimal import Decimal, InvalidOperation
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.contrib import messages
from django.db import transaction

from apps.auth_app.decorators import login_required_custom, funciones_adicionales_required
from apps.auth_app.models import ConfiguracionSistema
from apps.profesores.models import Profesor
from apps.asignaciones.models import Asignacion
from apps.asignaciones.views import DIAS_SEMANA_ORDEN
from .models import ProyeccionAsignacion, FuncionAdicional, MAX_HORAS_SEMANALES
from .excel_generator import (
    generar_excel_funciones_general,
    generar_excel_funciones_profesor,
    _fechas_por_periodo,
    _num_limpio,
    _lineamiento_profesor,
)
from .pdf_generator import generar_pdf_funciones_general, generar_pdf_funciones_profesor


DIA_ORDEN_IDX = {k: i for i, (k, _) in enumerate(DIAS_SEMANA_ORDEN)}


def _resolver_periodo(request):
    """Obtiene el periodo seleccionado en query string o el periodo activo configurado."""
    periodo_activo = ConfiguracionSistema.get_periodo_activo()
    if 'periodo' in request.GET:
        return request.GET.get('periodo', '').strip() or periodo_activo
    return periodo_activo


def _periodos_disponibles(periodo_actual):
    periodos = set(
        Asignacion.objects.values_list('periodo', flat=True).distinct()
    ) | set(
        FuncionAdicional.objects.values_list('periodo', flat=True).distinct()
    )
    if periodo_actual:
        periodos.add(periodo_actual)
    return sorted(p for p in periodos if p)


def construir_datos_profesor(profesor, periodo, coordinacion=''):
    """Construye la estructura completa de cursos, horas aula y funciones adicionales de un profesor."""
    asigs_qs = Asignacion.objects.filter(
        profesor=profesor,
        periodo=periodo,
        activa=True,
    ).select_related('materia', 'materia__programa', 'espacio', 'espacio__sede', 'proyeccion')
    if coordinacion:
        asigs_qs = asigs_qs.filter(area_coordinacion=coordinacion)
    asigs = list(asigs_qs)
    asigs.sort(key=lambda a: (DIA_ORDEN_IDX.get(a.dia_semana, 99), a.hora_inicio))

    cursos = []
    horas_clase = Decimal('0.00')
    total_estudiantes = 0

    for a in asigs:
        horas_curso = a.horas_academicas()
        horas_clase += horas_curso
        try:
            est_proy = a.proyeccion.estudiantes_proyectados
        except ProyeccionAsignacion.DoesNotExist:
            est_proy = 0
        total_estudiantes += est_proy

        cursos.append({
            'asignacion': a,
            'codigo': a.materia.codigo,
            'nombre': a.materia.nombre,
            'semestre': a.materia.semestre,
            'creditos': a.materia.creditos,
            'programa': a.materia.programa.nombre if a.materia.programa else '-',
            'grupo': a.grupo or '-',
            'malla': a.materia.tipo_malla or '-',
            'horario': a.horario_display(),
            'espacio': a.espacio_display,
            'franja': a.jornada_nombre,
            'particularidad': a.jornada_particularidad,
            'jornada_badge': a.jornada_badge_class,
            'horas_curso': horas_curso,
            'horas_curso_txt': _num_limpio(horas_curso),
            'duracion_texto': a.duracion_display(),
            'estudiantes_proyectados': est_proy,
        })

    horas_clase = horas_clase.quantize(Decimal('0.01'))
    funcion = FuncionAdicional.objects.filter(profesor=profesor, periodo=periodo).first()
    horas_otras = funcion.horas_otras_actividades if funcion else Decimal('0.00')
    descripcion = funcion.descripcion_actividad if funcion else ''
    total_horas = (horas_clase + horas_otras).quantize(Decimal('0.01'))
    tiene_otras = (horas_otras > Decimal('0.00')) or bool((descripcion or '').strip())
    rowspan_formato = len(cursos) + (1 if (cursos and tiene_otras) else 0) if cursos else 1

    return {
        'profesor': profesor,
        'periodo': periodo,
        'cursos': cursos,
        'num_cursos': len(cursos),
        'horas_clase': horas_clase,
        'horas_otras': horas_otras,
        'horas_otras_txt': _num_limpio(horas_otras),
        'total_horas': total_horas,
        'total_horas_txt': _num_limpio(total_horas),
        'descripcion_actividad': descripcion,
        'tiene_otras': tiene_otras,
        'rowspan_formato': rowspan_formato,
        'lineamiento': _lineamiento_profesor(profesor),
        'total_estudiantes': total_estudiantes,
        'excede_limite': total_horas > MAX_HORAS_SEMANALES,
        'disponible_40': max(Decimal('0.00'), (MAX_HORAS_SEMANALES - total_horas).quantize(Decimal('0.01'))),
    }


def construir_datos_generales(periodo, area='', coordinacion=''):
    """Construye el consolidado de todos los profesores activos con totales generales."""
    profesores_qs = Profesor.objects.filter(activo=True).order_by('nombres')
    if area:
        profesores_qs = profesores_qs.filter(area=area)
    if coordinacion:
        profesores_qs = profesores_qs.filter(
            asignaciones__periodo=periodo,
            asignaciones__activa=True,
            asignaciones__area_coordinacion=coordinacion,
        ).distinct()

    resumen = []
    tot_horas_aula = Decimal('0.00')
    tot_horas_otras = Decimal('0.00')
    tot_estudiantes = 0
    tot_cursos = 0

    for prof in profesores_qs:
        info = construir_datos_profesor(prof, periodo, coordinacion=coordinacion)
        resumen.append(info)
        tot_horas_aula += info['horas_clase']
        tot_horas_otras += info['horas_otras']
        tot_estudiantes += info['total_estudiantes']
        tot_cursos += info['num_cursos']

    totales = {
        'total_profesores': len(resumen),
        'total_cursos': tot_cursos,
        'total_estudiantes': tot_estudiantes,
        'horas_aula': tot_horas_aula.quantize(Decimal('0.01')),
        'horas_otras': tot_horas_otras.quantize(Decimal('0.01')),
        'total_horas': (tot_horas_aula + tot_horas_otras).quantize(Decimal('0.01')),
    }
    return resumen, totales


@login_required_custom
def lista_profesores(request):
    """Listado principal de Funciones Adicionales por profesor."""
    periodo = _resolver_periodo(request)
    area = request.GET.get('area', '').strip()
    coordinacion = request.GET.get('coordinacion', '').strip()

    resumen, totales = construir_datos_generales(periodo, area=area, coordinacion=coordinacion)
    periodos = _periodos_disponibles(periodo)

    return render(request, 'funciones_adicionales/lista.html', {
        'resumen': resumen,
        'totales': totales,
        'periodo': periodo,
        'periodos': sorted(periodos, reverse=True),
        'area_filtro': area,
        'coordinacion_filtro': coordinacion,
        'areas': Profesor.AREA_CHOICES,
        'coordinaciones': Asignacion.AREA_CHOICES,
        'max_horas': MAX_HORAS_SEMANALES,
    })


@funciones_adicionales_required
def gestionar_profesor(request, profesor_id):
    """Gestionar proyección de estudiantes, horas de otras actividades y descripción de un profesor."""
    profesor = get_object_or_404(Profesor, pk=profesor_id)
    periodo = _resolver_periodo(request)
    if request.method == 'POST' and request.POST.get('periodo'):
        periodo = request.POST.get('periodo').strip()

    info = construir_datos_profesor(profesor, periodo)
    periodos = _periodos_disponibles(periodo)
    error_validacion = ''

    if request.method == 'POST':
        horas_otras_raw = request.POST.get('horas_otras_actividades', '0').strip().replace(',', '.')
        descripcion = request.POST.get('descripcion_actividad', '').strip()

        try:
            horas_otras = Decimal(horas_otras_raw or '0').quantize(Decimal('0.01'))
        except (InvalidOperation, ValueError):
            horas_otras = None

        if horas_otras is None or horas_otras < Decimal('0.00'):
            error_validacion = 'Ingrese un valor numérico válido (mayor o igual a 0) para las horas de otras actividades.'
        else:
            # Leer N° de estudiantes proyectados por asignación
            proyecciones_vals = {}
            error_est = ''
            for c in info['cursos']:
                asig_id = c['asignacion'].pk
                raw_est = request.POST.get(f'est_{asig_id}', '0').strip()
                try:
                    val_est = int(raw_est or '0')
                    if val_est < 0:
                        raise ValueError()
                    proyecciones_vals[c['asignacion']] = val_est
                except ValueError:
                    error_est = f"El N° de estudiantes proyectados del curso {c['codigo']} debe ser un número entero mayor o igual a 0."
                    break

            if error_est:
                error_validacion = error_est
            else:
                total_nuevo = (info['horas_clase'] + horas_otras).quantize(Decimal('0.01'))
                if total_nuevo > MAX_HORAS_SEMANALES:
                    error_validacion = (
                        f"No se puede guardar: la suma de horas ({info['horas_clase']} h de clase + "
                        f"{horas_otras} h de otras actividades = {total_nuevo} h) supera el máximo permitido de 40 horas."
                    )
                else:
                    with transaction.atomic():
                        for asig_obj, cant_est in proyecciones_vals.items():
                            ProyeccionAsignacion.objects.update_or_create(
                                asignacion=asig_obj,
                                defaults={'estudiantes_proyectados': cant_est},
                            )
                        FuncionAdicional.objects.update_or_create(
                            profesor=profesor,
                            periodo=periodo,
                            defaults={
                                'horas_otras_actividades': horas_otras,
                                'descripcion_actividad': descripcion,
                                'actualizado_por': request.user,
                            },
                        )
                    messages.success(
                        request,
                        f'Funciones adicionales de "{profesor.nombres}" guardadas correctamente '
                        f'(Total: {total_nuevo} h / 40 h).'
                    )
                    return redirect(f"{request.path}?periodo={periodo}")

        # Si hubo error, mantener los valores digitados en pantalla
        if horas_otras is not None:
            info['horas_otras'] = horas_otras
            info['total_horas'] = (info['horas_clase'] + horas_otras).quantize(Decimal('0.01'))
            info['excede_limite'] = info['total_horas'] > MAX_HORAS_SEMANALES
        info['descripcion_actividad'] = descripcion
        for c in info['cursos']:
            raw_est = request.POST.get(f"est_{c['asignacion'].pk}")
            if raw_est is not None and raw_est.isdigit():
                c['estudiantes_proyectados'] = int(raw_est)

    return render(request, 'funciones_adicionales/gestionar_profesor.html', {
        'info': info,
        'profesor': profesor,
        'periodo': periodo,
        'periodos': sorted(periodos, reverse=True),
        'error_validacion': error_validacion,
        'max_horas': MAX_HORAS_SEMANALES,
    })


@login_required_custom
def reporte_general(request):
    """Vista previa del reporte general de Funciones Adicionales de todos los profesores."""
    periodo = _resolver_periodo(request)
    area = request.GET.get('area', '').strip()
    coordinacion = request.GET.get('coordinacion', '').strip()
    resumen, totales = construir_datos_generales(periodo, area=area, coordinacion=coordinacion)
    periodos = _periodos_disponibles(periodo)

    f_ini, f_fin = _fechas_por_periodo(periodo)
    return render(request, 'funciones_adicionales/reporte_general.html', {
        'resumen': resumen,
        'totales': totales,
        'periodo': periodo,
        'periodos': sorted(periodos, reverse=True),
        'area_filtro': area,
        'coordinacion_filtro': coordinacion,
        'coordinacion_label': dict(Asignacion.AREA_CHOICES).get(coordinacion, '') if coordinacion else '',
        'area_label': dict(Profesor.AREA_CHOICES).get(area, '') if area else '',
        'fecha_inicio_periodo': f_ini,
        'fecha_fin_periodo': f_fin,
        'areas': Profesor.AREA_CHOICES,
        'coordinaciones': Asignacion.AREA_CHOICES,
    })


@login_required_custom
def reporte_profesor(request, profesor_id):
    """Vista previa del reporte individual de Funciones Adicionales de un profesor."""
    profesor = get_object_or_404(Profesor, pk=profesor_id)
    periodo = _resolver_periodo(request)
    coordinacion = request.GET.get('coordinacion', '').strip()
    info = construir_datos_profesor(profesor, periodo, coordinacion=coordinacion)
    periodos = _periodos_disponibles(periodo)

    return render(request, 'funciones_adicionales/reporte_profesor.html', {
        'info': info,
        'profesor': profesor,
        'periodo': periodo,
        'coordinacion_filtro': coordinacion,
        'coordinaciones': Asignacion.AREA_CHOICES,
        'periodos': sorted(periodos, reverse=True),
    })


@login_required_custom
def descargar_general_excel(request):
    periodo = _resolver_periodo(request)
    area = request.GET.get('area', '').strip()
    coordinacion = request.GET.get('coordinacion', '').strip()
    resumen, totales = construir_datos_generales(periodo, area=area, coordinacion=coordinacion)
    filtros_txt = f"Periodo: {periodo}"
    if coordinacion:
        filtros_txt += f" | Coordinación: {dict(Asignacion.AREA_CHOICES).get(coordinacion, coordinacion)}"
    if area:
        filtros_txt += f" | Área: {dict(Profesor.AREA_CHOICES).get(area, area)}"

    buffer = io.BytesIO()
    generar_excel_funciones_general(resumen, totales, periodo_texto=periodo, filtros_texto=filtros_txt, buffer=buffer)
    content = buffer.getvalue()

    sufijo_coord = f"_{coordinacion}" if coordinacion else ""
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="Funciones_Adicionales_General_{periodo}{sufijo_coord}.xlsx"'
    response['Content-Length'] = len(content)
    return response


@login_required_custom
def descargar_general_pdf(request):
    periodo = _resolver_periodo(request)
    area = request.GET.get('area', '').strip()
    coordinacion = request.GET.get('coordinacion', '').strip()
    resumen, totales = construir_datos_generales(periodo, area=area, coordinacion=coordinacion)
    filtros_txt = f"Periodo: {periodo}"
    if coordinacion:
        filtros_txt += f" | Coordinación: {dict(Asignacion.AREA_CHOICES).get(coordinacion, coordinacion)}"
    if area:
        filtros_txt += f" | Área: {dict(Profesor.AREA_CHOICES).get(area, area)}"

    buffer = io.BytesIO()
    generar_pdf_funciones_general(resumen, totales, periodo_texto=periodo, filtros_texto=filtros_txt, buffer=buffer)
    content = buffer.getvalue()

    sufijo_coord = f"_{coordinacion}" if coordinacion else ""
    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="Funciones_Adicionales_General_{periodo}{sufijo_coord}.pdf"'
    response['Content-Length'] = len(content)
    return response


@login_required_custom
def descargar_profesor_excel(request, profesor_id):
    profesor = get_object_or_404(Profesor, pk=profesor_id)
    periodo = _resolver_periodo(request)
    coordinacion = request.GET.get('coordinacion', '').strip()
    info = construir_datos_profesor(profesor, periodo, coordinacion=coordinacion)

    buffer = io.BytesIO()
    generar_excel_funciones_profesor(info, buffer=buffer)
    content = buffer.getvalue()

    safe_doc = profesor.identificacion.replace(' ', '_')
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="Funciones_Adicionales_{safe_doc}_{periodo}.xlsx"'
    response['Content-Length'] = len(content)
    return response


@login_required_custom
def descargar_profesor_pdf(request, profesor_id):
    profesor = get_object_or_404(Profesor, pk=profesor_id)
    periodo = _resolver_periodo(request)
    coordinacion = request.GET.get('coordinacion', '').strip()
    info = construir_datos_profesor(profesor, periodo, coordinacion=coordinacion)

    buffer = io.BytesIO()
    generar_pdf_funciones_profesor(info, buffer=buffer)
    content = buffer.getvalue()

    safe_doc = profesor.identificacion.replace(' ', '_')
    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="Funciones_Adicionales_{safe_doc}_{periodo}.pdf"'
    response['Content-Length'] = len(content)
    return response
