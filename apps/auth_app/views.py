"""Vistas de autenticación, CRUD de usuarios y configuración del sistema."""
import logging
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout
from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.views.decorators.http import require_POST

from .models import Usuario, ConfiguracionSistema, PeriodoAcademico
from .forms import (
    LoginForm, UsuarioCreateForm, UsuarioEditForm,
    CambiarPasswordForm, ConfiguracionForm, MiPasswordForm, PeriodoAcademicoForm,
)
from .decorators import login_required_custom, admin_required

logger = logging.getLogger('apps')


def login_view(request):
    if request.user.is_authenticated:
        if request.user.debe_cambiar_password:
            return redirect('auth_app:mi_password')
        return redirect('dashboard:index')

    if request.method == 'POST':
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            if user.bloqueado:
                messages.error(request, 'Su cuenta ha sido bloqueada. Contacte al administrador.')
                return render(request, 'auth_app/login.html', {'form': form})
            login(request, user)
            logger.info("Usuario '%s' inició sesión.", user.username)
            if user.debe_cambiar_password:
                messages.warning(request, 'Debe cambiar su contraseña antes de continuar.')
                return redirect('auth_app:mi_password')
            messages.success(request, f'Bienvenido(a), {user.get_full_name() or user.username}')
            return redirect('dashboard:index')
        else:
            messages.error(request, 'Usuario o contraseña incorrectos.')
    else:
        form = LoginForm()

    return render(request, 'auth_app/login.html', {'form': form})


def logout_view(request):
    if request.user.is_authenticated:
        logger.info("Usuario '%s' cerró sesión.", request.user.username)
    logout(request)
    messages.info(request, 'Ha cerrado sesión correctamente.')
    return redirect('auth_app:login')


@login_required_custom
def mi_password(request):
    if request.method == 'POST':
        form = MiPasswordForm(request.POST)
        if form.is_valid():
            if not request.user.check_password(form.cleaned_data['password_actual']):
                messages.error(request, 'La contraseña actual es incorrecta.')
            else:
                request.user.set_password(form.cleaned_data['nueva_password'])
                request.user.debe_cambiar_password = False
                request.user.save()
                login(request, request.user)
                messages.success(request, 'Contraseña actualizada exitosamente.')
                return redirect('dashboard:index')
    else:
        form = MiPasswordForm()

    return render(request, 'auth_app/mi_password.html', {
        'form': form,
        'es_obligatorio': request.user.debe_cambiar_password,
    })


@admin_required
def usuario_lista(request):
    query = request.GET.get('q', '')
    usuarios = Usuario.objects.select_related('rol').all().order_by('username')
    if query:
        usuarios = usuarios.filter(
            Q(username__icontains=query) |
            Q(first_name__icontains=query) |
            Q(last_name__icontains=query) |
            Q(email__icontains=query)
        )
    return render(request, 'auth_app/usuario_lista.html', {
        'usuarios': usuarios,
        'query': query,
    })


@admin_required
def usuario_crear(request):
    if request.method == 'POST':
        form = UsuarioCreateForm(request.POST)
        if form.is_valid():
            user = form.save()
            messages.success(request, f'Usuario "{user.username}" creado exitosamente.')
            return redirect('auth_app:usuario_lista')
    else:
        form = UsuarioCreateForm()

    return render(request, 'auth_app/usuario_form.html', {
        'form': form,
        'titulo': 'Crear Usuario',
        'accion': 'Guardar',
    })


@admin_required
def usuario_editar(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk)
    if request.method == 'POST':
        form = UsuarioEditForm(request.POST, instance=usuario)
        if form.is_valid():
            form.save()
            messages.success(request, f'Usuario "{usuario.username}" actualizado exitosamente.')
            return redirect('auth_app:usuario_lista')
    else:
        form = UsuarioEditForm(instance=usuario)

    return render(request, 'auth_app/usuario_form.html', {
        'form': form,
        'titulo': 'Editar Usuario',
        'accion': 'Actualizar',
        'usuario': usuario,
    })


