"""Vista principal y API analítica del Dashboard de Asignación Académica."""
import io
import json
from collections import defaultdict
from decimal import Decimal
from django.shortcuts import render
from django.http import HttpResponse, JsonResponse
from django.db.models import Q, Sum
from django.views.decorators.http import require_POST

from apps.auth_app.decorators import login_required_custom
from apps.auth_app.models import ConfiguracionSistema, PeriodoAcademico
from apps.profesores.models import Profesor
from apps.materias.models import Materia, Programa
from apps.espacios.models import Sede, EspacioFisico
from apps.asignaciones.models import Asignacion
from apps.asignaciones.jornadas import JORNADA_FILTER_CHOICES, JORNADAS_BY_CODE
from apps.asignaciones.views import detectar_cruces_en_lista, DIAS_SEMANA_ORDEN
from apps.funciones_adicionales.models import FuncionAdicional, ProyeccionAsignacion
from .chat_engine import (
    MAX_HISTORIAL_CHAT,
    es_comando_nueva_conversacion,
    responder_pregunta_chat,
)
from .informe_pdf import construir_contexto_informe, generar_informe_ejecutivo_pdf
from .manual_pdf import (
    ROLES_VALIDOS,
    generar_manual_usuario_pdf,
    obtener_definicion_manual_rol,
    resolver_rol_usuario,
)


