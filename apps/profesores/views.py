"""Vistas del módulo de Profesores (solo Admin crea/edita/elimina)."""
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.contrib import messages
from django.db.models import Q, ProtectedError

from .models import Profesor
from .forms import ProfesorForm
from .excel_importer import importar_profesores_desde_excel, generar_plantilla_profesores_excel
from .unificador import detectar_pares_duplicados, unificar_par_profesores
from apps.auth_app.decorators import admin_required, admin_o_asistente_required, login_required_custom


@login_required_custom
def profesor_lista(request):
    query = request.GET.get('q', '')
    area = request.GET.get('area', '')
    solo_provisionales = request.GET.get('provisionales', '') == '1'
    profesores = Profesor.objects.all()
    if query:
        profesores = profesores.filter(
            Q(nombres__icontains=query) |
            Q(identificacion__icontains=query) |
            Q(especialidad__icontains=query)
        )
    if area:
        profesores = profesores.filter(area=area)
    if solo_provisionales:
        profesores = profesores.filter(es_por_contratar=True)
    num_duplicados = len(detectar_pares_duplicados()) if request.user.es_admin else 0
    total_provisionales = Profesor.objects.filter(es_por_contratar=True).count()
    return render(request, 'profesores/profesor_lista.html', {
        'profesores': profesores,
        'query': query,
        'area_filtro': area,
        'solo_provisionales': solo_provisionales,
        'total_provisionales': total_provisionales,
        'areas': Profesor.AREA_CHOICES,
        'vinculaciones': Profesor.TIPO_VINCULACION_CHOICES,
        'siguiente_num_nuevo': Profesor.siguiente_numero_nuevo(),
        'num_duplicados': num_duplicados,
    })


@admin_required
def profesor_crear_nuevo(request):
    """Crea uno o varios profesores provisionales consecutivos (PROFESOR NUEVO_1, PROFESOR NUEVO_2, ...)."""
    if request.method == 'POST':
        area = request.POST.get('area', '').strip() or Profesor.AREA_CIENCIAS_EXACTAS
        tipo_vinculacion = request.POST.get('tipo_vinculacion', '').strip() or Profesor.VINC_TC
        especialidad = request.POST.get('especialidad', '').strip()
        try:
            cantidad = max(1, min(10, int(request.POST.get('cantidad', '1'))))
        except ValueError:
            cantidad = 1

        creados = []
        for _ in range(cantidad):
            p = Profesor.crear_profesor_nuevo(
                area=area,
                tipo_vinculacion=tipo_vinculacion,
                especialidad=especialidad,
            )
            creados.append(p.nombres)

        if len(creados) == 1:
            messages.success(
                request,
                f'Se creó el profesor provisional "{creados[0]}" (Por contratar). '
                'Ya puedes asignarle horarios y luego editarlo con los datos reales al contratar.'
            )
        else:
            messages.success(
                request,
                f'Se crearon {len(creados)} profesores provisionales: {", ".join(creados)}. '
                'Ya puedes asignarles horarios y luego editarlos con los datos reales.'
            )
    return redirect('profesores:lista')


@admin_required
def profesor_crear(request):
    if request.method == 'POST':
        form = ProfesorForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Profesor registrado exitosamente.')
            return redirect('profesores:lista')
    else:
        form = ProfesorForm()
    return render(request, 'profesores/profesor_form.html', {
        'form': form, 'titulo': 'Registrar Profesor', 'accion': 'Guardar'
    })


@admin_o_asistente_required
def profesor_editar(request, pk):
    profesor = get_object_or_404(Profesor, pk=pk)
    era_provisional = profesor.es_por_contratar
    if request.method == 'POST':
        form = ProfesorForm(request.POST, instance=profesor)
        if form.is_valid():
            prof = form.save(commit=False)
            # Si era provisional y ya se reemplazaron el nombre y la identificación temporal por datos reales,
            # desmarcar automáticamente "Por contratar".
            nom_up = (prof.nombres or '').strip().upper()
            id_up = (prof.identificacion or '').strip().upper()
            if (
                era_provisional
                and not nom_up.startswith('PROFESOR NUEVO')
                and not nom_up.startswith('NUEVO')
                and not id_up.startswith('NUEVO-')
                and not id_up.startswith('PEND-')
            ):
                prof.es_por_contratar = False
            prof.save()
            messages.success(request, f'Profesor "{prof.nombres}" actualizado exitosamente.')
            return redirect('profesores:lista')
    else:
        form = ProfesorForm(instance=profesor)
    return render(request, 'profesores/profesor_form.html', {
        'form': form,
        'profesor_actual': profesor,
        'titulo': 'Editar Profesor',
        'accion': 'Actualizar',
    })


