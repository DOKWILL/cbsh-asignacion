"""
Comando idempotente de inicialización para despliegue en producción (Railway).

Garantiza que existan:
1. Los 4 roles del sistema (Administrador, Ciencias Exactas, Ciencias Naturales, Laboratorios)
2. La configuración por defecto del periodo activo
3. El usuario administrador inicial (solo si aún no existe ningún superusuario)
"""
import os
from django.core.management.base import BaseCommand
from apps.auth_app.models import Rol, Usuario, ConfiguracionSistema


class Command(BaseCommand):
    help = 'Inicializa roles, configuración base y usuario administrador inicial si no existe.'

    def handle(self, *args, **options):
        # 1. Roles obligatorios
        roles_creados = 0
        for codigo, _ in Rol.CHOICES:
            _, created = Rol.objects.get_or_create(nombre=codigo)
            if created:
                roles_creados += 1
        self.stdout.write(f'Roles verificados ({Rol.objects.count()} totales, {roles_creados} nuevos).')

        # 2. Periodo activo por defecto (solo si no existe)
        periodo_default = os.environ.get('PERIODO_ACTIVO_DEFAULT', '2026-2').strip() or '2026-2'
        ConfiguracionSistema.objects.get_or_create(
            clave='periodo_activo',
            defaults={
                'valor': periodo_default,
                'descripcion': 'Periodo académico activo por defecto',
            }
        )

        # 3. Usuario administrador inicial (solo si no existe ningún superusuario)
        if not Usuario.objects.filter(is_superuser=True).exists():
            rol_admin = Rol.objects.get(nombre=Rol.ADMIN)
            username = os.environ.get('ADMIN_USERNAME', 'admin').strip() or 'admin'
            password = os.environ.get('ADMIN_PASSWORD', 'admin123').strip() or 'admin123'
            email = os.environ.get('ADMIN_EMAIL', 'admin@unisimon.edu.co').strip()

            Usuario.objects.create_superuser(
                username=username,
                password=password,
                email=email,
                first_name='Administrador',
                last_name='CBSH',
                rol=rol_admin,
                debe_cambiar_password=False,
            )
            self.stdout.write(self.style.SUCCESS(f'Administrador inicial creado: {username}'))
        else:
            self.stdout.write('Administrador existente verificado (sin cambios).')
