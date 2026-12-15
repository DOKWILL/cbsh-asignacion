"""Vista principal del Dashboard de Asignación Académica."""
import json
from decimal import Decimal
from django.shortcuts import render
from django.http import JsonResponse
from django.db.models import Count, Sum
from django.views.decorators.http import require_POST

from apps.auth_app.decorators import login_required_custom
from apps.auth_app.models import ConfiguracionSistema
from apps.profesores.models import Profesor
from apps.materias.models import Materia
from apps.espacios.models import Sede, EspacioFisico
from apps.asignaciones.models import Asignacion
from apps.asignaciones.views import detectar_cruces_en_lista, DIAS_SEMANA_ORDEN
from apps.funciones_adicionales.models import FuncionAdicional, ProyeccionAsignacion
from .chat_engine import responder_pregunta_chat


@login_required_custom
def index(request):
    periodo_activo = ConfiguracionSistema.get_periodo_activo()
    periodo = request.GET.get('periodo', '').strip()

    asignaciones_qs = Asignacion.objects.filter(activa=True).select_related(
        'profesor', 'materia', 'espacio', 'espacio__sede'
    )
    if periodo:
        asignaciones_qs = asignaciones_qs.filter(periodo=periodo)

    asignaciones_list = list(asignaciones_qs)
    cruces_detectados, _ = detectar_cruces_en_lista(asignaciones_list)

    # KPIs principales
    total_profesores = Profesor.objects.filter(activo=True).count()
    total_materias = Materia.objects.filter(activo=True).count()
    total_sedes = Sede.objects.filter(activa=True).count()
    total_aulas = EspacioFisico.objects.filter(activo=True, tipo=EspacioFisico.TIPO_AULA).count()
    total_laboratorios = EspacioFisico.objects.filter(activo=True, tipo=EspacioFisico.TIPO_LABORATORIO).count()
    total_asignaciones = len(asignaciones_list)
    total_cruces = len(cruces_detectados)

    # KPIs de Funciones Adicionales (Horas Aula, Horas Otras Actividades, Total Horas y Est. Proyectados)
    total_horas_aula = sum((a.horas_academicas() for a in asignaciones_list), Decimal('0.00')).quantize(Decimal('0.01'))

    funciones_qs = FuncionAdicional.objects.all()
    if periodo:
        funciones_qs = funciones_qs.filter(periodo=periodo)
    agg_otras = funciones_qs.aggregate(total=Sum('horas_otras_actividades'))['total']
    total_horas_otras = (agg_otras or Decimal('0.00')).quantize(Decimal('0.01'))
    total_horas_docentes = (total_horas_aula + total_horas_otras).quantize(Decimal('0.01'))

    asig_ids = [a.pk for a in asignaciones_list]
    agg_est = ProyeccionAsignacion.objects.filter(asignacion_id__in=asig_ids).aggregate(
        total=Sum('estudiantes_proyectados')
    )['total']
    total_estudiantes_proyectados = agg_est or 0

    # Distribución por área de coordinación
    area_labels = dict(Asignacion.AREA_CHOICES)
    conteo_areas = {k: 0 for k in area_labels}
    for a in asignaciones_list:
        if a.area_coordinacion in conteo_areas:
            conteo_areas[a.area_coordinacion] += 1

    por_area = [
        {'area': area_labels[k], 'total': v}
        for k, v in conteo_areas.items()
        if v > 0
    ]

    # Distribución por día de la semana
    conteo_dias = {k: 0 for k, _ in DIAS_SEMANA_ORDEN}
    for a in asignaciones_list:
        if a.dia_semana in conteo_dias:
            conteo_dias[a.dia_semana] += 1

    por_dia = [
        {'dia': nombre, 'total': conteo_dias[key]}
        for key, nombre in DIAS_SEMANA_ORDEN
    ]

    # Distribución Aulas vs Laboratorios en asignaciones
    asig_aulas = sum(1 for a in asignaciones_list if a.espacio and a.espacio.tipo == EspacioFisico.TIPO_AULA)
    asig_labs = sum(1 for a in asignaciones_list if a.espacio and a.espacio.tipo == EspacioFisico.TIPO_LABORATORIO)

    # Periodos disponibles
    periodos = sorted(
        set(Asignacion.objects.values_list('periodo', flat=True).distinct())
        | set(FuncionAdicional.objects.values_list('periodo', flat=True).distinct()),
        reverse=True,
    )

    # Últimas asignaciones creadas
    ultimas_asignaciones = Asignacion.objects.filter(activa=True).select_related(
        'profesor', 'materia', 'materia__programa', 'espacio', 'espacio__sede', 'creado_por'
    ).order_by('-fecha_creacion')[:8]

    return render(request, 'dashboard/index.html', {
        'periodo_activo': periodo_activo,
        'periodo_filtro': periodo,
        'periodos': periodos,
        'total_profesores': total_profesores,
        'total_materias': total_materias,
        'total_sedes': total_sedes,
        'total_aulas': total_aulas,
        'total_laboratorios': total_laboratorios,
        'total_asignaciones': total_asignaciones,
        'total_cruces': total_cruces,
        'total_horas_aula': total_horas_aula,
        'total_horas_otras': total_horas_otras,
        'total_horas_docentes': total_horas_docentes,
        'total_estudiantes_proyectados': total_estudiantes_proyectados,
        'asig_aulas': asig_aulas,
        'asig_labs': asig_labs,
        'por_area_json': json.dumps(por_area),
        'por_dia_json': json.dumps(por_dia),
        'ultimas_asignaciones': ultimas_asignaciones,
    })


@login_required_custom
@require_POST
def chat_api(request):
    """Endpoint JSON del Chat Asistente CBSH."""
    try:
        payload = json.loads(request.body.decode('utf-8')) if request.body else {}
    except (ValueError, UnicodeDecodeError):
        payload = request.POST

    pregunta = (payload.get('pregunta') or '').strip()
    periodo = payload.get('periodo')
    if periodo is None:
        periodo = ConfiguracionSistema.get_periodo_activo()
    else:
        periodo = str(periodo).strip()

    resultado = responder_pregunta_chat(pregunta, periodo_ui=periodo, usuario=request.user)
    return JsonResponse({'ok': True, 'data': resultado})