@admin_required
def profesor_eliminar(request, pk):
    profesor = get_object_or_404(Profesor, pk=pk)
    if request.method == 'POST':
        try:
            profesor.delete()
            messages.success(request, 'Profesor eliminado exitosamente.')
        except ProtectedError:
            messages.error(
                request,
                f'No se puede eliminar a "{profesor.nombres}" porque tiene asignaciones registradas. '
                'Puede editarlo y desactivar su estado.'
            )
        return redirect('profesores:lista')
    return render(request, 'profesores/profesor_confirmar_eliminar.html', {'profesor': profesor})


@admin_required
def profesor_importar(request):
    """Importación masiva de profesores desde Excel (.xlsx)."""
    resultado = None
    if request.method == 'POST':
        archivo = request.FILES.get('archivo_excel')
        if not archivo:
            messages.error(request, 'Debe seleccionar un archivo Excel (.xlsx).')
        elif not archivo.name.lower().endswith('.xlsx'):
            messages.error(request, 'Formato no válido. Suba un archivo con extensión .xlsx.')
        else:
            try:
                resultado = importar_profesores_desde_excel(archivo)
                if resultado['ok']:
                    messages.success(
                        request,
                        f"Importación finalizada: {resultado['creados']} profesor(es) creado(s), "
                        f"{resultado['actualizados']} actualizado(s), {resultado['omitidos']} omitido(s)."
                    )
                else:
                    messages.error(request, resultado['error'])
            except Exception as exc:
                messages.error(request, f'Error al leer el archivo Excel: {exc}')

    return render(request, 'profesores/profesor_importar.html', {
        'resultado': resultado,
    })


@admin_required
def profesor_unificar(request):
    """Detecta y unifica profesores duplicados (ej. PEND-XXXX vs registro oficial con cédula y apellidos primero)."""
    resultados = []

    if request.method == 'POST':
        modo = request.POST.get('modo', 'lote')

        if modo == 'manual':
            oficial_id = request.POST.get('oficial_id', '').strip()
            duplicado_id = request.POST.get('duplicado_id', '').strip()
            if not (oficial_id.isdigit() and duplicado_id.isdigit()):
                messages.error(request, 'Debe seleccionar ambos profesores para unificar manualmente.')
            elif oficial_id == duplicado_id:
                messages.error(request, 'El profesor oficial y el duplicado no pueden ser el mismo registro.')
            else:
                prof_of = get_object_or_404(Profesor, pk=int(oficial_id))
                prof_dup = get_object_or_404(Profesor, pk=int(duplicado_id))
                res = unificar_par_profesores(prof_of, prof_dup)
                resultados.append(res)
                messages.success(
                    request,
                    f'Unificado correctamente: "{res["eliminado"]}" ({res["identificacion_eliminada"]}) '
                    f'→ "{res["oficial"]}" ({res["identificacion_oficial"]}). '
                    f'Se transfirieron {res["asignaciones_movidas"]} asignación(es) y {res["funciones_movidas"]} función(es) adicional(es).'
                )
        else:
            pares_seleccionados = request.POST.getlist('par_unificar')
            if not pares_seleccionados:
                messages.warning(request, 'No seleccionó ningún par para unificar.')
            else:
                tot_asig = 0
                tot_func = 0
                for item in pares_seleccionados:
                    partes = item.split(':')
                    if len(partes) != 2 or not (partes[0].isdigit() and partes[1].isdigit()):
                        continue
                    prof_of = Profesor.objects.filter(pk=int(partes[0])).first()
                    prof_dup = Profesor.objects.filter(pk=int(partes[1])).first()
                    if not prof_of or not prof_dup or prof_of.pk == prof_dup.pk:
                        continue
                    res = unificar_par_profesores(prof_of, prof_dup)
                    resultados.append(res)
                    tot_asig += res['asignaciones_movidas']
                    tot_func += res['funciones_movidas']

                if resultados:
                    messages.success(
                        request,
                        f'Se unificaron {len(resultados)} profesor(es) duplicado(s). '
                        f'Se transfirieron {tot_asig} asignación(es) y {tot_func} registro(s) de Funciones Adicionales '
                        f'hacia los registros oficiales con cédula real y apellidos primero.'
                    )

    pares = detectar_pares_duplicados()
    todos_profesores = Profesor.objects.all().order_by('nombres')

    return render(request, 'profesores/profesor_unificar.html', {
        'pares': pares,
        'resultados': resultados,
        'todos_profesores': todos_profesores,
    })


@admin_required
def profesor_plantilla_excel(request):
    buf = generar_plantilla_profesores_excel()
    content = buf.getvalue()
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="Plantilla_Profesores_CBSH.xlsx"'
    response['Content-Length'] = len(content)
    return response
