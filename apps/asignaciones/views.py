"""
Vistas del módulo de Asignación Académica.

Incluye:
- CRUD completo para Administrador y los 3 roles Coordinadores
- API AJAX en tiempo real para detectar cruces globales antes de guardar
- Vista de Horarios por Profesor (con carga horaria y detección de cruces)
- Vista de Ocupación por Espacio Físico (Aulas y Laboratorios)
"""
from datetime import datetime, time, timedelta
from decimal import Decimal
import json
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.contrib import messages
from django.db import transaction
from django.db.models import Q

from .models import Asignacion
from .forms import AsignacionForm
from .jornadas import JORNADAS_CATALOGO, JORNADA_FILTER_CHOICES, obtener_jornada_info, validar_doctor_en_noche
from .horario_importer import importar_horarios_pm_do_cib_fo14
from apps.profesores.models import Profesor
from apps.profesores.unificador import normalizar_nombre
from apps.materias.models import Materia, Programa
from apps.espacios.models import EspacioFisico, Sede
from apps.auth_app.models import ConfiguracionSistema
from apps.auth_app.decorators import login_required_custom, asignacion_required


DIAS_SEMANA_ORDEN = [
    ('lunes', 'Lunes'),
    ('martes', 'Martes'),
    ('miercoles', 'Miércoles'),
    ('jueves', 'Jueves'),
    ('viernes', 'Viernes'),
    ('sabado', 'Sábado'),
    ('domingo', 'Domingo'),
]


SECCIONES_HORARIO = [
    ('MAÑANA', [
        (time(6, 0), time(7, 0), '6:00 - 7:00 a.m.'),
        (time(7, 0), time(8, 0), '7:00 - 8:00 a.m.'),
        (time(8, 0), time(9, 0), '8:00 - 9:00 a.m.'),
        (time(9, 0), time(10, 0), '9:00 - 10:00 a.m.'),
        (time(10, 0), time(11, 0), '10:00 - 11:00 a.m.'),
        (time(11, 0), time(12, 0), '11:00 - 12:00 m.'),
    ]),
    ('MEDIODÍA Y TARDE', [
        (time(12, 0), time(13, 0), '12:00 - 1:00 p.m.'),
        (time(13, 0), time(14, 0), '1:00 - 2:00 p.m.'),
        (time(14, 0), time(15, 0), '2:00 - 3:00 p.m.'),
        (time(15, 0), time(16, 0), '3:00 - 4:00 p.m.'),
        (time(16, 0), time(17, 0), '4:00 - 5:00 p.m.'),
        (time(17, 0), time(18, 0), '5:00 - 6:00 p.m.'),
    ]),
    ('NOCHE (Bloques de 45 min)', [
        (time(18, 0), time(18, 45), '6:00 - 6:45 p.m.'),
        (time(18, 45), time(19, 30), '6:45 - 7:30 p.m.'),
        (time(19, 30), time(20, 15), '7:30 - 8:15 p.m.'),
        (time(20, 15), time(21, 0), '8:15 - 9:00 p.m.'),
    ]),
]


def construir_matriz_horario(asignaciones, espacio=None):
    """
    Construye una matriz semanal con días en HORIZONTAL y franjas horarias en VERTICAL,
    combinando verticalmente (rowspan) bloques consecutivos de una misma clase dentro de cada jornada.
    Si se pasa `espacio`, también evalúa en tiempo real qué celdas vacías están habilitadas o bloqueadas.
    """
    tiene_domingo = any(a.dia_semana == 'domingo' for a in asignaciones)
    dias_base = list(DIAS_SEMANA_ORDEN if tiene_domingo else DIAS_SEMANA_ORDEN[:6])

    # Horas académicas por día para mostrar en los encabezados de columna
    dias_columnas = []
    for dia_key, dia_nombre in dias_base:
        asigs_d = [a for a in asignaciones if a.dia_semana == dia_key]
        h_acad = sum((a.horas_academicas() for a in asigs_d), Decimal('0.00')).quantize(Decimal('0.01'))
        h_txt = f"{int(h_acad)}h" if h_acad == int(h_acad) else f"{h_acad}h"
        dias_columnas.append({
            'key': dia_key,
            'nombre': dia_nombre,
            'horas_acad': h_acad,
            'horas_texto': h_txt,
            'tiene_clases': len(asigs_d) > 0,
        })

    asigs_ubicadas = set()
    secciones = []
    bloques_habilitados = 0
    bloques_ocupados = 0
    bloques_libres = 0

    for sec_titulo, franjas in SECCIONES_HORARIO:
        num_filas = len(franjas)
        # Precalcular asignaciones coincidentes por (fila, dia_key)
        coincidencias = []
        for slot_ini, slot_fin, _ in franjas:
            fila_map = {}
            for d in dias_columnas:
                dk = d['key']
                matches = [
                    a for a in asignaciones
                    if a.dia_semana == dk and a.hora_inicio < slot_fin and a.hora_fin > slot_ini
                ]
                matches.sort(key=lambda x: x.hora_inicio)
                for m in matches:
                    asigs_ubicadas.add(m.pk)
                fila_map[dk] = matches
                if espacio is not None:
                    hab_slot, _ = espacio.esta_habilitado_en_franja(dk, slot_ini, slot_fin)
                    if hab_slot:
                        bloques_habilitados += 1
                        if matches:
                            bloques_ocupados += 1
                        else:
                            bloques_libres += 1
                    elif matches:
                        bloques_ocupados += 1
            coincidencias.append(fila_map)

        skip_set = set()
        filas_render = []

        for r_idx, (slot_ini, slot_fin, etiqueta) in enumerate(franjas):
            celdas = []
            hi_str = slot_ini.strftime('%H:%M')
            hf_str = slot_fin.strftime('%H:%M')
            for d in dias_columnas:
                dk = d['key']
                if (r_idx, dk) in skip_set:
                    celdas.append({'skip': True})
                    continue

                matches = coincidencias[r_idx][dk]
                if len(matches) == 1:
                    asig_unico = matches[0]
                    span = 1
                    nxt = r_idx + 1
                    while nxt < num_filas:
                        nxt_matches = coincidencias[nxt][dk]
                        if len(nxt_matches) == 1 and nxt_matches[0].pk == asig_unico.pk:
                            skip_set.add((nxt, dk))
                            span += 1
                            nxt += 1
                        else:
                            break
                    celdas.append({
                        'skip': False,
                        'rowspan': span,
                        'asignaciones': matches,
                        'es_cruce': bool(getattr(asig_unico, 'tiene_cruce', False)),
                        'dia_key': dk,
                        'hora_inicio_str': hi_str,
                        'hora_fin_str': hf_str,
                        'habilitada': True,
                    })
                elif len(matches) > 1:
                    celdas.append({
                        'skip': False,
                        'rowspan': 1,
                        'asignaciones': matches,
                        'es_cruce': True,
                        'dia_key': dk,
                        'hora_inicio_str': hi_str,
                        'hora_fin_str': hf_str,
                        'habilitada': True,
                    })
                else:
                    hab_vacia = True
                    if espacio is not None:
                        hab_vacia, _ = espacio.esta_habilitado_en_franja(dk, slot_ini, slot_fin)
                    celdas.append({
                        'skip': False,
                        'rowspan': 1,
                        'asignaciones': [],
                        'es_cruce': False,
                        'dia_key': dk,
                        'hora_inicio_str': hi_str,
                        'hora_fin_str': hf_str,
                        'habilitada': hab_vacia,
                    })

            filas_render.append({
                'etiqueta': etiqueta,
                'hora_inicio': slot_ini,
                'hora_fin': slot_fin,
                'celdas': celdas,
            })

        secciones.append({
            'titulo': sec_titulo,
            'filas': filas_render,
        })

    fuera_rango = [a for a in asignaciones if a.pk not in asigs_ubicadas]
    total_horas_acad = sum((a.horas_academicas() for a in asignaciones), Decimal('0.00')).quantize(Decimal('0.01'))
    total_horas_acad_txt = f"{int(total_horas_acad)}" if total_horas_acad == int(total_horas_acad) else f"{total_horas_acad}"
    pct_ocupacion = round((bloques_ocupados / bloques_habilitados) * 100, 1) if bloques_habilitados else 0

    return {
        'dias_columnas': dias_columnas,
        'colspan_total': len(dias_columnas) + 1,
        'secciones': secciones,
        'fuera_rango': fuera_rango,
        'total_horas_acad': total_horas_acad,
        'total_horas_acad_txt': total_horas_acad_txt,
        'bloques_habilitados': bloques_habilitados,
        'bloques_ocupados': bloques_ocupados,
        'bloques_libres': bloques_libres,
        'pct_ocupacion': pct_ocupacion,
    }


