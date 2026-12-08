"""Vistas del módulo de Programas y Cursos (solo Admin crea/edita/elimina)."""
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.contrib import messages
from django.db.models import Q, ProtectedError

from .models import Programa, Materia
from .forms import ProgramaForm, MateriaForm
from .excel_importer import importar_cursos_desde_excel, generar_plantilla_cursos_excel
from apps.auth_app.decorators import admin_required, login_required_custom


# ==============================================================================
# PROGRAMAS
# ==============================================================================

@login_required_custom
def programa_lista(request):
    programas = Programa.objects.all()
    return render(request, 'materias/programa_lista.html', {'programas': programas})


@admin_required
def programa_crear(request):
    if request.method == 'POST':
        form = ProgramaForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Programa registrado exitosamente.')
            return redirect('materias:programa_lista')
    else:
        form = ProgramaForm()
    return render(request, 'materias/programa_form.html', {
        'form': form, 'titulo': 'Registrar Programa', 'accion': 'Guardar'
    })


@admin_required
def programa_editar(request, pk):
    programa = get_object_or_404(Programa, pk=pk)
    if request.method == 'POST':
        form = ProgramaForm(request.POST, instance=programa)
        if form.is_valid():
            form.save()
            messages.success(request, 'Programa actualizado exitosamente.')
            return redirect('materias:programa_lista')
    else:
        form = ProgramaForm(instance=programa)
    return render(request, 'materias/programa_form.html', {
        'form': form, 'titulo': 'Editar Programa', 'accion': 'Actualizar'
    })


@admin_required
def programa_eliminar(request, pk):
    programa = get_object_or_404(Programa, pk=pk)
    if request.method == 'POST':
        try:
            programa.delete()
            messages.success(request, 'Programa eliminado exitosamente.')
        except ProtectedError:
            messages.error(
                request,
                f'No se puede eliminar el programa "{programa}" porque tiene cursos asociados. '
                'Puede editarlo y desactivar su estado.'
            )
        return redirect('materias:programa_lista')
    return render(request, 'materias/programa_confirmar_eliminar.html', {'programa': programa})


# ==============================================================================
# CURSOS
# ==============================================================================

MALLAS_BASE = [
    'Malla 14, 10 semestres',
    'Malla 21, 10 semestres',
    'Malla 22, 9 semestres',
    'Malla 22, 10 semestres',
]


def _mallas_sugeridas():
    existentes = list(
        Materia.objects.exclude(tipo_malla='').values_list('tipo_malla', flat=True).distinct().order_by('tipo_malla')
    )
    return sorted(set(MALLAS_BASE + existentes))


@login_required_custom
def materia_lista(request):
    query = request.GET.get('q', '')
    programa_id = request.GET.get('programa', '')
    semestre = request.GET.get('semestre', '')
    malla = request.GET.get('malla', '').strip()
    materias = Materia.objects.select_related('programa').all()
    if query:
        materias = materias.filter(
            Q(codigo__icontains=query) |
            Q(nombre__icontains=query) |
            Q(programa__nombre__icontains=query) |
            Q(tipo_malla__icontains=query)
        )
    if programa_id and programa_id.isdigit():
        materias = materias.filter(programa_id=int(programa_id))
    if semestre and semestre.isdigit():
        materias = materias.filter(semestre=int(semestre))
    if malla:
        materias = materias.filter(tipo_malla=malla)

    mallas_disponibles = list(
        Materia.objects.exclude(tipo_malla='').values_list('tipo_malla', flat=True).distinct().order_by('tipo_malla')
    )
    return render(request, 'materias/materia_lista.html', {
        'materias': materias,
        'query': query,
        'programa_filtro': programa_id,
        'semestre_filtro': semestre,
        'malla_filtro': malla,
        'programas': Programa.objects.filter(activo=True),
        'semestres': Materia.SEMESTRE_CHOICES,
        'mallas': mallas_disponibles,
    })


@admin_required
def materia_crear(request):
    if request.method == 'POST':
        form = MateriaForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Curso registrado exitosamente.')
            return redirect('materias:lista')
    else:
        form = MateriaForm()
    return render(request, 'materias/materia_form.html', {
        'form': form, 'titulo': 'Registrar Curso', 'accion': 'Guardar',
        'mallas_sugeridas': _mallas_sugeridas(),
    })


@admin_required
def materia_editar(request, pk):
    materia = get_object_or_404(Materia, pk=pk)
    if request.method == 'POST':
        form = MateriaForm(request.POST, instance=materia)
        if form.is_valid():
            form.save()
            messages.success(request, 'Curso actualizado exitosamente.')
            return redirect('materias:lista')
    else:
        form = MateriaForm(instance=materia)
    return render(request, 'materias/materia_form.html', {
        'form': form, 'titulo': 'Editar Curso', 'accion': 'Actualizar',
        'mallas_sugeridas': _mallas_sugeridas(),
    })


@admin_required
def materia_eliminar(request, pk):
    materia = get_object_or_404(Materia, pk=pk)
    if request.method == 'POST':
        try:
            materia.delete()
            messages.success(request, 'Curso eliminado exitosamente.')
        except ProtectedError:
            messages.error(
                request,
                f'No se puede eliminar el curso "{materia}" porque tiene asignaciones registradas. '
                'Puede editarlo y desactivar su estado.'
            )
        return redirect('materias:lista')
    return render(request, 'materias/materia_confirmar_eliminar.html', {'materia': materia})


@admin_required
def materia_importar(request):
    """Importación masiva de cursos (y programas) desde Excel (.xlsx)."""
    resultado = None
    programas = Programa.objects.filter(activo=True).order_by('nombre')
    if request.method == 'POST':
        archivo = request.FILES.get('archivo_excel')
        prog_id = request.POST.get('programa_default', '').strip()
        programa_default = Programa.objects.filter(pk=int(prog_id)).first() if prog_id.isdigit() else None

        if not archivo:
            messages.error(request, 'Debe seleccionar un archivo Excel (.xlsx).')
        elif not archivo.name.lower().endswith('.xlsx'):
            messages.error(request, 'Formato no válido. Suba un archivo con extensión .xlsx.')
        else:
            try:
                resultado = importar_cursos_desde_excel(archivo, programa_default=programa_default)
                if resultado['ok']:
                    messages.success(
                        request,
                        f"Importación finalizada: {resultado['creados']} curso(s) creado(s), "
                        f"{resultado['actualizados']} actualizado(s), "
                        f"{resultado['programas_creados']} programa(s) nuevo(s)."
                    )
                else:
                    messages.error(request, resultado['error'])
            except Exception as exc:
                messages.error(request, f'Error al leer el archivo Excel: {exc}')

    return render(request, 'materias/materia_importar.html', {
        'resultado': resultado,
        'programas': programas,
    })


@admin_required
def materia_plantilla_excel(request):
    buf = generar_plantilla_cursos_excel()
    content = buf.getvalue()
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="Plantilla_Cursos_CBSH.xlsx"'
    response['Content-Length'] = len(content)
    return response