@admin_required
def usuario_eliminar(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk)
    if usuario == request.user:
        messages.error(request, 'No puede eliminar su propio usuario.')
        return redirect('auth_app:usuario_lista')
    if request.method == 'POST':
        username = usuario.username
        usuario.delete()
        messages.success(request, f'Usuario "{username}" eliminado exitosamente.')
        return redirect('auth_app:usuario_lista')
    return render(request, 'auth_app/usuario_confirmar_eliminar.html', {'usuario': usuario})


@admin_required
def cambiar_password(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk)
    if request.method == 'POST':
        form = CambiarPasswordForm(request.POST)
        if form.is_valid():
            usuario.set_password(form.cleaned_data['nueva_password'])
            usuario.debe_cambiar_password = True
            usuario.save()
            messages.success(request, f'Contraseña de "{usuario.username}" restablecida.')
            return redirect('auth_app:usuario_lista')
    else:
        form = CambiarPasswordForm()

    return render(request, 'auth_app/cambiar_password.html', {
        'form': form,
        'usuario': usuario,
    })


@admin_required
def bloquear_usuario(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk)
    if usuario == request.user:
        messages.error(request, 'No puede bloquear su propia cuenta.')
        return redirect('auth_app:usuario_lista')
    usuario.bloqueado = not usuario.bloqueado
    usuario.save()
    estado = 'bloqueado' if usuario.bloqueado else 'desbloqueado'
    messages.success(request, f'Usuario "{usuario.username}" {estado} exitosamente.')
    return redirect('auth_app:usuario_lista')


@admin_required
def configuracion_view(request):
    from apps.asignaciones.models import Asignacion
    from apps.funciones_adicionales.models import FuncionAdicional

    periodo_activo = ConfiguracionSistema.get_periodo_activo()

    # Sincronizar cualquier periodo existente en asignaciones/configuración dentro del catálogo
    cods_existentes = set(PeriodoAcademico.todos_los_periodos())
    for cod in cods_existentes:
        PeriodoAcademico.objects.get_or_create(codigo=cod, defaults={'activo': True})

    if request.method == 'POST':
        form = ConfiguracionForm(request.POST)
        if form.is_valid():
            nuevo_activo = form.cleaned_data['periodo_activo'].strip()
            ConfiguracionSistema.set_periodo_activo(nuevo_activo)
            PeriodoAcademico.objects.get_or_create(codigo=nuevo_activo, defaults={'activo': True})
            messages.success(request, f'Periodo académico activo actualizado a "{nuevo_activo}".')
            return redirect('auth_app:configuracion')
    else:
        form = ConfiguracionForm(initial={'periodo_activo': periodo_activo})

    periodos_catalogo = list(PeriodoAcademico.objects.all().order_by('-codigo'))
    periodos_resumen = []
    for p in periodos_catalogo:
        asigs_p = Asignacion.objects.filter(periodo=p.codigo, activa=True)
        total_asig = asigs_p.count()
        total_prof = asigs_p.values('profesor_id').distinct().count()
        total_func = FuncionAdicional.objects.filter(periodo=p.codigo).count()
        periodos_resumen.append({
            'periodo': p,
            'es_activo': p.codigo == periodo_activo,
            'total_asignaciones': total_asig,
            'total_profesores': total_prof,
            'total_funciones': total_func,
            'puede_eliminar': (p.codigo != periodo_activo and total_asig == 0 and total_func == 0),
        })

    return render(request, 'auth_app/configuracion.html', {
        'form': form,
        'periodo_form': PeriodoAcademicoForm(),
        'periodo_activo': periodo_activo,
        'periodos_resumen': periodos_resumen,
        'areas_coordinacion': Asignacion.AREA_CHOICES,
    })


@admin_required
@require_POST
def periodo_crear(request):
    """Agrega un nuevo periodo académico al catálogo oficial."""
    form = PeriodoAcademicoForm(request.POST)
    if form.is_valid():
        periodo_obj = form.save()
        if form.cleaned_data.get('marcar_activo'):
            ConfiguracionSistema.set_periodo_activo(periodo_obj.codigo)
            messages.success(
                request,
                f'Periodo académico "{periodo_obj.codigo}" creado y activado como periodo actual del sistema.'
            )
        else:
            messages.success(
                request,
                f'Periodo académico "{periodo_obj.codigo}" agregado exitosamente. Ya puede migrar asignaciones hacia este periodo.'
            )
    else:
        for campo, errs in form.errors.items():
            for e in errs:
                messages.error(request, e)
    return redirect('auth_app:configuracion')


