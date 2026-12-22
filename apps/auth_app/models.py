"""
Modelos de autenticación y gestión de usuarios.

Define 4 roles del sistema:
- Administrador (control total)
- Ciencias Exactas (asignación académica, horarios y reportes)
- Ciencias Naturales (asignación académica, horarios y reportes)
- Laboratorios (asignación académica, horarios y reportes)
"""
from django.db import models
from django.contrib.auth.models import AbstractUser


class Rol(models.Model):
    """Roles del sistema de asignación académica."""
    ADMIN = 'administrador'
    CIENCIAS_EXACTAS = 'ciencias_exactas'
    CIENCIAS_NATURALES = 'ciencias_naturales'
    LABORATORIOS = 'laboratorios'
    ASISTENTE = 'asistente'
    FUNCIONES_ADICIONALES = 'funciones_adicionales'

    CHOICES = [
        (ADMIN, 'Administrador'),
        (CIENCIAS_EXACTAS, 'Ciencias Exactas'),
        (CIENCIAS_NATURALES, 'Ciencias Naturales'),
        (LABORATORIOS, 'Laboratorios'),
        (ASISTENTE, 'Asistente'),
        (FUNCIONES_ADICIONALES, 'Funciones Adicionales'),
    ]

    COORDINADOR_ROLES = (CIENCIAS_EXACTAS, CIENCIAS_NATURALES, LABORATORIOS)

    nombre = models.CharField(max_length=30, unique=True, choices=CHOICES)

    class Meta:
        db_table = 'roles'
        verbose_name = 'Rol'
        verbose_name_plural = 'Roles'

    def __str__(self):
        return self.get_nombre_display()


class Usuario(AbstractUser):
    """Modelo de usuario personalizado con soporte para los 4 roles."""
    rol = models.ForeignKey(
        Rol,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='usuarios',
        verbose_name='Rol'
    )
    bloqueado = models.BooleanField(
        default=False,
        verbose_name='Cuenta bloqueada'
    )
    debe_cambiar_password = models.BooleanField(
        default=False,
        verbose_name='Debe cambiar contraseña',
        help_text='Obliga a cambiar la contraseña en el próximo inicio de sesión.'
    )

    class Meta:
        db_table = 'usuarios'
        verbose_name = 'Usuario'
        verbose_name_plural = 'Usuarios'

    def __str__(self):
        rol_str = self.rol if self.rol else 'Sin rol'
        return f"{self.username} ({rol_str})"

    @property
    def es_admin(self):
        return bool(self.is_superuser or (self.rol and self.rol.nombre == Rol.ADMIN))

    @property
    def es_ciencias_exactas(self):
        return bool(self.rol and self.rol.nombre == Rol.CIENCIAS_EXACTAS)

    @property
    def es_ciencias_naturales(self):
        return bool(self.rol and self.rol.nombre == Rol.CIENCIAS_NATURALES)

    @property
    def es_laboratorios(self):
        return bool(self.rol and self.rol.nombre == Rol.LABORATORIOS)

    @property
    def es_asistente(self):
        return bool(self.rol and self.rol.nombre == Rol.ASISTENTE)

    @property
    def es_funciones_adicionales(self):
        return bool(self.rol and self.rol.nombre == Rol.FUNCIONES_ADICIONALES)

    @property
    def es_coordinador(self):
        return bool(self.rol and self.rol.nombre in Rol.COORDINADOR_ROLES)

    @property
    def puede_asignar(self):
        return self.es_admin or self.es_coordinador

    @property
    def puede_editar_profesores(self):
        return self.es_admin or self.es_asistente

    @property
    def puede_editar_funciones_adicionales(self):
        return self.es_admin or self.es_coordinador or self.es_funciones_adicionales

    @property
    def puede_gestionar_disponibilidad_espacios(self):
        return self.es_admin or self.es_laboratorios

    @property
    def area_coordinacion_default(self):
        if self.rol and self.rol.nombre in Rol.COORDINADOR_ROLES:
            return self.rol.nombre
        return Rol.CIENCIAS_EXACTAS

    @property
    def esta_activo(self):
        return self.is_active and not self.bloqueado


class ConfiguracionSistema(models.Model):
    """Parámetros globales configurables (ej. periodo académico activo)."""
    clave = models.CharField(max_length=100, unique=True, verbose_name='Clave')
    valor = models.CharField(max_length=255, verbose_name='Valor')
    descripcion = models.TextField(blank=True, verbose_name='Descripción')

    class Meta:
        db_table = 'configuracion_sistema'
        verbose_name = 'Configuración del Sistema'
        verbose_name_plural = 'Configuraciones del Sistema'

    def __str__(self):
        return f"{self.clave}: {self.valor}"

    @classmethod
    def get_periodo_activo(cls):
        """Retorna el periodo académico activo configurado. Default: 2026-2."""
        try:
            config = cls.objects.get(clave='periodo_activo')
            return config.valor.strip() or '2026-2'
        except cls.DoesNotExist:
            return '2026-2'

    @classmethod
    def set_periodo_activo(cls, codigo):
        """Define el periodo académico activo del sistema."""
        codigo_limpio = (codigo or '').strip()
        if not codigo_limpio:
            return
        cls.objects.update_or_create(
            clave='periodo_activo',
            defaults={
                'valor': codigo_limpio,
                'descripcion': 'Periodo académico activo por defecto (ej. 2027-1)',
            },
        )


class PeriodoAcademico(models.Model):
    """Catálogo oficial de periodos académicos (ej. 2027-1, 2027-2, 2028-1)."""
    codigo = models.CharField(
        max_length=20,
        unique=True,
        verbose_name='Código del periodo',
        help_text='Ej: 2027-1, 2027-2, 2028-1',
    )
    nombre = models.CharField(
        max_length=120,
        blank=True,
        verbose_name='Nombre / Descripción',
        help_text='Ej: Segundo Semestre 2027',
    )
    fecha_inicio = models.DateField(null=True, blank=True, verbose_name='Fecha de inicio')
    fecha_fin = models.DateField(null=True, blank=True, verbose_name='Fecha de fin')
    activo = models.BooleanField(default=True, verbose_name='Habilitado')
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'periodos_academicos'
        verbose_name = 'Periodo Académico'
        verbose_name_plural = 'Periodos Académicos'
        ordering = ['-codigo']

    def __str__(self):
        return f"{self.codigo} — {self.nombre}" if self.nombre else self.codigo

    @classmethod
    def todos_los_periodos(cls, incluir_extra=None):
        """
        Retorna la lista ordenada descendentemente de todos los códigos de periodos disponibles:
        catálogo PeriodoAcademico + periodo activo + periodos con asignaciones o funciones adicionales.
        """
        from apps.asignaciones.models import Asignacion
        from apps.funciones_adicionales.models import FuncionAdicional

        cods = set(cls.objects.filter(activo=True).values_list('codigo', flat=True))
        cods |= set(Asignacion.objects.values_list('periodo', flat=True).distinct())
        cods |= set(FuncionAdicional.objects.values_list('periodo', flat=True).distinct())
        activo = ConfiguracionSistema.get_periodo_activo()
        if activo:
            cods.add(activo)
        if incluir_extra:
            cods.add(incluir_extra)
        return sorted((c.strip() for c in cods if c and c.strip()), reverse=True)