def detectar_cruces_en_lista(asignaciones):
    """Detecta cruces entre un conjunto de asignaciones activas."""
    cruces = []
    ids_con_cruce = set()
    activas = [a for a in asignaciones if a.activa and a.dia_semana and a.hora_inicio and a.hora_fin]

    for i, a in enumerate(activas):
        for b in activas[i + 1:]:
            if a.periodo != b.periodo:
                continue

            # Cruce de curso: mismo curso + mismo grupo en el mismo periodo asignado a profesores diferentes
            if (
                a.materia_id == b.materia_id
                and (a.grupo or '').strip().upper() == (b.grupo or '').strip().upper()
                and a.profesor_id != b.profesor_id
            ):
                cruces.append({
                    'tipo': 'curso',
                    'curso': f"{a.materia.codigo} - {a.materia.nombre}",
                    'grupo': a.grupo or 'N/A',
                    'profesor1': a.profesor.nombres,
                    'area1': a.get_area_coordinacion_display(),
                    'horario1': a.horario_display(),
                    'espacio1': a.espacio_display,
                    'profesor2': b.profesor.nombres,
                    'area2': b.get_area_coordinacion_display(),
                    'horario2': b.horario_display(),
                    'espacio2': b.espacio_display,
                    'dia': f"{a.get_dia_semana_display()} / {b.get_dia_semana_display()}",
                    'periodo': a.periodo,
                })
                ids_con_cruce.update([a.pk, b.pk])

            if a.dia_semana != b.dia_semana:
                continue
            if a.hora_inicio < b.hora_fin and a.hora_fin > b.hora_inicio:
                if a.profesor_id == b.profesor_id:
                    cruces.append({
                        'tipo': 'profesor',
                        'profesor': a.profesor.nombres,
                        'materia1': f"{a.materia.codigo} - {a.materia.nombre}",
                        'area1': a.get_area_coordinacion_display(),
                        'horario1': f"{a.hora_inicio.strftime('%H:%M')}-{a.hora_fin.strftime('%H:%M')}",
                        'espacio1': a.espacio_display,
                        'materia2': f"{b.materia.codigo} - {b.materia.nombre}",
                        'area2': b.get_area_coordinacion_display(),
                        'horario2': f"{b.hora_inicio.strftime('%H:%M')}-{b.hora_fin.strftime('%H:%M')}",
                        'espacio2': b.espacio_display,
                        'dia': a.get_dia_semana_display(),
                        'periodo': a.periodo,
                    })
                    ids_con_cruce.update([a.pk, b.pk])

                if a.espacio_id and b.espacio_id and a.espacio_id == b.espacio_id:
                    cruces.append({
                        'tipo': 'espacio',
                        'espacio': a.espacio_display,
                        'materia1': f"{a.materia.codigo} - {a.materia.nombre}",
                        'area1': a.get_area_coordinacion_display(),
                        'horario1': f"{a.hora_inicio.strftime('%H:%M')}-{a.hora_fin.strftime('%H:%M')}",
                        'profesor1': a.profesor.nombres,
                        'materia2': f"{b.materia.codigo} - {b.materia.nombre}",
                        'area2': b.get_area_coordinacion_display(),
                        'horario2': f"{b.hora_inicio.strftime('%H:%M')}-{b.hora_fin.strftime('%H:%M')}",
                        'profesor2': b.profesor.nombres,
                        'dia': a.get_dia_semana_display(),
                        'periodo': a.periodo,
                    })
                    ids_con_cruce.update([a.pk, b.pk])

    return cruces, ids_con_cruce


def calcular_horas_asignaciones(asignaciones):
    """Suma la duración total en horas y minutos de un listado de asignaciones."""
    total_min = sum(a.duracion_minutos() for a in asignaciones)
    return total_min // 60, total_min % 60, total_min


@asignacion_required
def asignacion_lista(request):
    query = request.GET.get('q', '').strip()
    curso = request.GET.get('curso', '').strip()
    periodo = request.GET.get('periodo', '').strip()
    area = request.GET.get('area', '').strip()
    tipo_espacio = request.GET.get('tipo_espacio', '').strip()
    dia = request.GET.get('dia', '').strip()
    jornada = request.GET.get('jornada', '').strip()
    malla = request.GET.get('malla', '').strip()

    asignaciones_qs = Asignacion.objects.select_related(
        'profesor', 'materia', 'materia__programa', 'espacio', 'espacio__sede', 'creado_por'
    ).prefetch_related('materias_fusionadas__programa').all()

    if query:
        asignaciones_qs = asignaciones_qs.filter(
            Q(materia__nombre__icontains=query) |
            Q(materia__codigo__icontains=query) |
            Q(materia__tipo_malla__icontains=query) |
            Q(materia__programa__nombre__icontains=query) |
            Q(materias_fusionadas__nombre__icontains=query) |
            Q(materias_fusionadas__codigo__icontains=query) |
            Q(materias_fusionadas__programa__nombre__icontains=query) |
            Q(profesor__nombres__icontains=query) |
            Q(espacio__nombre__icontains=query) |
            Q(espacio__sede__nombre__icontains=query) |
            Q(grupo__icontains=query)
        ).distinct()
    if periodo:
        asignaciones_qs = asignaciones_qs.filter(periodo=periodo)
    if area:
        asignaciones_qs = asignaciones_qs.filter(area_coordinacion=area)
    if tipo_espacio == 'por_asignar':
        asignaciones_qs = asignaciones_qs.filter(espacio__isnull=True)
    elif tipo_espacio:
        asignaciones_qs = asignaciones_qs.filter(espacio__tipo=tipo_espacio)
    if dia:
        asignaciones_qs = asignaciones_qs.filter(dia_semana=dia)
    if malla:
        asignaciones_qs = asignaciones_qs.filter(materia__tipo_malla=malla)

    asignaciones_list = list(asignaciones_qs)
    if curso:
        curso_norm = normalizar_nombre(curso)
        tokens_busq = curso_norm.split()
        asignaciones_list = [
            a for a in asignaciones_list
            if all(
                tok in normalizar_nombre(f"{a.materia.codigo} {a.materia.nombre}")
                for tok in tokens_busq
            )
        ]
    if jornada:
        asignaciones_list = [a for a in asignaciones_list if a.jornada_codigo == jornada]

    cruces_detectados, ids_con_cruce = detectar_cruces_en_lista(asignaciones_list)

    for asig in asignaciones_list:
        asig.tiene_cruce = asig.pk in ids_con_cruce

    periodos = list(
        Asignacion.objects.values_list('periodo', flat=True).distinct().order_by('-periodo')
    )
    mallas = list(
        Materia.objects.exclude(tipo_malla='').values_list('tipo_malla', flat=True).distinct().order_by('tipo_malla')
    )
    cursos_nombres = list(
        Materia.objects.filter(activo=True).values_list('nombre', flat=True).distinct().order_by('nombre')
    )

    # Opciones y conteos reales para el modal "Eliminar asignaciones por Área"
    areas_eliminables, area_elim_bloqueada = _opciones_areas_eliminables(request.user)
    conteos_area = {}
    asigs_all_min = list(
        Asignacion.objects.select_related('profesor').values('profesor_id', 'profesor__area', 'area_coordinacion', 'periodo')
    )
    for area_val, _ in areas_eliminables:
        conteos_area[area_val] = {}
        for per_opt in [''] + periodos:
            filtr = [
                row for row in asigs_all_min
                if (
                    (row['area_coordinacion'] == Asignacion.AREA_LABORATORIOS if area_val == 'coord:laboratorios' else row['profesor__area'] == area_val)
                    and (not per_opt or row['periodo'] == per_opt)
                )
            ]
            conteos_area[area_val][per_opt] = {
                'bloques': len(filtr),
                'profesores': len({row['profesor_id'] for row in filtr}),
            }

    return render(request, 'asignaciones/asignacion_lista.html', {
        'asignaciones': asignaciones_list,
        'cruces_detectados': cruces_detectados,
        'query': query,
        'curso_filtro': curso,
        'cursos_nombres': cursos_nombres,
        'periodo_filtro': periodo,
        'area_filtro': area,
        'tipo_espacio_filtro': tipo_espacio,
        'dia_filtro': dia,
        'jornada_filtro': jornada,
        'malla_filtro': malla,
        'periodos': periodos,
        'periodo_activo_default': ConfiguracionSistema.get_periodo_activo(),
        'mallas': mallas,
        'areas': Asignacion.AREA_CHOICES,
        'tipos_espacio': list(EspacioFisico.TIPO_CHOICES) + [('por_asignar', 'Por asignar (sin salón)')],
        'dias': Asignacion.DIA_CHOICES,
        'jornadas': JORNADA_FILTER_CHOICES,
        'areas_eliminables': areas_eliminables,
        'area_elim_bloqueada': area_elim_bloqueada,
        'conteos_area_json': json.dumps(conteos_area),
    })


def _cursos_meta_json():
    data = {}
    for m in Materia.objects.select_related('programa').all():
        data[str(m.pk)] = {
            'codigo': m.codigo,
            'nombre': m.nombre,
            'programa_id': m.programa_id,
            'programa': m.programa.nombre if m.programa else 'Sin programa',
            'tipo_malla': m.tipo_malla or 'No especificada',
            'semestre': m.semestre,
            'creditos': m.creditos,
        }
    return json.dumps(data)