def _construir_datos_dashboard(request):
    """
    Calcula KPIs, series interactivas para gráficas y últimas asignaciones
    aplicando los filtros detallados seleccionados (periodo, coordinación,
    programa, semestre, jornada, sede, tipo de espacio y día).
    """
    periodo_activo = ConfiguracionSistema.get_periodo_activo()
    periodo = request.GET.get('periodo', '').strip()
    coordinacion = request.GET.get('coordinacion', '').strip()
    programa_id = request.GET.get('programa', '').strip()
    semestre = request.GET.get('semestre', '').strip()
    jornada = request.GET.get('jornada', '').strip()
    sede_id = request.GET.get('sede', '').strip()
    tipo_espacio = request.GET.get('tipo_espacio', '').strip()
    dia = request.GET.get('dia', '').strip()

    asignaciones_qs = Asignacion.objects.filter(activa=True).select_related(
        'profesor', 'materia', 'materia__programa', 'espacio', 'espacio__sede', 'creado_por'
    ).prefetch_related('materias_fusionadas__programa')

    if periodo:
        asignaciones_qs = asignaciones_qs.filter(periodo=periodo)
    if coordinacion:
        asignaciones_qs = asignaciones_qs.filter(area_coordinacion=coordinacion)
    if programa_id.isdigit():
        pid = int(programa_id)
        asignaciones_qs = asignaciones_qs.filter(
            Q(materia__programa_id=pid) | Q(materias_fusionadas__programa_id=pid)
        ).distinct()
    if semestre.isdigit():
        sem_int = int(semestre)
        asignaciones_qs = asignaciones_qs.filter(
            Q(materia__semestre=sem_int) | Q(materias_fusionadas__semestre=sem_int)
        ).distinct()
    if sede_id.isdigit():
        asignaciones_qs = asignaciones_qs.filter(espacio__sede_id=int(sede_id))
    if tipo_espacio == 'por_asignar':
        asignaciones_qs = asignaciones_qs.filter(espacio__isnull=True)
    elif tipo_espacio in (EspacioFisico.TIPO_AULA, EspacioFisico.TIPO_LABORATORIO):
        asignaciones_qs = asignaciones_qs.filter(espacio__tipo=tipo_espacio)
    if dia:
        asignaciones_qs = asignaciones_qs.filter(dia_semana=dia)

    asignaciones_list = list(asignaciones_qs)
    if jornada:
        asignaciones_list = [a for a in asignaciones_list if a.jornada_codigo == jornada]

    cruces_detectados, _ = detectar_cruces_en_lista(asignaciones_list)

    # KPIs de catálogos y asignaciones filtradas
    hay_filtros_especificos = any([coordinacion, programa_id, semestre, jornada, sede_id, tipo_espacio, dia])
    prof_ids_filtrados = {a.profesor_id for a in asignaciones_list}
    mat_ids_filtrados = {a.materia_id for a in asignaciones_list}

    total_profesores_catalogo = Profesor.objects.filter(activo=True).count()
    total_materias_catalogo = Materia.objects.filter(activo=True).count()
    total_profesores = len(prof_ids_filtrados) if hay_filtros_especificos else total_profesores_catalogo
    total_materias = len(mat_ids_filtrados) if hay_filtros_especificos else total_materias_catalogo

    total_sedes = Sede.objects.filter(activa=True).count()
    aulas_qs = EspacioFisico.objects.filter(activo=True, tipo=EspacioFisico.TIPO_AULA)
    labs_qs = EspacioFisico.objects.filter(activo=True, tipo=EspacioFisico.TIPO_LABORATORIO)
    if sede_id.isdigit():
        aulas_qs = aulas_qs.filter(sede_id=int(sede_id))
        labs_qs = labs_qs.filter(sede_id=int(sede_id))
    total_aulas = aulas_qs.count()
    total_laboratorios = labs_qs.count()

    total_asignaciones = len(asignaciones_list)
    total_cruces = len(cruces_detectados)

    # KPIs de Funciones Adicionales (Horas Aula, Horas Otras Actividades, Total Horas y Est. Proyectados)
    total_horas_aula = sum((a.horas_academicas() for a in asignaciones_list), Decimal('0.00')).quantize(Decimal('0.01'))

    funciones_qs = FuncionAdicional.objects.all()
    if periodo:
        funciones_qs = funciones_qs.filter(periodo=periodo)
    if hay_filtros_especificos:
        funciones_qs = funciones_qs.filter(profesor_id__in=prof_ids_filtrados)

    agg_otras = funciones_qs.aggregate(total=Sum('horas_otras_actividades'))['total']
    total_horas_otras = (agg_otras or Decimal('0.00')).quantize(Decimal('0.01'))
    total_horas_docentes = (total_horas_aula + total_horas_otras).quantize(Decimal('0.01'))

    asig_ids = [a.pk for a in asignaciones_list]
    agg_est = ProyeccionAsignacion.objects.filter(asignacion_id__in=asig_ids).aggregate(
        total=Sum('estudiantes_proyectados')
    )['total']
    total_estudiantes_proyectados = agg_est or 0

    # 1. Distribución por coordinación (bloques y horas)
    area_labels = dict(Asignacion.AREA_CHOICES)
    conteo_areas = {k: 0 for k in area_labels}
    horas_areas = {k: Decimal('0.00') for k in area_labels}
    for a in asignaciones_list:
        if a.area_coordinacion in conteo_areas:
            conteo_areas[a.area_coordinacion] += 1
            horas_areas[a.area_coordinacion] += a.horas_academicas()

    por_area = [
        {
            'key': k,
            'area': area_labels[k],
            'total': conteo_areas[k],
            'horas': float(horas_areas[k].quantize(Decimal('0.01'))),
        }
        for k in area_labels
        if conteo_areas[k] > 0
    ]

    # 2. Distribución por día de la semana (bloques y horas)
    conteo_dias = {k: 0 for k, _ in DIAS_SEMANA_ORDEN}
    horas_dias = {k: Decimal('0.00') for k, _ in DIAS_SEMANA_ORDEN}
    for a in asignaciones_list:
        if a.dia_semana in conteo_dias:
            conteo_dias[a.dia_semana] += 1
            horas_dias[a.dia_semana] += a.horas_academicas()

    tiene_domingo = conteo_dias.get('domingo', 0) > 0
    dias_mostrar = DIAS_SEMANA_ORDEN if tiene_domingo else DIAS_SEMANA_ORDEN[:6]
    por_dia = [
        {
            'key': key,
            'dia': nombre,
            'total': conteo_dias[key],
            'horas': float(horas_dias[key].quantize(Decimal('0.01'))),
        }
        for key, nombre in dias_mostrar
    ]

    # 3. Distribución de Espacios: Aulas vs Laboratorios vs Por asignar
    asig_aulas = sum(1 for a in asignaciones_list if a.espacio and a.espacio.tipo == EspacioFisico.TIPO_AULA)
    asig_labs = sum(1 for a in asignaciones_list if a.espacio and a.espacio.tipo == EspacioFisico.TIPO_LABORATORIO)
    asig_por_asignar = sum(1 for a in asignaciones_list if not a.espacio)
    pct_con_espacio = round(((asig_aulas + asig_labs) / total_asignaciones) * 100, 1) if total_asignaciones else 0

    por_espacio = [
        {'key': EspacioFisico.TIPO_AULA, 'label': 'Aulas', 'total': asig_aulas},
        {'key': EspacioFisico.TIPO_LABORATORIO, 'label': 'Laboratorios', 'total': asig_labs},
        {'key': 'por_asignar', 'label': 'Por asignar', 'total': asig_por_asignar},
    ]

    # 4. Distribución por Jornada Horaria
    conteo_jornadas = defaultdict(lambda: {'bloques': 0, 'horas': Decimal('0.00'), 'nombre': ''})
    for a in asignaciones_list:
        jc = a.jornada_codigo or 'otra'
        conteo_jornadas[jc]['bloques'] += 1
        conteo_jornadas[jc]['horas'] += a.horas_academicas()
        conteo_jornadas[jc]['nombre'] = a.jornada_nombre

    por_jornada = [
        {
            'key': jc,
            'jornada': info['nombre'] or jc,
            'total': info['bloques'],
            'horas': float(info['horas'].quantize(Decimal('0.01'))),
        }
        for jc, info in sorted(conteo_jornadas.items(), key=lambda item: -item[1]['bloques'])
    ]

    # 5. Top Programas Académicos (incluyendo cursos fusionados)
    prog_stats = defaultdict(lambda: {'id': None, 'nombre': '', 'bloques': 0, 'horas': Decimal('0.00'), 'fusionados': 0})
    for a in asignaciones_list:
        h_a = a.horas_academicas()
        if a.materia and a.materia.programa:
            pr = a.materia.programa
            prog_stats[pr.pk]['id'] = pr.pk
            prog_stats[pr.pk]['nombre'] = pr.nombre
            prog_stats[pr.pk]['bloques'] += 1
            prog_stats[pr.pk]['horas'] += h_a
        for mf in a.cursos_fusionados_lista():
            if mf.programa:
                pr_f = mf.programa
                prog_stats[pr_f.pk]['id'] = pr_f.pk
                prog_stats[pr_f.pk]['nombre'] = pr_f.nombre
                prog_stats[pr_f.pk]['bloques'] += 1
                prog_stats[pr_f.pk]['horas'] += h_a
                prog_stats[pr_f.pk]['fusionados'] += 1

    por_programa = [
        {
            'id': d['id'],
            'programa': d['nombre'],
            'bloques': d['bloques'],
            'horas': float(d['horas'].quantize(Decimal('0.01'))),
            'fusionados': d['fusionados'],
        }
        for d in sorted(prog_stats.values(), key=lambda x: (-x['horas'], -x['bloques']))[:10]
    ]

    # 6. Carga Horaria por Profesor (Horas Aula + Otras Actividades)
    horas_otras_por_prof = defaultdict(lambda: Decimal('0.00'))
    for fa in funciones_qs.values('profesor_id').annotate(h=Sum('horas_otras_actividades')):
        horas_otras_por_prof[fa['profesor_id']] = (fa['h'] or Decimal('0.00')).quantize(Decimal('0.01'))

    prof_stats = {}
    for a in asignaciones_list:
        pid = a.profesor_id
        if pid not in prof_stats:
            prof_stats[pid] = {
                'id': pid,
                'nombre': a.profesor.nombres,
                'horas_aula': Decimal('0.00'),
                'horas_otras': horas_otras_por_prof[pid],
                'bloques': 0,
            }
        prof_stats[pid]['horas_aula'] += a.horas_academicas()
        prof_stats[pid]['bloques'] += 1

    lista_profs = []
    for d in prof_stats.values():
        ha = d['horas_aula'].quantize(Decimal('0.01'))
        ho = d['horas_otras'].quantize(Decimal('0.01'))
        tot = (ha + ho).quantize(Decimal('0.01'))
        lista_profs.append({
            'id': d['id'],
            'nombre': d['nombre'],
            'horas_aula': float(ha),
            'horas_otras': float(ho),
            'total_horas': float(tot),
            'bloques': d['bloques'],
        })

    top_profesores_mayor = sorted(lista_profs, key=lambda x: (-x['total_horas'], -x['horas_aula'], x['nombre']))[:10]
    top_profesores_menor = sorted(
        [x for x in lista_profs if x['horas_aula'] < 24],
        key=lambda x: (x['horas_aula'], x['total_horas'], x['nombre'])
    )[:10]

    # Últimas asignaciones (respetando los filtros aplicados)
    ultimas_asignaciones = sorted(asignaciones_list, key=lambda a: a.fecha_creacion, reverse=True)[:10]

    # Etiquetas legibles de filtros activos
    filtros_activos = []
    if periodo:
        filtros_activos.append({'key': 'periodo', 'label': f'Periodo: {periodo}'})
    if coordinacion:
        filtros_activos.append({'key': 'coordinacion', 'label': f'Coordinación: {area_labels.get(coordinacion, coordinacion)}'})
    if programa_id.isdigit():
        p_obj = Programa.objects.filter(pk=int(programa_id)).first()
        if p_obj:
            filtros_activos.append({'key': 'programa', 'label': f'Programa: {p_obj.nombre}'})
    if semestre.isdigit():
        filtros_activos.append({'key': 'semestre', 'label': f'Semestre: {semestre}'})
    if jornada:
        j_info = JORNADAS_BY_CODE.get(jornada)
        filtros_activos.append({'key': 'jornada', 'label': f"Jornada: {j_info['nombre'] if j_info else jornada}"})
    if sede_id.isdigit():
        s_obj = Sede.objects.filter(pk=int(sede_id)).first()
        if s_obj:
            filtros_activos.append({'key': 'sede', 'label': f'Sede: {s_obj.nombre}'})
    if tipo_espacio:
        lbl_esp = 'Por asignar' if tipo_espacio == 'por_asignar' else dict(EspacioFisico.TIPO_CHOICES).get(tipo_espacio, tipo_espacio)
        filtros_activos.append({'key': 'tipo_espacio', 'label': f'Espacio: {lbl_esp}'})
    if dia:
        filtros_activos.append({'key': 'dia', 'label': f'Día: {dict(Asignacion.DIA_CHOICES).get(dia, dia)}'})

    filtros_dict = {
        'periodo': periodo,
        'coordinacion': coordinacion,
        'programa': programa_id,
        'semestre': semestre,
        'jornada': jornada,
        'sede': sede_id,
        'tipo_espacio': tipo_espacio,
        'dia': dia,
    }

    return {
        'periodo_activo': periodo_activo,
        'periodo_filtro': periodo,
        'filtros': filtros_dict,
        'filtros_activos': filtros_activos,
        'hay_filtros_especificos': hay_filtros_especificos,
        'total_profesores': total_profesores,
        'total_profesores_catalogo': total_profesores_catalogo,
        'total_materias': total_materias,
        'total_materias_catalogo': total_materias_catalogo,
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
        'asig_por_asignar': asig_por_asignar,
        'pct_con_espacio': pct_con_espacio,
        'por_area': por_area,
        'por_dia': por_dia,
        'por_espacio': por_espacio,
        'por_jornada': por_jornada,
        'por_programa': por_programa,
        'top_profesores_mayor': top_profesores_mayor,
        'top_profesores_menor': top_profesores_menor,
        'ultimas_asignaciones': ultimas_asignaciones,
    }