@admin_required
@require_POST
def periodo_activar(request, pk):
    """Marca un periodo académico registrado como periodo activo por defecto."""
    periodo_obj = get_object_or_404(PeriodoAcademico, pk=pk)
    ConfiguracionSistema.set_periodo_activo(periodo_obj.codigo)
    messages.success(request, f'Periodo "{periodo_obj.codigo}" activado como periodo actual del sistema.')
    return redirect('auth_app:configuracion')


@admin_required
@require_POST
def periodo_eliminar(request, pk):
    """Elimina un periodo académico solo si no está activo y no tiene registros asociados."""
    from apps.asignaciones.models import Asignacion
    from apps.funciones_adicionales.models import FuncionAdicional

    periodo_obj = get_object_or_404(PeriodoAcademico, pk=pk)
    periodo_activo = ConfiguracionSistema.get_periodo_activo()
    if periodo_obj.codigo == periodo_activo:
        messages.error(request, f'No puede eliminar el periodo activo "{periodo_obj.codigo}". Active otro periodo primero.')
        return redirect('auth_app:configuracion')

    asigs_cnt = Asignacion.objects.filter(periodo=periodo_obj.codigo).count()
    func_cnt = FuncionAdicional.objects.filter(periodo=periodo_obj.codigo).count()
    if asigs_cnt > 0 or func_cnt > 0:
        messages.error(
            request,
            f'No se puede eliminar "{periodo_obj.codigo}" porque tiene {asigs_cnt} asignación(es) '
            f'y {func_cnt} registro(s) de funciones adicionales.'
        )
        return redirect('auth_app:configuracion')

    cod = periodo_obj.codigo
    periodo_obj.delete()
    messages.success(request, f'Periodo "{cod}" eliminado correctamente.')
    return redirect('auth_app:configuracion')