def _profesores_meta_json():
    data = {}
    for p in Profesor.objects.all():
        data[str(p.pk)] = {
            'nombres': p.nombres,
            'identificacion': p.identificacion,
            'documento': p.documento_completo,
            'area': p.get_area_display(),
            'vinculacion': p.get_tipo_vinculacion_display(),
            'nivel_formacion': p.nivel_formacion,
            'nivel_formacion_label': p.get_nivel_formacion_display(),
            'es_doctor': p.nivel_formacion == Profesor.FORM_DOCTOR,
        }
    return json.dumps(data)


def _duracion_texto_minutos(total_min):
    if total_min <= 0:
        return '0h'
    horas = total_min // 60
    minutos = total_min % 60
    if horas and minutos:
        return f"{horas}h {minutos}min"
    if horas:
        return f"{horas}h"
    return f"{minutos}min"


def _espacios_activos_lista():
    return [
        {'id': e.pk, 'label': str(e)}
        for e in EspacioFisico.objects.filter(activo=True).select_related('sede').order_by('sede__nombre', 'tipo', 'nombre')
    ]


def _asignaciones_fusionables_json():
    """
    Retorna JSON con los cursos YA ASIGNADOS (agrupados por curso + grupo + profesor + periodo)
    para que al fusionar un curso en Nueva Asignación se puedan traer automáticamente
    día, hora inicio, hora fin, aula y profesor sin generar cruces.
    """
    dia_orden = {k: i for i, (k, _) in enumerate(DIAS_SEMANA_ORDEN)}
    asigs = list(
        Asignacion.objects.filter(activa=True).select_related(
            'materia', 'materia__programa', 'profesor', 'espacio', 'espacio__sede'
        ).prefetch_related('materias_fusionadas__programa')
    )
    grupos = {}
    for a in asigs:
        key = (a.materia_id, a.grupo or '', a.profesor_id, a.periodo)
        grupos.setdefault(key, []).append(a)

    salida = []
    for (mat_id, grupo, prof_id, periodo), bloques in grupos.items():
        bloques.sort(key=lambda b: (dia_orden.get(b.dia_semana, 99), b.hora_inicio))
        a0 = bloques[0]
        progs_ya_incluidos = set()
        if a0.materia.programa_id:
            progs_ya_incluidos.add(a0.materia.programa_id)
        for mf in a0.cursos_fusionados_lista():
            if mf.programa_id:
                progs_ya_incluidos.add(mf.programa_id)
        salida.append({
            'key': f"{mat_id}|{grupo}|{prof_id}|{periodo}",
            'ids': [b.pk for b in bloques],
            'materia_id': mat_id,
            'codigo': a0.materia.codigo,
            'nombre': a0.materia.nombre,
            'programa_id': a0.materia.programa_id,
            'programa': a0.materia.programa.nombre if a0.materia.programa else 'Sin programa',
            'programas_incluidos_ids': sorted(progs_ya_incluidos),
            'tipo_malla': a0.materia.tipo_malla or 'No especificada',
            'semestre': a0.materia.semestre,
            'grupo': grupo,
            'profesor_id': prof_id,
            'profesor_nombre': a0.profesor.nombres,
            'area_coordinacion': a0.area_coordinacion,
            'periodo': periodo,
            'bloques': [
                {
                    'id': b.pk,
                    'dia_semana': b.dia_semana,
                    'dia_label': b.get_dia_semana_display(),
                    'hora_inicio': b.hora_inicio.strftime('%H:%M'),
                    'hora_fin': b.hora_fin.strftime('%H:%M'),
                    'espacio_id': str(b.espacio_id) if b.espacio_id else '',
                    'espacio_display': b.espacio_display,
                }
                for b in bloques
            ],
            'horario_resumen': ' · '.join(
                f"{b.get_dia_semana_display()} {b.hora_inicio.strftime('%H:%M')}-{b.hora_fin.strftime('%H:%M')} ({b.espacio_display})"
                for b in bloques
            ),
        })
    return json.dumps(salida)


