"""Vistas de autenticación, CRUD de usuarios y configuración del sistema."""
import logging
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout
from django.contrib import messages
from django.db.models import Q

from .models import Usuario, ConfiguracionSistema
from .forms import (
    LoginForm, UsuarioCreateForm, UsuarioEditForm,
    CambiarPasswordForm, ConfiguracionForm, MiPasswordForm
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
    periodo_activo = ConfiguracionSistema.get_periodo_activo()
    if request.method == 'POST':
        form = ConfiguracionForm(request.POST)
        if form.is_valid():
            ConfiguracionSistema.objects.update_or_create(
                clave='periodo_activo',
                defaults={
                    'valor': form.cleaned_data['periodo_activo'].strip(),
                    'descripcion': 'Periodo académico activo por defecto (ej. 2026-2)',
                }
            )
            messages.success(request, 'Configuración actualizada exitosamente.')
            return redirect('auth_app:configuracion')
    else:
        form = ConfiguracionForm(initial={'periodo_activo': periodo_activo})

    return render(request, 'auth_app/configuracion.html', {
        'form': form,
        'periodo_activo': periodo_activo,
    })
