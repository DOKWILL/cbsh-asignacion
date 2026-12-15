"""
Vistas del módulo de Reportes.

Permite:
- Consultar y filtrar el reporte general de todas las asignaciones
- Descargar el reporte general en Excel (.xlsx) o PDF (.pdf)
- Consultar y descargar el horario individual por profesor en Excel (.xlsx) o PDF (.pdf)
"""
import io
from django.db.models import Q
from django.shortcuts import render, get_object_or_404
from django.http import HttpResponse

from apps.asignaciones.models import Asignacion
from apps.asignaciones.jornadas import JORNADA_FILTER_CHOICES, JORNADAS_BY_CODE
from apps.asignaciones.views import calcular_horas_asignaciones
from apps.profesores.models import Profesor
from apps.materias.models import Materia, Programa
from apps.espacios.models import Sede, EspacioFisico
from apps.funciones_adicionales.models import FuncionAdicional
from apps.auth_app.decorators import login_required_custom
from .excel_generator import (
    generar_excel_general,
    generar_excel_horario_profesor,
    generar_excel_horario_programa,
    generar_excel_horarios_todos_profesores,
    generar_excel_consolidado_profesores,
)
from .pdf_generator import (
    generar_pdf_general,
    generar_pdf_horario_profesor,
    generar_pdf_horario_programa,
    generar_pdf_consolidado_profesores,
)


def _filtrar_asignaciones_reporte(request):
    """Aplica los filtros de query string y retorna queryset + descripción legible."""
    periodo = request.GET.get('periodo', '').strip()
    area = request.GET.get('area', '').strip()
    profesor_id = request.GET.get('profesor', '').strip()
    sede_id = request.GET.get('sede', '').strip()
    tipo_espacio = request.GET.get('tipo_espacio', '').strip()
    dia = request.GET.get('dia', '').strip()
    jornada = request.GET.get('jornada', '').strip()
    malla = request.GET.get('malla', '').strip()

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
    if tipo_espacio == 'por_asignar':
        qs = qs.filter(espacio__isnull=True)
        partes.append('Tipo espacio: Por asignar')
    elif tipo_espacio:
        qs = qs.filter(espacio__tipo=tipo_espacio)
        tipo_label = dict(EspacioFisico.TIPO_CHOICES).get(tipo_espacio, tipo_espacio)
        partes.append(f'Tipo espacio: {tipo_label}')
    if dia:
        qs = qs.filter(dia_semana=dia)
        dia_label = dict(Asignacion.DIA_CHOICES).get(dia, dia)
        partes.append(f'Día: {dia_label}')
    if malla:
        qs = qs.filter(materia__tipo_malla=malla)
        partes.append(f'Malla: {malla}')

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
        'malla': malla,
    }
    return asignaciones, filtros_texto, filtros_dict