@asignacion_required
def asignacion_crear(request):
    initial = {
        'periodo': request.GET.get('periodo', '').strip() or ConfiguracionSistema.get_periodo_activo(),
        'area_coordinacion': (
            request.GET.get('area_coordinacion', '').strip()
            or (request.user.area_coordinacion_default if request.user.es_coordinador else Asignacion.AREA_EXACTAS)
        ),
        'grupo': request.GET.get('grupo', '').strip() or 'T01',
    }
    if request.GET.get('materia', '').isdigit():
        initial['materia'] = int(request.GET.get('materia'))
    if request.GET.get('profesor', '').isdigit():
        initial['profesor'] = int(request.GET.get('profesor'))
    if request.GET.get('espacio', '').isdigit():
        initial['espacio'] = int(request.GET.get('espacio'))
    if request.GET.get('dia_semana', '').strip() in dict(Asignacion.DIA_CHOICES):
        initial['dia_semana'] = request.GET.get('dia_semana').strip()
    if request.GET.get('hora_inicio', '').strip():
        initial['hora_inicio'] = request.GET.get('hora_inicio').strip()
    if request.GET.get('hora_fin', '').strip():
        initial['hora_fin'] = request.GET.get('hora_fin').strip()

    errores_bloques = []
    extra_bloques_post = []
    fusion_base_ids_str = ''

    if request.method == 'POST':
        fusion_base_ids_str = request.POST.get('fusion_base_asignacion_ids', '').strip()
        fusion_base_pks = [
            int(x) for x in fusion_base_ids_str.split(',') if x.strip().isdigit()
        ]
        form = AsignacionForm(request.POST, exclude_pks=fusion_base_pks)

        # Recoger bloques adicionales (Bloque 2, Bloque 3, ...) para cursos divididos en varios salones/horarios
        extra_dias = request.POST.getlist('extra_dia')
        extra_inicios = request.POST.getlist('extra_hora_inicio')
        extra_fines = request.POST.getlist('extra_hora_fin')
        extra_espacios = request.POST.getlist('extra_espacio')
        max_len = max(len(extra_dias), len(extra_inicios), len(extra_fines), len(extra_espacios), 0)

        for idx in range(max_len):
            d_val = (extra_dias[idx] if idx < len(extra_dias) else '').strip()
            hi_val = (extra_inicios[idx] if idx < len(extra_inicios) else '').strip()
            hf_val = (extra_fines[idx] if idx < len(extra_fines) else '').strip()
            esp_val = (extra_espacios[idx] if idx < len(extra_espacios) else '').strip()
            # Ignorar filas completamente vacías
            if not (d_val or hi_val or hf_val or esp_val):
                continue
            extra_bloques_post.append({
                'dia_semana': d_val,
                'hora_inicio': hi_val,
                'hora_fin': hf_val,
                'espacio': esp_val,
            })

        form_valido = form.is_valid()
        bloques_extra_objetos = []
        dias_validos = dict(Asignacion.DIA_CHOICES)

        if form_valido and extra_bloques_post:
            cd = form.cleaned_data
            # Lista de todos los bloques para validar cruces internos entre sí (incluyendo Bloque 1)
            bloques_validados = [{
                'num': 1,
                'dia_semana': cd['dia_semana'],
                'hora_inicio': cd['hora_inicio'],
                'hora_fin': cd['hora_fin'],
                'espacio': cd['espacio'],
            }]

            for idx, b in enumerate(extra_bloques_post, start=2):
                b_dia = b['dia_semana']
                b_hi_str = b['hora_inicio']
                b_hf_str = b['hora_fin']
                b_esp_id = b['espacio']

                if not (b_dia and b_hi_str and b_hf_str):
                    errores_bloques.append(
                        f'Bloque {idx}: debe completar Día, Hora inicio y Hora fin.'
                    )
                    continue

                if b_dia not in dias_validos:
                    errores_bloques.append(f'Bloque {idx}: día de la semana inválido.')
                    continue

                try:
                    b_hi = datetime.strptime(b_hi_str, '%H:%M').time()
                    b_hf = datetime.strptime(b_hf_str, '%H:%M').time()
                except ValueError:
                    errores_bloques.append(f'Bloque {idx}: formato de hora inválido.')
                    continue

                if b_hi >= b_hf:
                    errores_bloques.append(f'Bloque {idx}: la hora de inicio debe ser anterior a la hora de fin.')
                    continue

                info_j = obtener_jornada_info(b_dia, b_hi, b_hf)
                if info_j['error_regla']:
                    errores_bloques.append(f'Bloque {idx}: {info_j["error_regla"]}')
                    continue

                err_doc_b = validar_doctor_en_noche(cd['profesor'], b_hi, b_hf)
                if err_doc_b:
                    errores_bloques.append(f'Bloque {idx}: {err_doc_b}')
                    continue

                esp_obj = None
                if b_esp_id:
                    esp_obj = EspacioFisico.objects.select_related('sede').prefetch_related('disponibilidades').filter(pk=b_esp_id).first() if b_esp_id.isdigit() else None
                    if not esp_obj:
                        errores_bloques.append(f'Bloque {idx}: seleccione un Aula o Laboratorio válido.')
                        continue
                    hab_esp, msg_disp = esp_obj.esta_habilitado_en_franja(b_dia, b_hi, b_hf)
                    if not hab_esp:
                        errores_bloques.append(f'Bloque {idx}: ESPACIO NO DISPONIBLE — {msg_disp}')
                        continue

                # 1. Validar cruce interno contra bloques anteriores de este mismo formulario
                cruce_interno = False
                for prev in bloques_validados:
                    if prev['dia_semana'] == b_dia and prev['hora_inicio'] < b_hf and prev['hora_fin'] > b_hi:
                        errores_bloques.append(
                            f'CRUCE ENTRE BLOQUES (Bloque {prev["num"]} y Bloque {idx}): '
                            f'El profesor "{cd["profesor"]}" no puede estar simultáneamente el {dias_validos[b_dia]} '
                            f'de {prev["hora_inicio"].strftime("%H:%M")} a {prev["hora_fin"].strftime("%H:%M")} '
                            f'y de {b_hi.strftime("%H:%M")} a {b_hf.strftime("%H:%M")}. '
                            f'Para dar el curso en salones distintos el mismo día, los horarios deben ser consecutivos '
                            f'(ej. 08:00-10:00 en un salón y 10:00-11:00 en otro).'
                        )
                        cruce_interno = True
                if cruce_interno:
                    continue

                # 2. Validar cruces globales contra BD (todas las coordinaciones)
                if cd.get('activa', True):
                    cruces = Asignacion.buscar_cruces_globales(
                        profesor_id=cd['profesor'].pk,
                        espacio_id=esp_obj.pk if esp_obj else None,
                        dia_semana=b_dia,
                        hora_inicio=b_hi,
                        hora_fin=b_hf,
                        periodo=cd['periodo'],
                        exclude_pks=fusion_base_pks,
                    )
                    for c in cruces['cruces_profesor']:
                        coord_info = c.get_area_coordinacion_display()
                        if c.creado_por:
                            coord_info += f" (usuario: {c.creado_por.username})"
                        errores_bloques.append(
                            f'Bloque {idx} — CRUCE DE DOCENTE: El profesor "{c.profesor}" ya fue asignado por {coord_info} '
                            f'a "{c.materia.codigo} - {c.materia.nombre}" (Grupo {c.grupo or "N/A"}) '
                            f'el {c.get_dia_semana_display()} de {c.hora_inicio.strftime("%H:%M")} a '
                            f'{c.hora_fin.strftime("%H:%M")} en {c.espacio_display} (periodo {c.periodo}).'
                        )
                    for c in cruces['cruces_espacio']:
                        coord_info = c.get_area_coordinacion_display()
                        if c.creado_por:
                            coord_info += f" (usuario: {c.creado_por.username})"
                        errores_bloques.append(
                            f'Bloque {idx} — CRUCE DE ESPACIO FÍSICO: "{c.espacio_display}" ya está ocupado por {coord_info} '
                            f'con "{c.materia.codigo} - {c.materia.nombre}" (Prof. {c.profesor}) '
                            f'el {c.get_dia_semana_display()} de {c.hora_inicio.strftime("%H:%M")} a '
                            f'{c.hora_fin.strftime("%H:%M")} (periodo {c.periodo}).'
                        )
                    if cruces['cruces_profesor'] or cruces['cruces_espacio']:
                        continue

                bloques_validados.append({
                    'num': idx,
                    'dia_semana': b_dia,
                    'hora_inicio': b_hi,
                    'hora_fin': b_hf,
                    'espacio': esp_obj,
                })
                bloques_extra_objetos.append(
                    Asignacion(
                        materia=cd['materia'],
                        grupo=cd['grupo'],
                        profesor=cd['profesor'],
                        espacio=esp_obj,
                        area_coordinacion=cd['area_coordinacion'],
                        periodo=cd['periodo'],
                        dia_semana=b_dia,
                        hora_inicio=b_hi,
                        hora_fin=b_hf,
                        observaciones=cd.get('observaciones', ''),
                        activa=cd.get('activa', True),
                        creado_por=request.user,
                        actualizado_por=request.user,
                    )
                )

        if form_valido and not errores_bloques:
            fusionadas = list(form.cleaned_data.get('materias_fusionadas') or [])
            cd = form.cleaned_data

            # Caso A: Fusión sobre un curso YA ASIGNADO (se integra en los bloques existentes sin duplicar ni generar cruces)
            if fusion_base_pks:
                base_asigs = list(
                    Asignacion.objects.filter(pk__in=fusion_base_pks, activa=True).select_related(
                        'materia', 'materia__programa', 'profesor', 'espacio'
                    ).prefetch_related('materias_fusionadas__programa')
                )
                if base_asigs:
                    curso_nuevo = cd['materia']
                    prog_mismo = False
                    for ba in base_asigs:
                        if curso_nuevo.pk == ba.materia_id:
                            prog_mismo = True
                        elif curso_nuevo.programa_id and ba.materia.programa_id == curso_nuevo.programa_id:
                            prog_mismo = True
                    if prog_mismo:
                        errores_bloques.append(
                            f'El curso "{curso_nuevo.codigo} - {curso_nuevo.nombre}" pertenece al mismo programa que el curso base ya asignado; '
                            f'la fusión aplica únicamente entre cursos de programas diferentes.'
                        )
                    else:
                        espacios_por_horario = {
                            (cd['dia_semana'], cd['hora_inicio'], cd['hora_fin']): cd['espacio']
                        }
                        for ex_obj in bloques_extra_objetos:
                            espacios_por_horario[(ex_obj.dia_semana, ex_obj.hora_inicio, ex_obj.hora_fin)] = ex_obj.espacio

                        with transaction.atomic():
                            for ba in base_asigs:
                                to_add = [curso_nuevo] + [
                                    m for m in fusionadas
                                    if m.pk != ba.materia_id and m.pk != curso_nuevo.pk
                                ]
                                ba.materias_fusionadas.add(*to_add)
                                clave_h = (ba.dia_semana, ba.hora_inicio, ba.hora_fin)
                                if clave_h in espacios_por_horario:
                                    nuevo_esp = espacios_por_horario[clave_h]
                                    if ba.espacio_id != (nuevo_esp.pk if nuevo_esp else None):
                                        ba.espacio = nuevo_esp
                                ba.actualizado_por = request.user
                                ba.save(update_fields=['espacio', 'actualizado_por', 'fecha_actualizacion'])

                        ba0 = base_asigs[0]
                        prog_base = ba0.materia.programa.nombre if ba0.materia.programa else 'otro programa'
                        prog_nuevo = curso_nuevo.programa.nombre if curso_nuevo.programa else 'Sin programa'
                        messages.success(
                            request,
                            f'Curso "{curso_nuevo.codigo} - {curso_nuevo.nombre}" ({prog_nuevo}) fusionado exitosamente '
                            f'con "{ba0.materia.codigo} - {ba0.materia.nombre}" ({prog_base}) en {len(base_asigs)} bloque(s) '
                            f'con Prof. {ba0.profesor.nombres}, sin generar cruces de profesor, curso ni espacio.'
                        )
                        return redirect('asignaciones:lista')

            # Caso B: Creación normal (nueva asignación individual o fusión creada desde cero)
            if not errores_bloques:
                with transaction.atomic():
                    asig1 = form.save(commit=False)
                    asig1.creado_por = request.user
                    asig1.actualizado_por = request.user
                    asig1.save()
                    form.save_m2m()

                    total_min = asig1.duracion_minutos()
                    for extra_obj in bloques_extra_objetos:
                        extra_obj.save()
                        if fusionadas:
                            extra_obj.materias_fusionadas.set(fusionadas)
                        total_min += extra_obj.duracion_minutos()

                fusion_msg = (
                    f' (Curso fusionado con {", ".join((m.programa.nombre if m.programa else m.codigo) for m in fusionadas)})'
                    if fusionadas else ''
                )
                if bloques_extra_objetos:
                    total_bloques = 1 + len(bloques_extra_objetos)
                    messages.success(
                        request,
                        f'Se registraron {total_bloques} bloques de asignación para '
                        f'"{asig1.materia.codigo} - {asig1.materia.nombre}" (Grupo {asig1.grupo or "N/A"}){fusion_msg} '
                        f'— Total: {_duracion_texto_minutos(total_min)} sin cruces de horario.'
                    )
                else:
                    messages.success(request, f'Asignación registrada exitosamente sin cruces de horario.{fusion_msg}')
                return redirect('asignaciones:lista')
    else:
        form = AsignacionForm(initial=initial)

    return render(request, 'asignaciones/asignacion_form.html', {
        'form': form,
        'titulo': 'Nueva Asignación Académica',
        'accion': 'Guardar Asignación',
        'es_creacion': True,
        'exclude_pk': '',
        'fusion_base_ids': fusion_base_ids_str,
        'jornadas_catalogo': JORNADAS_CATALOGO,
        'cursos_meta_json': _cursos_meta_json(),
        'asignaciones_fusionables_json': _asignaciones_fusionables_json(),
        'profesores_meta_json': _profesores_meta_json(),
        'espacios_json': json.dumps(_espacios_activos_lista()),
        'dias_choices_json': json.dumps([{'value': k, 'label': v} for k, v in Asignacion.DIA_CHOICES]),
        'extra_bloques_json': json.dumps(extra_bloques_post),
        'errores_bloques': errores_bloques,
        'bloques_relacionados': [],
    })


