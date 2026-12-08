"""Vistas del módulo de Profesores (solo Admin crea/edita/elimina)."""
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.contrib import messages
from django.db.models import Q, ProtectedError

from .models import Profesor
from .forms import ProfesorForm
from .excel_importer import importar_profesores_desde_excel, generar_plantilla_profesores_excel
from apps.auth_app.decorators import admin_required, admin_o_asistente_required, login_required_custom


@login_required_custom
def profesor_lista(request):
    query = request.GET.get('q', '')
    area = request.GET.get('area', '')
    profesores = Profesor.objects.all()
    if query:
        profesores = profesores.filter(
            Q(nombres__icontains=query) |
            Q(identificacion__icontains=query) |
            Q(especialidad__icontains=query)
        )
    if area:
        profesores = profesores.filter(area=area)
    return render(request, 'profesores/profesor_lista.html', {
        'profesores': profesores,
        'query': query,
        'area_filtro': area,
        'areas': Profesor.AREA_CHOICES,
    })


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
    if request.method == 'POST':
        form = ProfesorForm(request.POST, instance=profesor)
        if form.is_valid():
            form.save()
            messages.success(request, 'Profesor actualizado exitosamente.')
            return redirect('profesores:lista')
    else:
        form = ProfesorForm(instance=profesor)
    return render(request, 'profesores/profesor_form.html', {
        'form': form, 'titulo': 'Editar Profesor', 'accion': 'Actualizar'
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