@login_required_custom
def index(request):
    datos = _construir_datos_dashboard(request)

    periodos = PeriodoAcademico.todos_los_periodos()
    programas = Programa.objects.filter(activo=True).order_by('nombre')
    sedes = Sede.objects.filter(activa=True).order_by('nombre')
    semestres_db = set(Materia.objects.values_list('semestre', flat=True).distinct())
    semestres = sorted(semestres_db | set(range(1, 11)))

    dashboard_payload = {
        'kpis': {
            'total_asignaciones': datos['total_asignaciones'],
            'total_profesores': datos['total_profesores'],
            'total_materias': datos['total_materias'],
            'total_aulas': datos['total_aulas'],
            'total_laboratorios': datos['total_laboratorios'],
            'total_cruces': datos['total_cruces'],
            'total_horas_aula': float(datos['total_horas_aula']),
            'total_horas_otras': float(datos['total_horas_otras']),
            'total_horas_docentes': float(datos['total_horas_docentes']),
            'total_estudiantes_proyectados': datos['total_estudiantes_proyectados'],
            'pct_con_espacio': datos['pct_con_espacio'],
            'asig_por_asignar': datos['asig_por_asignar'],
        },
        'por_area': datos['por_area'],
        'por_dia': datos['por_dia'],
        'por_espacio': datos['por_espacio'],
        'por_jornada': datos['por_jornada'],
        'por_programa': datos['por_programa'],
        'top_profesores_mayor': datos['top_profesores_mayor'],
        'top_profesores_menor': datos['top_profesores_menor'],
        'filtros_activos': datos['filtros_activos'],
    }

    return render(request, 'dashboard/index.html', {
        **datos,
        'periodos': periodos,
        'coordinaciones': Asignacion.AREA_CHOICES,
        'programas': programas,
        'semestres': semestres,
        'jornadas': JORNADA_FILTER_CHOICES,
        'sedes': sedes,
        'tipos_espacio': list(EspacioFisico.TIPO_CHOICES) + [('por_asignar', 'Por asignar')],
        'dias_choices': Asignacion.DIA_CHOICES,
        'por_area_json': json.dumps(datos['por_area']),
        'por_dia_json': json.dumps(datos['por_dia']),
        'dashboard_payload_json': json.dumps(dashboard_payload),
    })


