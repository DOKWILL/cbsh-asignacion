"""Vistas del módulo de Sedes, Aulas y Laboratorios (solo Admin crea/edita/elimina)."""
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.db.models import ProtectedError

from .models import Sede, EspacioFisico
from .forms import SedeForm, EspacioFisicoForm
from apps.auth_app.decorators import admin_required, login_required_custom


@login_required_custom
def sede_lista(request):
    sedes = Sede.objects.prefetch_related('espacios').all()
    return render(request, 'espacios/sede_lista.html', {'sedes': sedes})


@admin_required
def sede_crear(request):
    if request.method == 'POST':
        form = SedeForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Sede registrada exitosamente.')
            return redirect('espacios:sede_lista')
    else:
        form = SedeForm()
    return render(request, 'espacios/sede_form.html', {
        'form': form, 'titulo': 'Registrar Sede', 'accion': 'Guardar'
    })


@admin_required
def sede_editar(request, pk):
    sede = get_object_or_404(Sede, pk=pk)
    if request.method == 'POST':
        form = SedeForm(request.POST, instance=sede)
        if form.is_valid():
            form.save()
            messages.success(request, 'Sede actualizada exitosamente.')
            return redirect('espacios:sede_lista')
    else:
        form = SedeForm(instance=sede)
    return render(request, 'espacios/sede_form.html', {
        'form': form, 'titulo': 'Editar Sede', 'accion': 'Actualizar'
    })


@admin_required
def sede_eliminar(request, pk):
    sede = get_object_or_404(Sede, pk=pk)
    if request.method == 'POST':
        try:
            sede.delete()
            messages.success(request, 'Sede eliminada exitosamente.')
        except ProtectedError:
            messages.error(
                request,
                f'No se puede eliminar la sede "{sede.nombre}" porque tiene aulas o laboratorios asociados.'
            )
        return redirect('espacios:sede_lista')
    return render(request, 'espacios/sede_confirmar_eliminar.html', {'sede': sede})


@login_required_custom
def espacio_lista(request):
    tipo = request.GET.get('tipo', '')
    sede_id = request.GET.get('sede', '')
    espacios = EspacioFisico.objects.select_related('sede').all()
    if tipo:
        espacios = espacios.filter(tipo=tipo)
    if sede_id:
        espacios = espacios.filter(sede_id=sede_id)
    return render(request, 'espacios/espacio_lista.html', {
        'espacios': espacios,
        'sedes': Sede.objects.all(),
        'tipo_filtro': tipo,
        'sede_filtro': sede_id,
        'tipos': EspacioFisico.TIPO_CHOICES,
    })


@admin_required
def espacio_crear(request):
    tipo_inicial = request.GET.get('tipo', EspacioFisico.TIPO_AULA)
    if request.method == 'POST':
        form = EspacioFisicoForm(request.POST)
        if form.is_valid():
            espacio = form.save()
            messages.success(request, f'{espacio.get_tipo_display()} "{espacio.nombre}" registrado exitosamente.')
            return redirect('espacios:espacio_lista')
    else:
        form = EspacioFisicoForm(initial={'tipo': tipo_inicial})
    return render(request, 'espacios/espacio_form.html', {
        'form': form, 'titulo': 'Registrar Aula / Laboratorio', 'accion': 'Guardar'
    })


@admin_required
def espacio_editar(request, pk):
    espacio = get_object_or_404(EspacioFisico, pk=pk)
    if request.method == 'POST':
        form = EspacioFisicoForm(request.POST, instance=espacio)
        if form.is_valid():
            form.save()
            messages.success(request, 'Espacio físico actualizado exitosamente.')
            return redirect('espacios:espacio_lista')
    else:
        form = EspacioFisicoForm(instance=espacio)
    return render(request, 'espacios/espacio_form.html', {
        'form': form, 'titulo': 'Editar Aula / Laboratorio', 'accion': 'Actualizar'
    })


@admin_required
def espacio_eliminar(request, pk):
    espacio = get_object_or_404(EspacioFisico, pk=pk)
    if request.method == 'POST':
        try:
            espacio.delete()
            messages.success(request, 'Espacio físico eliminado exitosamente.')
        except ProtectedError:
            messages.error(
                request,
                f'No se puede eliminar "{espacio.nombre}" porque tiene asignaciones asociadas. '
                'Puede editarlo y desactivarlo.'
            )
        return redirect('espacios:espacio_lista')
    return render(request, 'espacios/espacio_confirmar_eliminar.html', {'espacio': espacio})
