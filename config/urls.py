"""
URL Configuration principal del Sistema de Asignación Académica
Ciencias Naturales, Exactas y Laboratorios.
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.shortcuts import redirect

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', lambda request: redirect('dashboard:index')),
    path('auth/', include('apps.auth_app.urls')),
    path('dashboard/', include('apps.dashboard.urls')),
    path('profesores/', include('apps.profesores.urls')),
    path('cursos/', include('apps.materias.urls')),
    path('espacios/', include('apps.espacios.urls')),
    path('asignaciones/', include('apps.asignaciones.urls')),
    path('funciones-adicionales/', include('apps.funciones_adicionales.urls')),
    path('reportes/', include('apps.reportes.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
