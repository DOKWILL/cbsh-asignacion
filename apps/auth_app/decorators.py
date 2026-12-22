"""
Decoradores de control de acceso por roles.
- @login_required_custom: Autenticado, no bloqueado y contraseña al día.
- @admin_required: Solo Administrador (catálogos maestros, usuarios y configuración).
- @asignacion_required: Administrador o cualquiera de los 3 Coordinadores.
"""
from functools import wraps
from django.shortcuts import redirect
from django.contrib import messages


def login_required_custom(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.warning(request, 'Debe iniciar sesión para acceder.')
            return redirect('auth_app:login')
        if request.user.bloqueado:
            messages.error(request, 'Su cuenta ha sido bloqueada. Contacte al administrador.')
            return redirect('auth_app:login')
        if request.user.debe_cambiar_password and request.resolver_match.url_name != 'mi_password':
            messages.warning(request, 'Debe cambiar su contraseña antes de continuar.')
            return redirect('auth_app:mi_password')
        return view_func(request, *args, **kwargs)
    return wrapper


def admin_required(view_func):
    """Solo permite acceso a usuarios con rol Administrador."""
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.warning(request, 'Debe iniciar sesión para acceder.')
            return redirect('auth_app:login')
        if request.user.bloqueado:
            messages.error(request, 'Su cuenta ha sido bloqueada.')
            return redirect('auth_app:login')
        if request.user.debe_cambiar_password and request.resolver_match.url_name != 'mi_password':
            messages.warning(request, 'Debe cambiar su contraseña antes de continuar.')
            return redirect('auth_app:mi_password')
        if not request.user.es_admin:
            messages.error(request, 'Solo el Administrador tiene permisos para acceder a esta sección.')
            return redirect('dashboard:index')
        return view_func(request, *args, **kwargs)
    return wrapper


def asignacion_required(view_func):
    """Permite acceso a Administrador y a los 3 roles Coordinadores."""
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.warning(request, 'Debe iniciar sesión para acceder.')
            return redirect('auth_app:login')
        if request.user.bloqueado:
            messages.error(request, 'Su cuenta ha sido bloqueada.')
            return redirect('auth_app:login')
        if request.user.debe_cambiar_password and request.resolver_match.url_name != 'mi_password':
            messages.warning(request, 'Debe cambiar su contraseña antes de continuar.')
            return redirect('auth_app:mi_password')
        if not request.user.puede_asignar:
            messages.error(request, 'No tiene permisos para gestionar asignaciones.')
            return redirect('dashboard:index')
        return view_func(request, *args, **kwargs)
    return wrapper


def admin_o_asistente_required(view_func):
    """Permite acceso a Administrador y Asistente (ej. edición de profesores)."""
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.warning(request, 'Debe iniciar sesión para acceder.')
            return redirect('auth_app:login')
        if request.user.bloqueado:
            messages.error(request, 'Su cuenta ha sido bloqueada.')
            return redirect('auth_app:login')
        if request.user.debe_cambiar_password and request.resolver_match.url_name != 'mi_password':
            messages.warning(request, 'Debe cambiar su contraseña antes de continuar.')
            return redirect('auth_app:mi_password')
        if not request.user.puede_editar_profesores:
            messages.error(request, 'No tiene permisos para editar profesores.')
            return redirect('dashboard:index')
        return view_func(request, *args, **kwargs)
    return wrapper


def funciones_adicionales_required(view_func):
    """Permite editar Funciones Adicionales a Administrador, Coordinadores y rol Funciones Adicionales."""
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.warning(request, 'Debe iniciar sesión para acceder.')
            return redirect('auth_app:login')
        if request.user.bloqueado:
            messages.error(request, 'Su cuenta ha sido bloqueada.')
            return redirect('auth_app:login')
        if request.user.debe_cambiar_password and request.resolver_match.url_name != 'mi_password':
            messages.warning(request, 'Debe cambiar su contraseña antes de continuar.')
            return redirect('auth_app:mi_password')
        if not request.user.puede_editar_funciones_adicionales:
            messages.error(request, 'No tiene permisos para editar Funciones Adicionales.')
            return redirect('dashboard:index')
        return view_func(request, *args, **kwargs)
    return wrapper


def disponibilidad_espacios_required(view_func):
    """Permite gestionar la disponibilidad de aulas y laboratorios a Admin y Coordinador de Laboratorios."""
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.warning(request, 'Debe iniciar sesión para acceder.')
            return redirect('auth_app:login')
        if request.user.bloqueado:
            messages.error(request, 'Su cuenta ha sido bloqueada.')
            return redirect('auth_app:login')
        if request.user.debe_cambiar_password and request.resolver_match.url_name != 'mi_password':
            messages.warning(request, 'Debe cambiar su contraseña antes de continuar.')
            return redirect('auth_app:mi_password')
        if not request.user.puede_gestionar_disponibilidad_espacios:
            messages.error(request, 'Solo el Administrador o el Coordinador de Laboratorios pueden configurar la disponibilidad de espacios.')
            return redirect('asignaciones:horario_espacios')
        return view_func(request, *args, **kwargs)
    return wrapper
