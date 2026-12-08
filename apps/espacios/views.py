"""Vistas del módulo de Sedes, Aulas y Laboratorios (solo Admin crea/edita/elimina)."""
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.contrib import messages
from django.db.models import ProtectedError

from .models import Sede, EspacioFisico
from .forms import SedeForm, EspacioFisicoForm
from .excel_importer import importar_espacios_desde_excel, generar_plantilla_espacios_excel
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


@admin_required
def espacio_importar(request):
    """Importación masiva de aulas y laboratorios (y sedes) desde Excel (.xlsx)."""
    resultado = None
    sedes = Sede.objects.filter(activa=True).order_by('nombre')
    if request.method == 'POST':
        archivo = request.FILES.get('archivo_excel')
        sede_id = request.POST.get('sede_default', '').strip()
        tipo_default = request.POST.get('tipo_default', EspacioFisico.TIPO_AULA).strip() or EspacioFisico.TIPO_AULA
        sede_default = Sede.objects.filter(pk=int(sede_id)).first() if sede_id.isdigit() else None

        if not archivo:
            messages.error(request, 'Debe seleccionar un archivo Excel (.xlsx).')
        elif not archivo.name.lower().endswith('.xlsx'):
            messages.error(request, 'Formato no válido. Suba un archivo con extensión .xlsx.')
        else:
            try:
                resultado = importar_espacios_desde_excel(
                    archivo,
                    sede_default=sede_default,
                    tipo_default=tipo_default,
                )
                if resultado['ok']:
                    messages.success(
                        request,
                        f"Importación finalizada: {resultado['creados']} espacio(s) creado(s), "
                        f"{resultado['actualizados']} actualizado(s), "
                        f"{resultado['sedes_creadas']} sede(s) nueva(s)."
                    )
                else:
                    messages.error(request, resultado['error'])
            except Exception as exc:
                messages.error(request, f'Error al leer el archivo Excel: {exc}')

    return render(request, 'espacios/espacio_importar.html', {
        'resultado': resultado,
        'sedes': sedes,
        'tipos': EspacioFisico.TIPO_CHOICES,
    })


@admin_required
def espacio_plantilla_excel(request):
    buf = generar_plantilla_espacios_excel()
    content = buf.getvalue()
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="Plantilla_Aulas_Laboratorios_CBSH.xlsx"'
    response['Content-Length'] = len(content)
    return response