@login_required_custom
def datos_api(request):
    """Endpoint JSON para actualizar KPIs, gráficas y tabla del Dashboard con filtros en tiempo real."""
    datos = _construir_datos_dashboard(request)
    ultimas_serializadas = [
        {
            'codigo': a.materia.codigo,
            'curso': a.materia.nombre,
            'grupo': a.grupo or '',
            'programa': a.materia.programa.nombre if a.materia.programa else '',
            'malla': a.materia.tipo_malla or '',
            'es_fusionado': a.es_fusionado,
            'etiqueta_fusion': a.etiqueta_fusion,
            'area_label': a.get_area_coordinacion_display(),
            'area_badge': a.area_badge_class,
            'profesor_id': a.profesor_id,
            'profesor_nombre': a.profesor.nombres,
            'espacio_nombre': a.espacio.nombre if a.espacio else '',
            'espacio_tipo': a.espacio.get_tipo_display() if a.espacio else '',
            'espacio_es_lab': bool(a.espacio and a.espacio.es_laboratorio),
            'espacio_sede': a.espacio.sede.nombre if a.espacio and a.espacio.sede else '',
            'horario': a.horario_display(),
            'jornada_nombre': a.jornada_nombre,
            'jornada_badge': a.jornada_badge_class,
            'jornada_part': a.jornada_particularidad,
            'periodo': a.periodo,
        }
        for a in datos['ultimas_asignaciones']
    ]

    return JsonResponse({
        'ok': True,
        'kpis': {
            'total_asignaciones': datos['total_asignaciones'],
            'total_profesores': datos['total_profesores'],
            'total_materias': datos['total_materias'],
            'total_aulas': datos['total_aulas'],
            'total_laboratorios': datos['total_laboratorios'],
            'total_cruces': datos['total_cruces'],
            'total_horas_aula': float(datos['total_horas_aula']),
            'total_horas_otras': float(datos['total_horas_otras']),
            'total_horas_docentes': float(datos['total_horas_docentes']),
            'total_estudiantes_proyectados': datos['total_estudiantes_proyectados'],
            'pct_con_espacio': datos['pct_con_espacio'],
            'asig_por_asignar': datos['asig_por_asignar'],
            'hay_filtros_especificos': datos['hay_filtros_especificos'],
        },
        'por_area': datos['por_area'],
        'por_dia': datos['por_dia'],
        'por_espacio': datos['por_espacio'],
        'por_jornada': datos['por_jornada'],
        'por_programa': datos['por_programa'],
        'top_profesores_mayor': datos['top_profesores_mayor'],
        'top_profesores_menor': datos['top_profesores_menor'],
        'filtros_activos': datos['filtros_activos'],
        'ultimas_asignaciones': ultimas_serializadas,
    })


