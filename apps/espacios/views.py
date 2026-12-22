"""Vistas del módulo de Sedes, Aulas y Laboratorios (solo Admin crea/edita/elimina)."""
from datetime import datetime
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.contrib import messages
from django.db import transaction
from django.db.models import ProtectedError

from .models import (
    Sede,
    EspacioFisico,
    DisponibilidadEspacio,
    FRANJAS_DISPONIBILIDAD_CATALOGO,
    DIAS_DISPONIBILIDAD_CHOICES,
)
from .forms import SedeForm, EspacioFisicoForm
from .excel_importer import importar_espacios_desde_excel, generar_plantilla_espacios_excel
from apps.auth_app.decorators import admin_required, asignacion_required, disponibilidad_espacios_required
from apps.auth_app.models import ConfiguracionSistema
from apps.asignaciones.models import Asignacion


@asignacion_required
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


@asignacion_required
def espacio_lista(request):
    tipo = request.GET.get('tipo', '')
    sede_id = request.GET.get('sede', '')
    espacios = EspacioFisico.objects.select_related('sede').prefetch_related('disponibilidades').all()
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


@disponibilidad_espacios_required
def espacio_disponibilidad(request, pk):
    """Configurar estado y franjas semanales de disponibilidad de un Aula o Laboratorio."""
    espacio = get_object_or_404(
        EspacioFisico.objects.select_related('sede').prefetch_related('disponibilidades'),
        pk=pk,
    )
    dias_cols = DIAS_DISPONIBILIDAD_CHOICES[:6]  # Lunes a Sábado
    periodo_activo = ConfiguracionSistema.get_periodo_activo()

    if request.method == 'POST':
        modo = (request.POST.get('modo_disponibilidad') or 'total').strip()
        nota = (request.POST.get('nota_disponibilidad') or '').strip()[:255]
        franjas_sel = request.POST.getlist('franjas')

        with transaction.atomic():
            if modo == 'no_disponible':
                espacio.disponible_para_asignacion = False
                espacio.controlar_disponibilidad = False
            elif modo == 'parcial':
                espacio.disponible_para_asignacion = True
                espacio.controlar_disponibilidad = True
            else:
                espacio.disponible_para_asignacion = True
                espacio.controlar_disponibilidad = False

            espacio.nota_disponibilidad = nota
            espacio.save(update_fields=[
                'disponible_para_asignacion',
                'controlar_disponibilidad',
                'nota_disponibilidad',
            ])

            if modo == 'parcial':
                espacio.disponibilidades.all().delete()
                dias_validos = {k for k, _ in DIAS_DISPONIBILIDAD_CHOICES}
                nuevos = []
                vistos = set()
                for item in franjas_sel:
                    partes = item.split('|')
                    if len(partes) != 3:
                        continue
                    dia_k, hi_s, hf_s = partes
                    if dia_k not in dias_validos:
                        continue
                    try:
                        hi = datetime.strptime(hi_s, '%H:%M').time()
                        hf = datetime.strptime(hf_s, '%H:%M').time()
                    except ValueError:
                        continue
                    if hi >= hf:
                        continue
                    clave = (dia_k, hi, hf)
                    if clave in vistos:
                        continue
                    vistos.add(clave)
                    nuevos.append(DisponibilidadEspacio(
                        espacio=espacio,
                        dia_semana=dia_k,
                        hora_inicio=hi,
                        hora_fin=hf,
                        actualizado_por=request.user,
                    ))
                if nuevos:
                    DisponibilidadEspacio.objects.bulk_create(nuevos)

        if modo == 'no_disponible':
            messages.warning(request, f'"{espacio.nombre}" quedó marcado como NO DISPONIBLE para asignación.')
        elif modo == 'parcial':
            total_f = espacio.disponibilidades.count()
            messages.success(
                request,
                f'Disponibilidad por franjas actualizada para "{espacio.nombre}": {total_f} bloque(s) habilitado(s).'
            )
        else:
            messages.success(request, f'"{espacio.nombre}" quedó habilitado con disponibilidad total en todos los horarios.')

        next_url = (request.POST.get('next') or '').strip()
        if next_url and next_url.startswith('/'):
            return redirect(next_url)
        return redirect('asignaciones:horario_espacio_detalle', espacio_id=espacio.pk)

    # Franjas actualmente habilitadas
    claves_habilitadas = {
        f"{d.dia_semana}|{d.hora_inicio.strftime('%H:%M')}|{d.hora_fin.strftime('%H:%M')}"
        for d in espacio.disponibilidades.all()
    }
    # Si aún no tiene franjas guardadas pero está en modo total, pre-marcar todas al abrir el modo parcial
    preseleccionar_todo = (not espacio.controlar_disponibilidad and len(claves_habilitadas) == 0)

    # Asignaciones activas en el periodo activo para advertir qué celdas ya tienen clase
    asigs_activas = list(
        Asignacion.objects.filter(
            espacio=espacio, activa=True, periodo=periodo_activo
        ).select_related('materia', 'profesor')
    )

    secciones = []
    for sec_titulo, franjas in FRANJAS_DISPONIBILIDAD_CATALOGO:
        sec_key = 'manana' if 'MAÑANA' in sec_titulo else ('tarde' if 'TARDE' in sec_titulo else 'noche')
        filas_sec = []
        for slot_ini, slot_fin, etiqueta in franjas:
            hi_s = slot_ini.strftime('%H:%M')
            hf_s = slot_fin.strftime('%H:%M')
            celdas = []
            for dia_k, dia_lbl in dias_cols:
                val_key = f'{dia_k}|{hi_s}|{hf_s}'
                ocupantes = [
                    a for a in asigs_activas
                    if a.dia_semana == dia_k and a.hora_inicio < slot_fin and a.hora_fin > slot_ini
                ]
                celdas.append({
                    'val_key': val_key,
                    'dia_key': dia_k,
                    'checked': True if preseleccionar_todo else (val_key in claves_habilitadas),
                    'ocupado': len(ocupantes) > 0,
                    'ocupante_txt': f"{ocupantes[0].materia.codigo} ({ocupantes[0].profesor.nombres})" if ocupantes else '',
                })
            filas_sec.append({
                'etiqueta': etiqueta,
                'hi_s': hi_s,
                'hf_s': hf_s,
                'celdas': celdas,
            })
        secciones.append({
            'titulo': sec_titulo,
            'key': sec_key,
            'filas': filas_sec,
        })

    modo_actual = 'no_disponible' if not espacio.disponible_para_asignacion else (
        'parcial' if espacio.controlar_disponibilidad else 'total'
    )

    return render(request, 'espacios/espacio_disponibilidad.html', {
        'espacio': espacio,
        'dias_cols': dias_cols,
        'secciones': secciones,
        'modo_actual': modo_actual,
        'periodo_activo': periodo_activo,
        'next_url': request.GET.get('next', ''),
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