@asignacion_required
def asignacion_editar(request, pk):
    asignacion = get_object_or_404(Asignacion, pk=pk)
    if request.method == 'POST':
        form = AsignacionForm(request.POST, instance=asignacion)
        if form.is_valid():
            asig = form.save(commit=False)
            asig.actualizado_por = request.user
            asig.save()
            form.save_m2m()
            messages.success(request, 'Asignación actualizada exitosamente.')
            return redirect('asignaciones:lista')
    else:
        form = AsignacionForm(instance=asignacion)

    # Otros bloques del mismo curso, grupo, profesor y periodo (ej. 2h en un salón + 1h en otro)
    bloques_relacionados = list(
        Asignacion.objects.filter(
            materia=asignacion.materia,
            profesor=asignacion.profesor,
            grupo=asignacion.grupo,
            periodo=asignacion.periodo,
        ).exclude(pk=asignacion.pk).select_related('espacio', 'espacio__sede').order_by('dia_semana', 'hora_inicio')
    )
    total_min_curso = asignacion.duracion_minutos() + sum(b.duracion_minutos() for b in bloques_relacionados)

    return render(request, 'asignaciones/asignacion_form.html', {
        'form': form,
        'titulo': 'Editar Asignación Académica',
        'accion': 'Actualizar Asignación',
        'es_creacion': False,
        'asignacion_actual': asignacion,
        'exclude_pk': asignacion.pk,
        'fusion_base_ids': '',
        'jornadas_catalogo': JORNADAS_CATALOGO,
        'cursos_meta_json': _cursos_meta_json(),
        'asignaciones_fusionables_json': '[]',
        'profesores_meta_json': _profesores_meta_json(),
        'espacios_json': '[]',
        'dias_choices_json': '[]',
        'extra_bloques_json': '[]',
        'errores_bloques': [],
        'bloques_relacionados': bloques_relacionados,
        'total_horas_curso_relacionado': _duracion_texto_minutos(total_min_curso),
    })


@asignacion_required
def asignacion_importar(request):
    """
    Importación masiva de horarios de profesores en formato PM-DO-CIB-FO14 (Excel .xlsx o CSV).
    Respeta la coordinación que importa para afectar únicamente profesores de esa área y proteger
    a los profesores que ya tienen horarios cargados.
    """
    resultado = None
    error_importacion = ''
    periodo_default = ConfiguracionSistema.get_periodo_activo()
    es_coordinador = request.user.es_coordinador
    area_default = request.user.area_coordinacion_default if es_coordinador else Asignacion.AREA_EXACTAS
    area_default_label = dict(Asignacion.AREA_CHOICES).get(area_default, area_default)

    if request.method == 'POST':
        archivo = request.FILES.get('archivo_horarios')
        texto_csv = request.POST.get('texto_csv', '').strip()
        periodo = request.POST.get('periodo', '').strip()
        # Si es coordinador, forzar siempre su propia coordinación y restricción por área
        if es_coordinador:
            area = area_default
            restringir_al_area = True
        else:
            area = request.POST.get('area_coordinacion', '').strip()
            restringir_al_area = request.POST.get('restringir_al_area', 'on') == 'on'

        proteger_con_horario = request.POST.get('proteger_con_horario', 'on') == 'on'
        reemplazar = request.POST.get('reemplazar_existentes') == 'on'
        importar_otras = request.POST.get('importar_otras_actividades') == 'on'

        if not archivo and not texto_csv:
            error_importacion = 'Por favor seleccione un archivo Excel (.xlsx) / CSV (.csv) o pegue el contenido CSV.'
        else:
            try:
                resultado = importar_horarios_pm_do_cib_fo14(
                    archivo=archivo,
                    texto_csv=texto_csv,
                    periodo=periodo,
                    area_coordinacion=area,
                    usuario=request.user,
                    reemplazar_docentes_periodo=reemplazar,
                    importar_otras_actividades=importar_otras,
                    restringir_al_area=restringir_al_area,
                    proteger_con_horario=proteger_con_horario,
                )
                extra_msg = ''
                if resultado['profesores_omitidos_otra_area'] or resultado['profesores_protegidos_con_horario']:
                    extra_msg = (
                        f" | Protegidos sin modificar: {resultado['profesores_omitidos_otra_area']} de otra área y "
                        f"{resultado['profesores_protegidos_con_horario']} que ya tenían horario."
                    )
                messages.success(
                    request,
                    f"Importación completada ({resultado['periodo']} — {resultado['area_coordinacion_label']}): "
                    f"{resultado['docentes_procesados']} profesor(es) importados, "
                    f"{resultado['asignaciones_creadas']} bloque(s) creados "
                    f"({resultado['horas_clase_importadas']} h clase) y "
                    f"{resultado['funciones_actualizadas']} registro(s) en Funciones Adicionales "
                    f"({resultado['horas_otras_importadas']} h otras actividades).{extra_msg}"
                )
            except Exception as exc:
                error_importacion = f'Error al procesar el archivo de horarios: {exc}'

    return render(request, 'asignaciones/asignacion_importar.html', {
        'resultado': resultado,
        'error_importacion': error_importacion,
        'periodo_default': periodo_default,
        'area_default': area_default,
        'area_default_label': area_default_label,
        'es_coordinador': es_coordinador,
        'areas': Asignacion.AREA_CHOICES,
    })


@asignacion_required
def asignacion_eliminar(request, pk):
    asignacion = get_object_or_404(
        Asignacion.objects.select_related('profesor', 'materia', 'materia__programa', 'espacio', 'espacio__sede'),
        pk=pk
    )
    if request.method == 'POST':
        asignacion.delete()
        messages.success(request, 'Asignación eliminada exitosamente.')
        return redirect('asignaciones:lista')
    return render(request, 'asignaciones/asignacion_confirmar_eliminar.html', {
        'asignacion': asignacion
    })


def _opciones_areas_eliminables(usuario):
    """
    Retorna (lista_choices, bloqueada_por_rol) de áreas sobre las cuales el usuario
    puede eliminar asignaciones masivamente.
    - Administrador: todas las áreas de profesores + Coordinación Laboratorios.
    - Coordinador: únicamente su propia área/coordinación para proteger las demás.
    """
    todas = list(Profesor.AREA_CHOICES) + [('coord:laboratorios', 'COORDINACIÓN LABORATORIOS')]
    if getattr(usuario, 'es_coordinador', False):
        coord = getattr(usuario, 'area_coordinacion_default', '')
        mapa = {
            Asignacion.AREA_EXACTAS: [(Profesor.AREA_CIENCIAS_EXACTAS, 'ÁREA CIENCIAS EXACTAS')],
            Asignacion.AREA_NATURALES: [(Profesor.AREA_CIENCIAS_NATURALES, 'ÁREA CIENCIAS NATURALES')],
            Asignacion.AREA_LABORATORIOS: [('coord:laboratorios', 'COORDINACIÓN LABORATORIOS')],
        }
        return mapa.get(coord, []), True
    return todas, False


@asignacion_required
def asignacion_eliminar_por_area(request):
    """Elimina masivamente todas las asignaciones de los profesores de un área (y periodo opcional)."""
    if request.method != 'POST':
        return redirect('asignaciones:lista')

    from apps.funciones_adicionales.models import FuncionAdicional

    areas_permitidas, _ = _opciones_areas_eliminables(request.user)
    mapa_permitidas = dict(areas_permitidas)

    area_objetivo = request.POST.get('area_objetivo', '').strip()
    periodo = request.POST.get('periodo', '').strip()
    confirmar = request.POST.get('confirmar_eliminacion') == 'on'
    eliminar_funciones = request.POST.get('eliminar_funciones_adicionales') == 'on'

    if not confirmar:
        messages.error(request, 'Debe marcar la casilla de confirmación para eliminar las asignaciones del área.')
        return redirect('asignaciones:lista')

    if area_objetivo not in mapa_permitidas:
        messages.error(
            request,
            'No tiene permisos para eliminar asignaciones de esa área o el área seleccionada no es válida.',
        )
        return redirect('asignaciones:lista')

    area_label = mapa_permitidas[area_objetivo]

    if area_objetivo == 'coord:laboratorios':
        qs = Asignacion.objects.filter(area_coordinacion=Asignacion.AREA_LABORATORIOS)
    else:
        qs = Asignacion.objects.filter(profesor__area=area_objetivo)

    if periodo:
        qs = qs.filter(periodo=periodo)

    prof_ids_afectados = list(qs.values_list('profesor_id', flat=True).distinct())
    total_bloques = qs.count()
    periodo_txt = f'periodo {periodo}' if periodo else 'todos los periodos'

    if total_bloques == 0 and not eliminar_funciones:
        messages.info(
            request,
            f'No se encontraron asignaciones para eliminar en {area_label} ({periodo_txt}).',
        )
        return redirect('asignaciones:lista')

    with transaction.atomic():
        if total_bloques > 0:
            qs.delete()

        funcs_eliminadas = 0
        if eliminar_funciones:
            if area_objetivo == 'coord:laboratorios':
                f_qs = FuncionAdicional.objects.filter(profesor_id__in=prof_ids_afectados)
            else:
                f_qs = FuncionAdicional.objects.filter(profesor__area=area_objetivo)
            if periodo:
                f_qs = f_qs.filter(periodo=periodo)
            funcs_eliminadas = f_qs.count()
            if funcs_eliminadas > 0:
                f_qs.delete()

    extra_f = f' y {funcs_eliminadas} registro(s) de Funciones Adicionales' if eliminar_funciones else ''
    messages.success(
        request,
        f'Se eliminaron {total_bloques} asignación(es) de {len(prof_ids_afectados)} profesor(es){extra_f} '
        f'en {area_label} ({periodo_txt}). Los profesores y cursos permanecen intactos en el sistema.',
    )
    return redirect('asignaciones:lista')