def _chat_session_key(request):
    return f'jarvis_chat_historial_u{getattr(request.user, "pk", 0)}'


def _compactar_respuesta_historial(data):
    """Guarda una versión compacta y serializable de la respuesta para restaurar el hilo (máx. 3 consultas)."""
    return {
        'titulo': data.get('titulo', ''),
        'respuesta': data.get('respuesta', ''),
        'periodo': data.get('periodo', ''),
        'columnas': data.get('columnas', []),
        'filas': (data.get('filas') or [])[:40],
        'enlaces': data.get('enlaces', []),
        'nota': data.get('nota', ''),
        'contexto_usado': data.get('contexto_usado', ''),
        'pregunta_guia': data.get('pregunta_guia', ''),
        'preguntas_sugeridas': data.get('preguntas_sugeridas', []),
    }


@login_required_custom
@require_POST
def chat_api(request):
    """Endpoint JSON del Chat JARVIS CBSH con memoria de hilo de hasta 3 consultas."""
    try:
        payload = json.loads(request.body.decode('utf-8')) if request.body else {}
    except (ValueError, UnicodeDecodeError):
        payload = request.POST

    skey = _chat_session_key(request)
    pregunta = (payload.get('pregunta') or '').strip()
    desde_voz = bool(payload.get('desde_voz', False))
    periodo = payload.get('periodo')
    if periodo is None:
        periodo = ConfiguracionSistema.get_periodo_activo()
    else:
        periodo = str(periodo).strip()

    if payload.get('nueva_conversacion') or es_comando_nueva_conversacion(pregunta):
        request.session.pop(skey, None)
        request.session.modified = True
        return JsonResponse({
            'ok': True,
            'reset': True,
            'historial_count': 0,
            'max_historial': MAX_HISTORIAL_CHAT,
            'data': {
                'titulo': 'Nueva conversación iniciada',
                'respuesta': 'He limpiado el hilo anterior. ¿Sobre qué deseas consultar ahora?',
                'periodo': periodo or 'Todos los periodos',
                'columnas': [],
                'filas': [],
                'enlaces': [],
                'nota': f'JARVIS conservará hasta {MAX_HISTORIAL_CHAT} consultas del nuevo hilo para dar continuidad.',
            },
        })

    historial = list(request.session.get(skey, []))[-MAX_HISTORIAL_CHAT:]
    resultado = responder_pregunta_chat(
        pregunta,
        periodo_ui=periodo,
        usuario=request.user,
        historial=historial,
    )
    ctx_turno = resultado.pop('_contexto', None)

    if pregunta and ctx_turno:
        historial.append({
            'pregunta': pregunta,
            'desde_voz': desde_voz,
            'contexto': ctx_turno,
            'data': _compactar_respuesta_historial(resultado),
        })
        historial = historial[-MAX_HISTORIAL_CHAT:]
        request.session[skey] = historial
        request.session.modified = True

    return JsonResponse({
        'ok': True,
        'reset': False,
        'historial_count': len(historial),
        'max_historial': MAX_HISTORIAL_CHAT,
        'data': resultado,
    })


