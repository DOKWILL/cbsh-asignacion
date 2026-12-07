"""Modelos de Espacios Físicos: Sedes, Aulas y Laboratorios."""
from django.db import models


class Sede(models.Model):
    """Sede o campus de la universidad."""
    nombre = models.CharField(max_length=200, unique=True, verbose_name='Nombre de la sede')
    direccion = models.CharField(max_length=300, blank=True, verbose_name='Dirección')
    activa = models.BooleanField(default=True, verbose_name='Activa')

    class Meta:
        db_table = 'sedes'
        verbose_name = 'Sede'
        verbose_name_plural = 'Sedes'
        ordering = ['nombre']

    def __str__(self):
        return self.nombre

    @property
    def total_aulas(self):
        return self.espacios.filter(tipo=EspacioFisico.TIPO_AULA, activo=True).count()

    @property
    def total_laboratorios(self):
        return self.espacios.filter(tipo=EspacioFisico.TIPO_LABORATORIO, activo=True).count()


class EspacioFisico(models.Model):
    """Aula o Laboratorio físico dentro de una sede."""
    TIPO_AULA = 'aula'
    TIPO_LABORATORIO = 'laboratorio'

    TIPO_CHOICES = [
        (TIPO_AULA, 'Aula'),
        (TIPO_LABORATORIO, 'Laboratorio'),
    ]

    nombre = models.CharField(max_length=120, verbose_name='Nombre del espacio')
    sede = models.ForeignKey(
        Sede, on_delete=models.PROTECT,
        related_name='espacios', verbose_name='Sede'
    )
    tipo = models.CharField(
        max_length=20, choices=TIPO_CHOICES, default=TIPO_AULA,
        verbose_name='Tipo de espacio'
    )
    capacidad = models.PositiveIntegerField(default=30, verbose_name='Capacidad')
    descripcion = models.TextField(
        blank=True, verbose_name='Descripción / Equipamiento',
        help_text='Ej: Video beam, microscopios, mesas de química, computadores, etc.'
    )
    activo = models.BooleanField(default=True, verbose_name='Activo')

    class Meta:
        db_table = 'espacios_fisicos'
        verbose_name = 'Espacio Físico'
        verbose_name_plural = 'Espacios Físicos'
        ordering = ['sede', 'tipo', 'nombre']
        unique_together = ['nombre', 'sede']

    def __str__(self):
        etiqueta = 'Lab.' if self.tipo == self.TIPO_LABORATORIO else 'Aula'
        return f"[{etiqueta}] {self.nombre} — {self.sede.nombre}"

    @property
    def es_laboratorio(self):
        return self.tipo == self.TIPO_LABORATORIO