@asignacion_required
def verificar_cruce_api(request):
    """
    Endpoint JSON en tiempo real para alertar sobre cruces de profesor o espacio físico
    sin importar qué coordinador haya creado la asignación previa.
    """
    profesor_id = request.GET.get('profesor_id') or None
    espacio_id = request.GET.get('espacio_id') or None
    materia_id = request.GET.get('materia_id') or None
    grupo = request.GET.get('grupo', '').strip()
    dia_semana = request.GET.get('dia_semana', '').strip()
    hora_inicio_str = request.GET.get('hora_inicio', '').strip()
    hora_fin_str = request.GET.get('hora_fin', '').strip()
    periodo = request.GET.get('periodo', '').strip()
    exclude_pk = request.GET.get('exclude_pk') or None
    exclude_pks_raw = request.GET.get('exclude_pks', '').strip()
    exclude_pks = [int(x) for x in exclude_pks_raw.split(',') if x.strip().isdigit()]

    def serializar(c):
        return {
            'id': c.pk,
            'materia': f"{c.materia.codigo} - {c.materia.nombre}",
            'grupo': c.grupo or '-',
            'profesor': c.profesor.nombres,
            'espacio': c.espacio_display,
            'dia': c.get_dia_semana_display(),
            'horario': f"{c.hora_inicio.strftime('%H:%M')} - {c.hora_fin.strftime('%H:%M')}",
            'area': c.get_area_coordinacion_display(),
            'creado_por': c.creado_por.username if c.creado_por else 'Sistema',
            'periodo': c.periodo,
        }

    # Verificar cruce de curso incluso antes de completar las horas
    cc = []
    if materia_id and str(materia_id).isdigit() and profesor_id and str(profesor_id).isdigit() and periodo:
        cruces_c = Asignacion.buscar_cruces_globales(
            profesor_id=int(profesor_id),
            espacio_id=None,
            dia_semana=None,
            hora_inicio=None,
            hora_fin=None,
            periodo=periodo,
            exclude_pk=int(exclude_pk) if exclude_pk and exclude_pk.isdigit() else None,
            exclude_pks=exclude_pks,
            materia_id=int(materia_id),
            grupo=grupo,
        )
        cc = [serializar(c) for c in cruces_c['cruces_curso']]

    if not (hora_inicio_str and hora_fin_str):
        return JsonResponse({
            'valido': len(cc) == 0,
            'incompleto': True,
            'cruces_profesor': [],
            'cruces_espacio': [],
            'cruces_curso': cc,
            'jornada': None,
            'error_doctor_noche': '',
        })

    try:
        hora_inicio = datetime.strptime(hora_inicio_str, '%H:%M').time()
        hora_fin = datetime.strptime(hora_fin_str, '%H:%M').time()
    except ValueError:
        return JsonResponse({'valido': False, 'error': 'Formato de hora inválido.', 'cruces_curso': cc, 'jornada': None})

    if hora_inicio >= hora_fin:
        return JsonResponse({
            'valido': False,
            'error': 'La hora de inicio debe ser anterior a la hora de fin.',
            'cruces_profesor': [],
            'cruces_espacio': [],
            'cruces_curso': cc,
            'jornada': None,
        })

    info_jornada = obtener_jornada_info(dia_semana, hora_inicio, hora_fin)

    prof_obj = None
    if profesor_id and str(profesor_id).isdigit():
        prof_obj = Profesor.objects.filter(pk=int(profesor_id)).first()
    error_doctor_noche = validar_doctor_en_noche(prof_obj, hora_inicio, hora_fin)

    if not (dia_semana and periodo):
        return JsonResponse({
            'valido': info_jornada['es_valida'] and not bool(error_doctor_noche) and len(cc) == 0,
            'incompleto': True,
            'cruces_profesor': [],
            'cruces_espacio': [],
            'cruces_curso': cc,
            'jornada': info_jornada,
            'error_doctor_noche': error_doctor_noche,
        })

    cruces = Asignacion.buscar_cruces_globales(
        profesor_id=int(profesor_id) if profesor_id and profesor_id.isdigit() else None,
        espacio_id=int(espacio_id) if espacio_id and espacio_id.isdigit() else None,
        dia_semana=dia_semana,
        hora_inicio=hora_inicio,
        hora_fin=hora_fin,
        periodo=periodo,
        exclude_pk=int(exclude_pk) if exclude_pk and exclude_pk.isdigit() else None,
        exclude_pks=exclude_pks,
        materia_id=int(materia_id) if materia_id and str(materia_id).isdigit() else None,
        grupo=grupo,
    )

    cp = [serializar(c) for c in cruces['cruces_profesor']]
    ce = [serializar(c) for c in cruces['cruces_espacio']]
    cc = [serializar(c) for c in cruces['cruces_curso']]

    error_disponibilidad_espacio = ''
    if espacio_id and espacio_id.isdigit():
        esp_chk = EspacioFisico.objects.prefetch_related('disponibilidades').filter(pk=int(espacio_id)).first()
        if esp_chk:
            hab_e, msg_e = esp_chk.esta_habilitado_en_franja(dia_semana, hora_inicio, hora_fin)
            if not hab_e:
                error_disponibilidad_espacio = msg_e

    return JsonResponse({
        'valido': (
            len(cp) == 0 and len(ce) == 0 and len(cc) == 0
            and info_jornada['es_valida']
            and not bool(error_doctor_noche)
            and not bool(error_disponibilidad_espacio)
        ),
        'incompleto': False,
        'cruces_profesor': cp,
        'cruces_espacio': ce,
        'cruces_curso': cc,
        'jornada': info_jornada,
        'error_doctor_noche': error_doctor_noche,
        'error_disponibilidad_espacio': error_disponibilidad_espacio,
    })


@login_required_custom
def espacios_disponibles_api(request):
    """
    Retorna en tiempo real el estado de disponibilidad de todos los espacios físicos activos
    para un día, rango horario y periodo determinados: 'libre', 'ocupado' o 'no_habilitado'.
    """
    dia_semana = request.GET.get('dia_semana', '').strip()
    hora_inicio_str = request.GET.get('hora_inicio', '').strip()
    hora_fin_str = request.GET.get('hora_fin', '').strip()
    periodo = request.GET.get('periodo', '').strip() or ConfiguracionSistema.get_periodo_activo()
    exclude_pk = request.GET.get('exclude_pk', '').strip()
    exclude_pks_raw = request.GET.get('exclude_pks', '').strip()
    exclude_pks = [int(x) for x in exclude_pks_raw.split(',') if x.strip().isdigit()]
    if exclude_pk.isdigit():
        exclude_pks.append(int(exclude_pk))

    hora_inicio = hora_fin = None
    if hora_inicio_str and hora_fin_str:
        try:
            hora_inicio = datetime.strptime(hora_inicio_str, '%H:%M').time()
            hora_fin = datetime.strptime(hora_fin_str, '%H:%M').time()
        except ValueError:
            hora_inicio = hora_fin = None

    espacios_qs = EspacioFisico.objects.filter(activo=True).select_related('sede').prefetch_related('disponibilidades').order_by('sede__nombre', 'tipo', 'nombre')

    ocupados_map = {}
    if dia_semana and hora_inicio and hora_fin and hora_inicio < hora_fin:
        asigs_occ = Asignacion.objects.filter(
            activa=True,
            periodo=periodo,
            dia_semana=dia_semana,
            espacio__isnull=False,
            hora_inicio__lt=hora_fin,
            hora_fin__gt=hora_inicio,
        ).select_related('profesor', 'materia')
        if exclude_pks:
            asigs_occ = asigs_occ.exclude(pk__in=exclude_pks)
        for a in asigs_occ:
            ocupados_map.setdefault(a.espacio_id, []).append(
                f"{a.materia.codigo} {a.materia.nombre} — {a.profesor.nombres} ({a.hora_inicio.strftime('%H:%M')}-{a.hora_fin.strftime('%H:%M')})"
            )

    lista = []
    libres_aulas = 0
    libres_labs = 0
    for e in espacios_qs:
        etq_tipo = 'Lab.' if e.es_laboratorio else 'Aula'
        base_lbl = f"[{etq_tipo}] {e.nombre} — {e.sede.nombre} (Cap. {e.capacidad})"
        if not (dia_semana and hora_inicio and hora_fin and hora_inicio < hora_fin):
            if not e.disponible_para_asignacion:
                estado = 'no_habilitado'
                detalle = e.nota_disponibilidad or 'Marcado como no disponible'
            else:
                estado = 'libre'
                detalle = e.estado_disponibilidad_label
        else:
            hab, motivo_nh = e.esta_habilitado_en_franja(dia_semana, hora_inicio, hora_fin)
            if not hab:
                estado = 'no_habilitado'
                detalle = motivo_nh
            elif e.pk in ocupados_map:
                estado = 'ocupado'
                detalle = 'Ocupado: ' + '; '.join(ocupados_map[e.pk])
            else:
                estado = 'libre'
                detalle = 'Disponible en esta franja'
                if e.es_laboratorio:
                    libres_labs += 1
                else:
                    libres_aulas += 1

        lista.append({
            'id': str(e.pk),
            'nombre': e.nombre,
            'tipo': e.tipo,
            'sede': e.sede.nombre,
            'capacidad': e.capacidad,
            'label_base': base_lbl,
            'estado': estado,
            'detalle': detalle,
        })

    return JsonResponse({
        'ok': True,
        'periodo': periodo,
        'franja_evaluada': bool(dia_semana and hora_inicio and hora_fin and hora_inicio < hora_fin),
        'libres_aulas': libres_aulas,
        'libres_labs': libres_labs,
        'espacios': lista,
    })


