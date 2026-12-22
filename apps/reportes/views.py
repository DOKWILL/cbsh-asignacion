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
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_POST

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
    generar_excel_franjas_por_semestre,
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
    ).prefetch_related('materias_fusionadas__programa')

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
    espacios_activos = EspacioFisico.objects.filter(activo=True).select_related('sede').order_by('sede__nombre', 'tipo', 'nombre')
    semestres_db = set(Materia.objects.values_list('semestre', flat=True).distinct())
    semestres = sorted(semestres_db | set(range(1, 11)))

    return render(request, 'reportes/panel_reportes.html', {
        'asignaciones': asignaciones,
        'filtros_texto': filtros_texto,
        'filtros': filtros,
        'query_string': request.GET.urlencode(),
        'periodos': periodos,
        'mallas': mallas,
        'semestres': semestres,
        'profesores': profesores,
        'programas': programas,
        'profesores_areas': Profesor.AREA_CHOICES,
        'sedes': sedes,
        'espacios_activos': espacios_activos,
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


DIA_ORDEN_REPORTE = {
    'lunes': 1,
    'martes': 2,
    'miercoles': 3,
    'jueves': 4,
    'viernes': 5,
    'sabado': 6,
    'domingo': 7,
}


def _datos_franjas_por_semestre(request):
    """
    Agrupa las asignaciones activas por (Curso, Grupo, Periodo) filtradas por semestre
    (y opcionalmente programa, periodo, malla y coordinación), incluyendo cursos fusionados,
    para generar el reporte de Código, Nombre del curso, Grupo y Horario.
    """
    semestre = request.GET.get('semestre', '').strip()
    programa_id = request.GET.get('programa', '').strip()
    periodo = request.GET.get('periodo', '').strip()
    malla = request.GET.get('malla', '').strip()
    area = request.GET.get('area', '').strip()
    solo_fusionados = request.GET.get('solo_fusionados', '').strip() in ('1', 'true', 'on', 'si')

    qs = Asignacion.objects.filter(activa=True).select_related(
        'profesor', 'materia', 'materia__programa', 'espacio', 'espacio__sede'
    ).prefetch_related('materias_fusionadas__programa')

    partes = []
    sem_int = int(semestre) if semestre.isdigit() else None
    prog_int = int(programa_id) if programa_id.isdigit() else None

    if sem_int is not None:
        partes.append(f'Semestre: {sem_int}')
    if prog_int is not None:
        prog_obj = Programa.objects.filter(pk=prog_int).first()
        if prog_obj:
            partes.append(f'Programa: {prog_obj.nombre}')
    if periodo:
        qs = qs.filter(periodo=periodo)
        partes.append(f'Periodo: {periodo}')
    if area:
        qs = qs.filter(area_coordinacion=area)
        area_label = dict(Asignacion.AREA_CHOICES).get(area, area)
        partes.append(f'Coordinación: {area_label}')
    if malla:
        partes.append(f'Malla: {malla}')
    if solo_fusionados:
        partes.append('Solo grupos fusionados')

    agrupado = {}
    for a in qs:
        cursos_ef = [a.materia]
        vistos = {a.materia_id}
        for mf in a.materias_fusionadas.all():
            if mf.pk not in vistos:
                cursos_ef.append(mf)
                vistos.add(mf.pk)

        grupo_val = (a.grupo or 'T01').strip() or 'T01'
        grupo_key = grupo_val.upper()

        for cur in cursos_ef:
            if sem_int is not None and cur.semestre != sem_int:
                continue
            if prog_int is not None and cur.programa_id != prog_int:
                continue
            if malla and (cur.tipo_malla or '') != malla:
                continue

            otros_fusionados = [m for m in cursos_ef if m.pk != cur.pk]
            if solo_fusionados and not otros_fusionados:
                continue

            clave = (cur.pk, grupo_key, a.periodo)
            if clave not in agrupado:
                agrupado[clave] = {
                    'curso': cur,
                    'grupo': grupo_val,
                    'periodo': a.periodo,
                    'bloques': [],
                    'profesores': [],
                    'espacios': [],
                    'fusionados': [],
                }
            entry = agrupado[clave]
            entry['bloques'].append((
                DIA_ORDEN_REPORTE.get(a.dia_semana, 99),
                a.get_dia_semana_display(),
                a.hora_inicio,
                a.hora_fin,
                a.pk,
                a.espacio_id,
                a.espacio_display,
            ))
            if a.profesor.nombres not in entry['profesores']:
                entry['profesores'].append(a.profesor.nombres)
            esp_txt = a.espacio_display
            if esp_txt not in entry['espacios']:
                entry['espacios'].append(esp_txt)
            for om in otros_fusionados:
                prog_om = om.programa.nombre if om.programa else 'Sin programa'
                etq_fus = f"{om.codigo} - {om.nombre} ({prog_om} · Sem. {om.semestre} · Grp {grupo_val})"
                if etq_fus not in entry['fusionados']:
                    entry['fusionados'].append(etq_fus)

    filas = []
    for entry in agrupado.values():
        cur = entry['curso']
        bloques_ord = sorted(entry['bloques'], key=lambda b: (b[0], b[2], b[3]))
        horarios_txt = []
        vistos_h = set()
        bloques_detalle = []
        vistos_asig = set()
        for _, dia_lbl, hi, hf, asig_id, esp_id, esp_disp in bloques_ord:
            txt = f"{dia_lbl} {hi.strftime('%H:%M')} - {hf.strftime('%H:%M')}"
            if txt not in vistos_h:
                horarios_txt.append(txt)
                vistos_h.add(txt)
            if asig_id not in vistos_asig:
                vistos_asig.add(asig_id)
                bloques_detalle.append({
                    'asig_id': asig_id,
                    'horario_corto': f"{dia_lbl[:3]} {hi.strftime('%H:%M')}-{hf.strftime('%H:%M')}",
                    'horario_full': txt,
                    'espacio_id': esp_id,
                    'espacio_display': esp_disp,
                })

        fusionados_lista = entry['fusionados']
        es_fusionado = len(fusionados_lista) > 0
        fusionados_texto = f"Fusionado con: {' | '.join(fusionados_lista)}" if es_fusionado else '-'

        filas.append({
            'codigo': cur.codigo,
            'nombre': cur.nombre,
            'grupo': entry['grupo'],
            'horario': ' | '.join(horarios_txt),
            'horarios_lista': horarios_txt,
            'bloques_detalle': bloques_detalle,
            'es_fusionado': es_fusionado,
            'fusionados_lista': fusionados_lista,
            'fusionados_texto': fusionados_texto,
            'programa': cur.programa.nombre if cur.programa else 'Sin programa',
            'semestre': cur.semestre or 1,
            'tipo_malla': cur.tipo_malla or '-',
            'profesor': ' / '.join(entry['profesores']),
            'espacio': ' / '.join(entry['espacios']),
            'periodo': entry['periodo'],
        })

    filas.sort(key=lambda x: (x['semestre'], x['programa'].lower(), x['codigo'].lower(), x['grupo'].lower(), x['periodo']))

    filtros_texto = ' | '.join(partes) if partes else 'Todos los semestres'
    filtros_dict = {
        'semestre': semestre,
        'programa': programa_id,
        'periodo': periodo,
        'malla': malla,
        'area': area,
        'solo_fusionados': solo_fusionados,
    }
    return filas, filtros_texto, filtros_dict


@login_required_custom
def reporte_franjas_semestre(request):
    """Vista previa filtrable por semestre con Código, Nombre del curso, Grupo y Horario + descarga Excel."""
    filas, filtros_texto, filtros = _datos_franjas_por_semestre(request)
    periodos = list(Asignacion.objects.values_list('periodo', flat=True).distinct().order_by('-periodo'))
    mallas = list(Materia.objects.exclude(tipo_malla='').values_list('tipo_malla', flat=True).distinct().order_by('tipo_malla'))
    programas = Programa.objects.filter(activo=True).order_by('nombre')
    espacios_activos = EspacioFisico.objects.filter(activo=True).select_related('sede').order_by('sede__nombre', 'tipo', 'nombre')
    semestres_db = set(Materia.objects.values_list('semestre', flat=True).distinct())
    semestres = sorted(semestres_db | set(range(1, 11)))

    return render(request, 'reportes/franjas_semestre.html', {
        'filas': filas,
        'filtros_texto': filtros_texto,
        'filtros': filtros,
        'query_string': request.GET.urlencode(),
        'periodos': periodos,
        'mallas': mallas,
        'programas': programas,
        'espacios_activos': espacios_activos,
        'semestres': semestres,
        'areas': Asignacion.AREA_CHOICES,
    })


@require_POST
def asignar_espacio_reporte(request, asignacion_id):
    """
    Endpoint AJAX para asignar o cambiar el Aula / Laboratorio directamente desde
    el Reporte por Semestre o el Reporte General, con validación global de cruces de espacio.
    Solo permitido para Administrador y Coordinadores (user.puede_asignar).
    """
    if not request.user.is_authenticated or request.user.bloqueado:
        return JsonResponse({'ok': False, 'error': 'Debe iniciar sesión para realizar esta acción.'}, status=401)
    if not request.user.puede_asignar:
        return JsonResponse({'ok': False, 'error': 'No tiene permisos para asignar aulas o laboratorios.'}, status=403)

    asignacion = get_object_or_404(
        Asignacion.objects.select_related('materia', 'profesor', 'espacio', 'espacio__sede'),
        pk=asignacion_id,
    )

    espacio_id_raw = (request.POST.get('espacio_id') or '').strip()
    espacio_obj = None
    if espacio_id_raw:
        if not espacio_id_raw.isdigit():
            return JsonResponse({'ok': False, 'error': 'Identificador de aula/laboratorio inválido.'}, status=400)
        espacio_obj = EspacioFisico.objects.select_related('sede').prefetch_related('disponibilidades').filter(pk=int(espacio_id_raw), activo=True).first()
        if not espacio_obj:
            return JsonResponse({'ok': False, 'error': 'El aula o laboratorio seleccionado no existe o está inactivo.'}, status=404)

        if asignacion.activa:
            hab_esp, msg_disp = espacio_obj.esta_habilitado_en_franja(
                asignacion.dia_semana, asignacion.hora_inicio, asignacion.hora_fin
            )
            if not hab_esp:
                return JsonResponse({
                    'ok': False,
                    'error': f'ESPACIO NO DISPONIBLE: {msg_disp}',
                }, status=409)

            cruces = Asignacion.buscar_cruces_globales(
                profesor_id=None,
                espacio_id=espacio_obj.pk,
                dia_semana=asignacion.dia_semana,
                hora_inicio=asignacion.hora_inicio,
                hora_fin=asignacion.hora_fin,
                periodo=asignacion.periodo,
                exclude_pk=asignacion.pk,
            )
            if cruces['cruces_espacio']:
                c = cruces['cruces_espacio'][0]
                return JsonResponse({
                    'ok': False,
                    'error': (
                        f'CRUCE DE ESPACIO: "{espacio_obj.nombre}" ya está ocupado el '
                        f'{c.get_dia_semana_display()} de {c.hora_inicio.strftime("%H:%M")} a {c.hora_fin.strftime("%H:%M")} '
                        f'por {c.profesor.nombres} — {c.materia.codigo} {c.materia.nombre} ({c.get_area_coordinacion_display()}).'
                    ),
                }, status=409)

    asignacion.espacio = espacio_obj
    asignacion.actualizado_por = request.user
    asignacion.save(update_fields=['espacio', 'actualizado_por', 'fecha_actualizacion'])

    return JsonResponse({
        'ok': True,
        'asignacion_id': asignacion.pk,
        'espacio_id': str(espacio_obj.pk) if espacio_obj else '',
        'espacio_display': asignacion.espacio_display,
        'sede_nombre': asignacion.espacio_sede_nombre,
        'mensaje': f'Espacio actualizado a {asignacion.espacio_display}.',
    })


@login_required_custom
def descargar_franjas_semestre_excel(request):
    """Descarga en Excel el reporte de cursos por semestre (Código, Curso, Grupo y Horario)."""
    filas, filtros_texto, filtros = _datos_franjas_por_semestre(request)
    buffer = io.BytesIO()
    generar_excel_franjas_por_semestre(filas, filtros_texto=filtros_texto, buffer=buffer)
    content = buffer.getvalue()

    sufijo_sem = f"_Semestre_{filtros['semestre']}" if filtros.get('semestre') else '_Todos_Semestres'
    sufijo_per = f"_{filtros['periodo']}" if filtros.get('periodo') else ''
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="Horarios_Franjas{sufijo_sem}{sufijo_per}.xlsx"'
    response['Content-Length'] = len(content)
    return response
