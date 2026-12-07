"""Vistas del módulo de Profesores (solo Admin crea/edita/elimina)."""
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.db.models import Q, ProtectedError

from .models import Profesor
from .forms import ProfesorForm
from apps.auth_app.decorators import admin_required, login_required_custom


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


@admin_required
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