@admin_required
@require_POST
def migrar_periodo(request):
    """
    Migra (copia) todas las asignaciones activas (con sus cursos fusionados, aulas/labs,
    proyecciones de estudiantes y funciones adicionales opcionales) de un periodo origen
    hacia un periodo destino para realizar los respectivos ajustes del nuevo semestre.
    """
    from apps.asignaciones.models import Asignacion
    from apps.funciones_adicionales.models import FuncionAdicional, ProyeccionAsignacion

    periodo_origen = (request.POST.get('periodo_origen') or '').strip()
    periodo_destino = (request.POST.get('periodo_destino') or '').strip().upper()
    coordinacion = (request.POST.get('coordinacion') or '').strip()

    copiar_fusionadas = request.POST.get('copiar_fusionadas') == '1'
    mantener_espacios = request.POST.get('mantener_espacios') == '1'
    copiar_proyecciones = request.POST.get('copiar_proyecciones') == '1'
    copiar_funciones = request.POST.get('copiar_funciones') == '1'
    reemplazar_destino = request.POST.get('reemplazar_destino') == '1'
    activar_destino = request.POST.get('activar_destino') == '1'

    if not periodo_origen or not periodo_destino:
        messages.error(request, 'Debe seleccionar tanto el periodo origen como el periodo destino.')
        return redirect('auth_app:configuracion')

    if periodo_origen.lower() == periodo_destino.lower():
        messages.error(request, 'El periodo origen y el periodo destino deben ser diferentes.')
        return redirect('auth_app:configuracion')

    origen_qs = Asignacion.objects.filter(
        periodo=periodo_origen, activa=True
    ).select_related('profesor', 'materia', 'espacio', 'proyeccion').prefetch_related('materias_fusionadas')

    if coordinacion:
        origen_qs = origen_qs.filter(area_coordinacion=coordinacion)

    origen_list = list(origen_qs)
    if not origen_list:
        area_txt = f' en la coordinación {dict(Asignacion.AREA_CHOICES).get(coordinacion, coordinacion)}' if coordinacion else ''
        messages.warning(
            request,
            f'No se encontraron asignaciones activas en el periodo "{periodo_origen}"{area_txt} para migrar.'
        )
        return redirect('auth_app:configuracion')

    migradas = 0
    omitidas = 0
    fusiones_copiadas = 0
    proyecciones_copiadas = 0
    funciones_copiadas = 0
    eliminadas_previas = 0

    with transaction.atomic():
        PeriodoAcademico.objects.get_or_create(codigo=periodo_destino, defaults={'activo': True})

        if reemplazar_destino:
            dest_del_qs = Asignacion.objects.filter(periodo=periodo_destino)
            if coordinacion:
                dest_del_qs = dest_del_qs.filter(area_coordinacion=coordinacion)
            eliminadas_previas, _ = dest_del_qs.delete()

        existentes_keys = set(
            Asignacion.objects.filter(periodo=periodo_destino, activa=True).values_list(
                'profesor_id', 'materia_id', 'grupo', 'dia_semana', 'hora_inicio', 'hora_fin'
            )
        )

        prof_ids_migrados = set()
        for orig in origen_list:
            clave = (
                orig.profesor_id,
                orig.materia_id,
                orig.grupo,
                orig.dia_semana,
                orig.hora_inicio,
                orig.hora_fin,
            )
            if clave in existentes_keys:
                omitidas += 1
                prof_ids_migrados.add(orig.profesor_id)
                continue

            nueva = Asignacion.objects.create(
                profesor=orig.profesor,
                materia=orig.materia,
                grupo=orig.grupo,
                espacio=orig.espacio if mantener_espacios else None,
                area_coordinacion=orig.area_coordinacion,
                dia_semana=orig.dia_semana,
                hora_inicio=orig.hora_inicio,
                hora_fin=orig.hora_fin,
                periodo=periodo_destino,
                observaciones=orig.observaciones,
                creado_por=request.user,
                actualizado_por=request.user,
                activa=True,
            )
            existentes_keys.add(clave)
            migradas += 1
            prof_ids_migrados.add(orig.profesor_id)

            if copiar_fusionadas:
                fus_objs = list(orig.materias_fusionadas.all())
                if fus_objs:
                    nueva.materias_fusionadas.set(fus_objs)
                    fusiones_copiadas += len(fus_objs)

            if copiar_proyecciones:
                try:
                    est_proy = orig.proyeccion.estudiantes_proyectados
                except ProyeccionAsignacion.DoesNotExist:
                    est_proy = None
                if est_proy is not None:
                    ProyeccionAsignacion.objects.update_or_create(
                        asignacion=nueva,
                        defaults={'estudiantes_proyectados': est_proy},
                    )
                    proyecciones_copiadas += 1

        if copiar_funciones:
            fa_qs = FuncionAdicional.objects.filter(periodo=periodo_origen)
            if coordinacion:
                fa_qs = fa_qs.filter(profesor_id__in=prof_ids_migrados)
            for fa in fa_qs:
                _, created_fa = FuncionAdicional.objects.update_or_create(
                    profesor=fa.profesor,
                    periodo=periodo_destino,
                    defaults={
                        'horas_otras_actividades': fa.horas_otras_actividades,
                        'descripcion_actividad': fa.descripcion_actividad,
                        'actualizado_por': request.user,
                    },
                )
                if created_fa or reemplazar_destino:
                    funciones_copiadas += 1

        if activar_destino:
            ConfiguracionSistema.set_periodo_activo(periodo_destino)

    detalles = [f'{migradas} asignación(es) migrada(s)']
    if fusiones_copiadas:
        detalles.append(f'{fusiones_copiadas} curso(s) fusionado(s)')
    if proyecciones_copiadas:
        detalles.append(f'{proyecciones_copiadas} proyección(es) de estudiantes')
    if funciones_copiadas:
        detalles.append(f'{funciones_copiadas} función(es) adicional(es)')
    if omitidas:
        detalles.append(f'{omitidas} omitida(s) por ya existir en destino')
    if eliminadas_previas:
        detalles.append(f'{eliminadas_previas} previa(s) reemplazada(s)')
    if activar_destino:
        detalles.append(f'periodo "{periodo_destino}" activado')

    messages.success(
        request,
        f'Migración de "{periodo_origen}" → "{periodo_destino}" completada: ' + ' · '.join(detalles) + '.'
    )
    return redirect('auth_app:configuracion')