@login_required_custom
def panel_reportes(request):
    """Panel general de reportes con filtros y accesos a descarga Excel / PDF."""
    asignaciones, filtros_texto, filtros = _filtrar_asignaciones_reporte(request)

    periodos = list(
        Asignacion.objects.values_list('periodo', flat=True).distinct().order_by('-periodo')
    )
    mallas = list(
        Materia.objects.exclude(tipo_malla='').values_list('tipo_malla', flat=True).distinct().order_by('tipo_malla')
    )
    profesores = Profesor.objects.filter(activo=True).order_by('nombres')
    programas = Programa.objects.filter(activo=True).order_by('nombre')
    sedes = Sede.objects.filter(activa=True).order_by('nombre')

    return render(request, 'reportes/panel_reportes.html', {
        'asignaciones': asignaciones,
        'filtros_texto': filtros_texto,
        'filtros': filtros,
        'query_string': request.GET.urlencode(),
        'periodos': periodos,
        'mallas': mallas,
        'profesores': profesores,
        'programas': programas,
        'profesores_areas': Profesor.AREA_CHOICES,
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


def _datos_consolidado_profesores(request):
    """Obtiene la lista de profesores (con carga horaria) filtrada opcionalmente por área."""
    area = request.GET.get('area', '').strip()
    qs = Profesor.objects.all().order_by('nombres')
    if area:
        qs = qs.filter(area=area)
        area_lbl = dict(Profesor.AREA_CHOICES).get(area, area)
        filtros_texto = f'Área: {area_lbl}'
    else:
        filtros_texto = 'Todos los profesores registrados'

    datos = []
    for p in qs:
        asigs = list(Asignacion.objects.filter(profesor=p, activa=True))
        h, m, _ = calcular_horas_asignaciones(asigs)
        datos.append({
            'profesor': p,
            'bloques': len(asigs),
            'horas': h,
            'minutos': m,
        })
    return datos, filtros_texto


@login_required_custom
def descargar_horarios_todos_profesores_excel(request):
    """Descarga un libro Excel con los horarios de todos los profesores, una hoja por cada profesor."""
    periodo = request.GET.get('periodo', '').strip()
    area = request.GET.get('area', '').strip()
    solo_con_carga = request.GET.get('solo_con_carga', '') == '1'

    profs_qs = Profesor.objects.filter(activo=True).order_by('nombres')
    filtros_partes = []
    if periodo:
        filtros_partes.append(f'Periodo: {periodo}')
    if area:
        profs_qs = profs_qs.filter(area=area)
        filtros_partes.append(f'Área: {dict(Profesor.AREA_CHOICES).get(area, area)}')
    if solo_con_carga:
        filtros_partes.append('Solo profesores con clases o funciones registradas')

    asigs_qs = Asignacion.objects.filter(activa=True).select_related(
        'materia', 'materia__programa', 'espacio', 'espacio__sede', 'profesor'
    )
    if periodo:
        asigs_qs = asigs_qs.filter(periodo=periodo)
    asigs_por_prof = {}
    for a in asigs_qs:
        asigs_por_prof.setdefault(a.profesor_id, []).append(a)

    funcs_qs = FuncionAdicional.objects.all()
    if periodo:
        funcs_qs = funcs_qs.filter(periodo=periodo)
    otras_por_prof = {}
    desc_por_prof = {}
    for f in funcs_qs:
        otras_por_prof[f.profesor_id] = otras_por_prof.get(f.profesor_id, 0) + f.horas_otras_actividades
        if f.descripcion_actividad:
            desc_por_prof[f.profesor_id] = f.descripcion_actividad

    profesores_datos = []
    for p in profs_qs:
        asigs = asigs_por_prof.get(p.pk, [])
        h_otras = otras_por_prof.get(p.pk, 0)
        desc_otras = desc_por_prof.get(p.pk, '')
        if solo_con_carga and not asigs and not h_otras:
            continue
        profesores_datos.append({
            'profesor': p,
            'asignaciones': asigs,
            'horas_otras': h_otras,
            'descripcion_otras': desc_otras,
        })

    periodo_texto = periodo if periodo else 'Todos los periodos'
    filtros_texto = ' | '.join(filtros_partes) if filtros_partes else 'Todos los profesores activos'

    buffer = io.BytesIO()
    generar_excel_horarios_todos_profesores(
        profesores_datos,
        periodo_texto=periodo_texto,
        filtros_texto=filtros_texto,
        buffer=buffer,
    )
    content = buffer.getvalue()

    sufijo = f'_{periodo}' if periodo else '_General'
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="Horarios_Todos_Profesores{sufijo}.xlsx"'
    response['Content-Length'] = len(content)
    return response


@login_required_custom
def descargar_consolidado_profesores_excel(request):
    datos, filtros_texto = _datos_consolidado_profesores(request)
    buffer = io.BytesIO()
    generar_excel_consolidado_profesores(datos, filtros_texto=filtros_texto, buffer=buffer)
    content = buffer.getvalue()

    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="Consolidado_Profesores_CBSH.xlsx"'
    response['Content-Length'] = len(content)
    return response


@login_required_custom
def descargar_consolidado_profesores_pdf(request):
    datos, filtros_texto = _datos_consolidado_profesores(request)
    buffer = io.BytesIO()
    generar_pdf_consolidado_profesores(datos, filtros_texto=filtros_texto, buffer=buffer)
    content = buffer.getvalue()

    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="Consolidado_Profesores_CBSH.pdf"'
    response['Content-Length'] = len(content)
    return response


def _datos_horario_programa(request, programa_id):
    """Retorna (programa, asignaciones, periodo_texto) incluyendo cursos propios y fusionados."""
    programa = get_object_or_404(Programa, pk=programa_id)
    periodo = request.GET.get('periodo', '').strip()
    malla = request.GET.get('malla', '').strip()
    semestre = request.GET.get('semestre', '').strip()

    qs = Asignacion.objects.filter(activa=True).filter(
        Q(materia__programa=programa) | Q(materias_fusionadas__programa=programa)
    ).select_related(
        'profesor', 'materia', 'materia__programa', 'espacio', 'espacio__sede', 'creado_por'
    ).prefetch_related('materias_fusionadas__programa').distinct().order_by('hora_inicio')

    if periodo:
        qs = qs.filter(periodo=periodo)

    asignaciones = []
    for a in qs:
        ip = a.info_para_programa(programa.pk)
        cur = ip['curso_local']
        if malla and (cur.tipo_malla or '') != malla:
            continue
        if semestre and semestre.isdigit() and cur.semestre != int(semestre):
            continue
        asignaciones.append(a)

    partes_txt = [periodo if periodo else 'Todos los periodos']
    if malla:
        partes_txt.append(f'Malla: {malla}')
    if semestre:
        partes_txt.append(f'Semestre {semestre}')
    return programa, asignaciones, ' | '.join(partes_txt)


@login_required_custom
def descargar_programa_excel(request, programa_id):
    """Descarga los horarios de un Programa Académico en Excel (Hoja RESUMEN + 1 hoja por semestre)."""
    programa, asignaciones, periodo_texto = _datos_horario_programa(request, programa_id)
    buffer = io.BytesIO()
    generar_excel_horario_programa(programa, asignaciones, periodo_texto=periodo_texto, buffer=buffer)
    content = buffer.getvalue()

    nombre_limpio = ''.join(c if c.isalnum() or c in ' _-' else '_' for c in programa.nombre).strip().replace(' ', '_')
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="Horario_Programa_{nombre_limpio}.xlsx"'
    response['Content-Length'] = len(content)
    return response


@login_required_custom
def descargar_programa_pdf(request, programa_id):
    """Descarga los horarios de un Programa Académico en PDF horizontal (1 página por semestre)."""
    programa, asignaciones, periodo_texto = _datos_horario_programa(request, programa_id)
    buffer = io.BytesIO()
    generar_pdf_horario_programa(programa, asignaciones, periodo_texto=periodo_texto, buffer=buffer)
    content = buffer.getvalue()

    nombre_limpio = ''.join(c if c.isalnum() or c in ' _-' else '_' for c in programa.nombre).strip().replace(' ', '_')
    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="Horario_Programa_{nombre_limpio}.pdf"'
    response['Content-Length'] = len(content)
    return response