@login_required_custom
def horario_docentes(request):
    """Lista de todos los profesores con su resumen de carga horaria semanal."""
    periodo = request.GET.get('periodo', '').strip()
    profesores = Profesor.objects.filter(activo=True).order_by('nombres')
    periodos = list(
        Asignacion.objects.values_list('periodo', flat=True).distinct().order_by('-periodo')
    )

    resumen = []
    for profesor in profesores:
        qs = Asignacion.objects.filter(profesor=profesor, activa=True).select_related(
            'materia', 'espacio', 'espacio__sede'
        )
        if periodo:
            qs = qs.filter(periodo=periodo)
        asigs = list(qs)
        horas, minutos, _ = calcular_horas_asignaciones(asigs)
        h_acad = sum((a.horas_academicas() for a in asigs), Decimal('0.00')).quantize(Decimal('0.01'))
        h_acad_txt = f"{int(h_acad)}" if h_acad == int(h_acad) else f"{h_acad}"
        dias_set = sorted({a.dia_semana for a in asigs if a.dia_semana})
        areas_set = sorted({a.get_area_coordinacion_display() for a in asigs})
        cruces, _ = detectar_cruces_en_lista(asigs)

        resumen.append({
            'profesor': profesor,
            'total_asignaciones': len(asigs),
            'total_horas': horas,
            'total_minutos': minutos,
            'total_horas_acad_txt': h_acad_txt,
            'num_dias': len(dias_set),
            'areas': areas_set,
            'num_cruces': len(cruces),
        })

    return render(request, 'asignaciones/horario_docentes.html', {
        'resumen': resumen,
        'periodos': periodos,
        'periodo_filtro': periodo,
    })


@login_required_custom
def horario_docente_detalle(request, profesor_id):
    """Vista detallada del horario semanal de un docente (todas las coordinaciones)."""
    profesor = get_object_or_404(Profesor, pk=profesor_id)
    periodo = request.GET.get('periodo', '').strip()

    qs = Asignacion.objects.filter(profesor=profesor, activa=True).select_related(
        'materia', 'materia__programa', 'espacio', 'espacio__sede', 'creado_por'
    ).prefetch_related('materias_fusionadas__programa').order_by('hora_inicio')
    if periodo:
        qs = qs.filter(periodo=periodo)

    asignaciones = list(qs)
    periodos = list(
        Asignacion.objects.filter(profesor=profesor).values_list('periodo', flat=True).distinct().order_by('-periodo')
    )

    horario_semanal = []
    cruces_horario = []

    for dia_key, dia_nombre in DIAS_SEMANA_ORDEN:
        asigs_dia = [a for a in asignaciones if a.dia_semana == dia_key]
        asigs_dia.sort(key=lambda a: a.hora_inicio)
        horas_dia, minutos_dia, _ = calcular_horas_asignaciones(asigs_dia)

        for i, a in enumerate(asigs_dia):
            for b in asigs_dia[i + 1:]:
                if a.periodo == b.periodo and a.hora_inicio < b.hora_fin and a.hora_fin > b.hora_inicio:
                    a.tiene_cruce = True
                    b.tiene_cruce = True
                    cruces_horario.append({
                        'dia': dia_nombre,
                        'periodo': a.periodo,
                        'materia1': f"{a.materia.codigo} - {a.materia.nombre}",
                        'area1': a.get_area_coordinacion_display(),
                        'horario1': f"{a.hora_inicio.strftime('%H:%M')}-{a.hora_fin.strftime('%H:%M')}",
                        'espacio1': a.espacio_display,
                        'materia2': f"{b.materia.codigo} - {b.materia.nombre}",
                        'area2': b.get_area_coordinacion_display(),
                        'horario2': f"{b.hora_inicio.strftime('%H:%M')}-{b.hora_fin.strftime('%H:%M')}",
                        'espacio2': b.espacio_display,
                    })

        horario_semanal.append({
            'dia_key': dia_key,
            'dia_nombre': dia_nombre,
            'asignaciones': asigs_dia,
            'horas': horas_dia,
            'minutos': minutos_dia,
            'tiene_clases': len(asigs_dia) > 0,
        })

    horas_total, minutos_total, _ = calcular_horas_asignaciones(asignaciones)
    dias_activos = sum(1 for d in horario_semanal if d['tiene_clases'])
    matriz_horario = construir_matriz_horario(asignaciones)

    return render(request, 'asignaciones/horario_docente_detalle.html', {
        'profesor': profesor,
        'horario_semanal': horario_semanal,
        'matriz_horario': matriz_horario,
        'total_asignaciones': len(asignaciones),
        'total_horas': horas_total,
        'total_minutos': minutos_total,
        'total_horas_acad_txt': matriz_horario['total_horas_acad_txt'],
        'dias_activos': dias_activos,
        'cruces_horario': cruces_horario,
        'periodos': periodos,
        'periodo_filtro': periodo,
    })


@login_required_custom
def horario_espacios(request):
    """Vista en tiempo real de ocupación y disponibilidad de Aulas y Laboratorios para todos los roles."""
    periodo_activo = ConfiguracionSistema.get_periodo_activo()
    periodo = request.GET.get('periodo', '').strip()
    if 'periodo' not in request.GET and periodo_activo:
        periodo = periodo_activo
    tipo = request.GET.get('tipo', '').strip()
    sede_id = request.GET.get('sede', '').strip()
    cap_min = request.GET.get('cap_min', '').strip()
    cap_max = request.GET.get('cap_max', '').strip()
    dia_consulta = request.GET.get('dia', '').strip()
    hi_str = request.GET.get('hora_inicio', '').strip()
    hf_str = request.GET.get('hora_fin', '').strip()
    solo_libres = request.GET.get('solo_libres', '').strip() in ('1', 'true', 'on')

    hi_obj = hf_obj = None
    franja_valida = False
    if dia_consulta and hi_str and hf_str:
        try:
            hi_obj = datetime.strptime(hi_str, '%H:%M').time()
            hf_obj = datetime.strptime(hf_str, '%H:%M').time()
            if hi_obj < hf_obj:
                franja_valida = True
        except ValueError:
            franja_valida = False

    espacios_qs = EspacioFisico.objects.filter(activo=True).select_related('sede').prefetch_related('disponibilidades')
    if tipo:
        espacios_qs = espacios_qs.filter(tipo=tipo)
    if sede_id:
        espacios_qs = espacios_qs.filter(sede_id=sede_id)
    if cap_min.isdigit():
        espacios_qs = espacios_qs.filter(capacidad__gte=int(cap_min))
    if cap_max.isdigit():
        espacios_qs = espacios_qs.filter(capacidad__lte=int(cap_max))

    periodos = sorted(
        set(Asignacion.objects.values_list('periodo', flat=True).distinct()) | ({periodo_activo} if periodo_activo else set()),
        reverse=True,
    )

    resumen = []
    tot_libres_franja = 0
    tot_ocupados_franja = 0
    tot_inhabilitados = 0

    for esp in espacios_qs:
        qs = Asignacion.objects.filter(espacio=esp, activa=True).select_related('materia', 'profesor')
        if periodo:
            qs = qs.filter(periodo=periodo)
        asigs = list(qs)
        horas, minutos, _ = calcular_horas_asignaciones(asigs)
        matriz_tmp = construir_matriz_horario(asigs, espacio=esp)

        estado_franja = ''
        detalle_franja = ''
        if franja_valida:
            hab, motivo_nh = esp.esta_habilitado_en_franja(dia_consulta, hi_obj, hf_obj)
            if not hab:
                estado_franja = 'no_habilitado'
                detalle_franja = motivo_nh
                tot_inhabilitados += 1
            else:
                choques = [
                    a for a in asigs
                    if a.dia_semana == dia_consulta and a.hora_inicio < hf_obj and a.hora_fin > hi_obj
                ]
                if choques:
                    estado_franja = 'ocupado'
                    detalle_franja = f"{choques[0].materia.codigo} {choques[0].materia.nombre} ({choques[0].profesor.nombres})"
                    tot_ocupados_franja += 1
                else:
                    estado_franja = 'libre'
                    detalle_franja = 'Disponible para asignar'
                    tot_libres_franja += 1
            if solo_libres and estado_franja != 'libre':
                continue
        elif solo_libres:
            if not esp.disponible_para_asignacion or matriz_tmp['bloques_libres'] <= 0:
                continue

        resumen.append({
            'espacio': esp,
            'total_asignaciones': len(asigs),
            'total_horas': horas,
            'total_minutos': minutos,
            'total_horas_acad_txt': matriz_tmp['total_horas_acad_txt'],
            'dias_ocupados': len({a.dia_semana for a in asigs}),
            'bloques_habilitados': matriz_tmp['bloques_habilitados'],
            'bloques_ocupados': matriz_tmp['bloques_ocupados'],
            'bloques_libres': matriz_tmp['bloques_libres'],
            'pct_ocupacion': matriz_tmp['pct_ocupacion'],
            'estado_franja': estado_franja,
            'detalle_franja': detalle_franja,
        })

    return render(request, 'asignaciones/horario_espacios.html', {
        'resumen': resumen,
        'periodos': periodos,
        'periodo_filtro': periodo,
        'tipo_filtro': tipo,
        'sede_filtro': sede_id,
        'cap_min_filtro': cap_min,
        'cap_max_filtro': cap_max,
        'dia_filtro': dia_consulta,
        'hora_inicio_filtro': hi_str,
        'hora_fin_filtro': hf_str,
        'solo_libres_filtro': solo_libres,
        'franja_valida': franja_valida,
        'tot_libres_franja': tot_libres_franja,
        'tot_ocupados_franja': tot_ocupados_franja,
        'tot_inhabilitados': tot_inhabilitados,
        'dias_choices': Asignacion.DIA_CHOICES[:6],
        'sedes': Sede.objects.filter(activa=True),
        'tipos': EspacioFisico.TIPO_CHOICES,
    })


