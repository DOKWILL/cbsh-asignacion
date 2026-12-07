"""Modelos del módulo de Programas y Cursos con código y semestre."""
from django.db import models


class Programa(models.Model):
    """Programa académico al que pertenecen los cursos."""
    codigo = models.CharField(max_length=20, unique=True, verbose_name='Código del programa')
    nombre = models.CharField(max_length=200, unique=True, verbose_name='Nombre del programa')
    activo = models.BooleanField(default=True, verbose_name='Activo')

    class Meta:
        db_table = 'programas'
        verbose_name = 'Programa'
        verbose_name_plural = 'Programas'
        ordering = ['nombre']

    def __str__(self):
        return f"{self.codigo} - {self.nombre}"


class Materia(models.Model):
    """Curso o práctica de laboratorio con código único, programa y semestre."""
    SEMESTRE_CHOICES = [(i, str(i)) for i in range(1, 11)]

    codigo = models.CharField(max_length=25, unique=True, verbose_name='Código de curso')
    nombre = models.CharField(max_length=200, verbose_name='Nombre del curso')
    programa = models.ForeignKey(
        Programa, on_delete=models.PROTECT,
        null=True, blank=True,
        related_name='cursos', verbose_name='Programa'
    )
    semestre = models.PositiveSmallIntegerField(
        choices=SEMESTRE_CHOICES, default=1,
        verbose_name='Semestre'
    )
    creditos = models.PositiveIntegerField(default=3, verbose_name='Créditos / Intensidad')
    activo = models.BooleanField(default=True, verbose_name='Activo')

    class Meta:
        db_table = 'materias'
        verbose_name = 'Curso'
        verbose_name_plural = 'Cursos'
        ordering = ['programa__nombre', 'semestre', 'codigo', 'nombre']

    def __str__(self):
        return f"{self.codigo} - {self.nombre}"