@login_required_custom
def chat_historial_api(request):
    """Devuelve el historial activo del hilo de JARVIS (máximo 3 consultas)."""
    skey = _chat_session_key(request)
    historial = list(request.session.get(skey, []))[-MAX_HISTORIAL_CHAT:]
    items = [
        {
            'pregunta': h.get('pregunta', ''),
            'desde_voz': bool(h.get('desde_voz', False)),
            'data': h.get('data') or {},
        }
        for h in historial
        if h.get('pregunta') and isinstance(h.get('data'), dict)
    ]
    return JsonResponse({
        'ok': True,
        'historial': items,
        'historial_count': len(items),
        'max_historial': MAX_HISTORIAL_CHAT,
    })


@login_required_custom
@require_POST
def chat_nueva_conversacion_api(request):
    """Reinicia el hilo conversacional de JARVIS CBSH borrando el historial en sesión."""
    skey = _chat_session_key(request)
    request.session.pop(skey, None)
    request.session.modified = True
    return JsonResponse({
        'ok': True,
        'reset': True,
        'historial_count': 0,
        'max_historial': MAX_HISTORIAL_CHAT,
    })


@login_required_custom
def descargar_informe_ejecutivo_pdf(request):
    """
    Genera y descarga el Informe Ejecutivo de Asignación Académica en PDF
    usando la plantilla institucional (disponible desde JARVIS CBSH y Reportes para todos los roles).
    """
    periodo = request.GET.get('periodo', '').strip()
    if 'periodo' not in request.GET:
        periodo = ConfiguracionSistema.get_periodo_activo()
    coordinacion = request.GET.get('coordinacion', '').strip()
    programa_id = request.GET.get('programa', '').strip()
    firmante = (request.GET.get('firmante') or '').strip() or 'Oscar Valbuena Prada'

    ctx = construir_contexto_informe(
        periodo=periodo,
        coordinacion=coordinacion,
        programa_id=programa_id if programa_id.isdigit() else None,
    )
    buffer = io.BytesIO()
    generar_informe_ejecutivo_pdf(ctx, buffer=buffer, firmante=firmante)
    content = buffer.getvalue()

    partes_nom = ['Informe_Asignacion_Academica']
    if ctx['periodo_lbl'] and ctx['periodo_lbl'] != 'Todos los periodos':
        partes_nom.append(ctx['periodo_lbl'].replace(' ', '_'))
    if coordinacion:
        partes_nom.append(coordinacion)
    if ctx['programa']:
        p_clean = ''.join(c if c.isalnum() else '_' for c in ctx['programa'].nombre)[:28].strip('_')
        if p_clean:
            partes_nom.append(p_clean)
    filename = '_'.join(partes_nom) + '.pdf'

    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response['Content-Length'] = len(content)
    return response


@login_required_custom
def descargar_manual_usuario_pdf(request):
    """
    Genera y descarga el Manual de Usuario detallado en PDF según el rol seleccionado
    (por defecto el rol del usuario autenticado), usando la plantilla institucional de informes.
    """
    rol_param = (request.GET.get('rol') or '').strip().lower()
    if rol_param not in ROLES_VALIDOS:
        rol_param = resolver_rol_usuario(request.user)

    perfil = obtener_definicion_manual_rol(rol_param)
    buffer = io.BytesIO()
    generar_manual_usuario_pdf(rol_param, buffer=buffer)
    content = buffer.getvalue()

    rol_slug = perfil['codigo'].replace(' ', '_')
    filename = f'Manual_Usuario_CBSH_{rol_slug}.pdf'
    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response['Content-Length'] = len(content)
    return response