@login_required_custom
def horario_espacio_detalle(request, espacio_id):
    """Detalle en tiempo real de ocupación y disponibilidad semanal de un Aula o Laboratorio para todos los roles."""
    espacio = get_object_or_404(
        EspacioFisico.objects.select_related('sede').prefetch_related('disponibilidades'),
        pk=espacio_id,
    )
    periodo_activo = ConfiguracionSistema.get_periodo_activo()
    periodo = request.GET.get('periodo', '').strip()
    if 'periodo' not in request.GET and periodo_activo:
        periodo = periodo_activo

    qs = Asignacion.objects.filter(espacio=espacio, activa=True).select_related(
        'materia', 'materia__programa', 'profesor', 'creado_por'
    ).prefetch_related('materias_fusionadas__programa').order_by('hora_inicio')
    if periodo:
        qs = qs.filter(periodo=periodo)
    asignaciones = list(qs)

    periodos = sorted(
        set(Asignacion.objects.filter(espacio=espacio).values_list('periodo', flat=True).distinct())
        | ({periodo_activo} if periodo_activo else set()),
        reverse=True,
    )

    horario_semanal = []
    for dia_key, dia_nombre in DIAS_SEMANA_ORDEN:
        asigs_dia = [a for a in asignaciones if a.dia_semana == dia_key]
        asigs_dia.sort(key=lambda a: a.hora_inicio)
        horas_dia, minutos_dia, _ = calcular_horas_asignaciones(asigs_dia)
        horario_semanal.append({
            'dia_key': dia_key,
            'dia_nombre': dia_nombre,
            'asignaciones': asigs_dia,
            'horas': horas_dia,
            'minutos': minutos_dia,
            'tiene_clases': len(asigs_dia) > 0,
        })

    horas_total, minutos_total, _ = calcular_horas_asignaciones(asignaciones)
    matriz_horario = construir_matriz_horario(asignaciones, espacio=espacio)
    return render(request, 'asignaciones/horario_espacio_detalle.html', {
        'espacio': espacio,
        'horario_semanal': horario_semanal,
        'matriz_horario': matriz_horario,
        'total_asignaciones': len(asignaciones),
        'total_horas': horas_total,
        'total_minutos': minutos_total,
        'total_horas_acad_txt': matriz_horario['total_horas_acad_txt'],
        'periodos': periodos,
        'periodo_filtro': periodo,
    })


@login_required_custom
def horario_programas(request):
    """Lista de todos los programas académicos con su resumen de bloques y cursos fusionados."""
    periodo = request.GET.get('periodo', '').strip()
    query = request.GET.get('q', '').strip()

    programas_qs = Programa.objects.filter(activo=True).order_by('nombre')
    if query:
        programas_qs = programas_qs.filter(Q(nombre__icontains=query) | Q(codigo__icontains=query))

    periodos = list(
        Asignacion.objects.values_list('periodo', flat=True).distinct().order_by('-periodo')
    )

    asigs_qs = Asignacion.objects.filter(activa=True).select_related(
        'materia', 'materia__programa', 'profesor', 'espacio'
    ).prefetch_related('materias_fusionadas__programa')
    if periodo:
        asigs_qs = asigs_qs.filter(periodo=periodo)
    asigs_all = list(asigs_qs)

    asigs_por_prog = {}
    for a in asigs_all:
        pids = set()
        if a.materia and a.materia.programa_id:
            pids.add(a.materia.programa_id)
        for mf in a.cursos_fusionados_lista():
            if mf.programa_id:
                pids.add(mf.programa_id)
        for pid in pids:
            asigs_por_prog.setdefault(pid, []).append(a)

    resumen = []
    for prog in programas_qs:
        asigs = asigs_por_prog.get(prog.pk, [])
        horas, minutos, _ = calcular_horas_asignaciones(asigs)
        h_acad = sum((a.horas_academicas() for a in asigs), Decimal('0.00')).quantize(Decimal('0.01'))
        h_acad_txt = f"{int(h_acad)}" if h_acad == int(h_acad) else f"{h_acad}"
        fusionados_cnt = sum(1 for a in asigs if a.es_fusionado)
        resumen.append({
            'programa': prog,
            'total_cursos': Materia.objects.filter(activo=True, programa=prog).count(),
            'total_asignaciones': len(asigs),
            'total_fusionados': fusionados_cnt,
            'total_horas': horas,
            'total_minutos': minutos,
            'total_horas_acad_txt': h_acad_txt,
        })

    return render(request, 'asignaciones/horario_programas.html', {
        'resumen': resumen,
        'periodos': periodos,
        'periodo_filtro': periodo,
        'query': query,
    })


@login_required_custom
def horario_programa_detalle(request, programa_id):
    """Horario semanal de un Programa Académico mostrando cursos propios y cursos fusionados con otros programas."""
    programa = get_object_or_404(Programa, pk=programa_id)
    periodo = request.GET.get('periodo', '').strip()
    semestre = request.GET.get('semestre', '').strip()
    malla = request.GET.get('malla', '').strip()
    solo_fusionados = request.GET.get('fusionados', '').strip() == '1'

    qs = Asignacion.objects.filter(activa=True).filter(
        Q(materia__programa=programa) | Q(materias_fusionadas__programa=programa)
    ).select_related(
        'profesor', 'materia', 'materia__programa', 'espacio', 'espacio__sede', 'creado_por'
    ).prefetch_related('materias_fusionadas__programa').distinct().order_by('hora_inicio')

    if periodo:
        qs = qs.filter(periodo=periodo)

    asignaciones = []
    for a in qs:
        info_p = a.info_para_programa(programa.pk)
        a.info_programa = info_p
        curso_loc = info_p['curso_local']
        if semestre and semestre.isdigit() and curso_loc.semestre != int(semestre):
            continue
        if malla and (curso_loc.tipo_malla or '') != malla:
            continue
        if solo_fusionados and not info_p['es_fusionado']:
            continue
        asignaciones.append(a)

    periodos = list(
        Asignacion.objects.filter(
            Q(materia__programa=programa) | Q(materias_fusionadas__programa=programa)
        ).values_list('periodo', flat=True).distinct().order_by('-periodo')
    )
    mallas = list(
        Materia.objects.filter(programa=programa).exclude(tipo_malla='').values_list('tipo_malla', flat=True).distinct().order_by('tipo_malla')
    )
    semestres = list(
        Materia.objects.filter(programa=programa).values_list('semestre', flat=True).distinct().order_by('semestre')
    )

    horas_total, minutos_total, _ = calcular_horas_asignaciones(asignaciones)
    matriz_horario = construir_matriz_horario(asignaciones)
    total_fusionados = sum(1 for a in asignaciones if a.info_programa['es_fusionado'])

    return render(request, 'asignaciones/horario_programa_detalle.html', {
        'programa': programa,
        'asignaciones': asignaciones,
        'matriz_horario': matriz_horario,
        'total_asignaciones': len(asignaciones),
        'total_fusionados': total_fusionados,
        'total_horas': horas_total,
        'total_minutos': minutos_total,
        'total_horas_acad_txt': matriz_horario['total_horas_acad_txt'],
        'periodos': periodos,
        'periodo_filtro': periodo,
        'semestres': semestres,
        'semestre_filtro': semestre,
        'mallas': mallas,
        'malla_filtro': malla,
        'solo_fusionados': solo_fusionados,
    })
