"""
Modelos del módulo Funciones Adicionales.

- ProyeccionAsignacion: almacena el N° de estudiantes proyectados por asignación/curso.
- FuncionAdicional: almacena las horas para otras actividades y su descripción por profesor y periodo,
  validando que Horas de clase (Horas Aula) + Horas de otras actividades <= 40 horas semanales.
"""
from decimal import Decimal
from django.db import models
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator


MAX_HORAS_SEMANALES = Decimal('40.00')


class ProyeccionAsignacion(models.Model):
    """N° de estudiantes proyectados para una asignación académica específica."""
    asignacion = models.OneToOneField(
        'asignaciones.Asignacion',
        on_delete=models.CASCADE,
        related_name='proyeccion',
        verbose_name='Asignación'
    )
    estudiantes_proyectados = models.PositiveIntegerField(
        default=0,
        verbose_name='N° estudiantes proyectados'
    )

    class Meta:
        db_table = 'proyecciones_asignacion'
        verbose_name = 'Proyección de Estudiantes'
        verbose_name_plural = 'Proyecciones de Estudiantes'

    def __str__(self):
        return f"{self.asignacion} — {self.estudiantes_proyectados} est."


class FuncionAdicional(models.Model):
    """Horas de otras actividades y descripción por profesor y periodo académico."""
    profesor = models.ForeignKey(
        'profesores.Profesor',
        on_delete=models.CASCADE,
        related_name='funciones_adicionales',
        verbose_name='Profesor'
    )
    periodo = models.CharField(max_length=20, verbose_name='Periodo académico')
    horas_otras_actividades = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00')), MaxValueValidator(MAX_HORAS_SEMANALES)],
        verbose_name='Horas para otras actividades'
    )
    descripcion_actividad = models.TextField(
        blank=True,
        verbose_name='Descripción de la actividad'
    )
    actualizado_por = models.ForeignKey(
        'auth_app.Usuario',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='funciones_adicionales_actualizadas',
        verbose_name='Actualizado por'
    )
    fecha_actualizacion = models.DateTimeField(auto_now=True, verbose_name='Última actualización')

    class Meta:
        db_table = 'funciones_adicionales'
        verbose_name = 'Función Adicional'
        verbose_name_plural = 'Funciones Adicionales'
        unique_together = ['profesor', 'periodo']
        ordering = ['periodo', 'profesor__nombres']

    def __str__(self):
        return f"{self.profesor.nombres} ({self.periodo}) — {self.horas_otras_actividades}h otras act."

    def horas_clase(self):
        """Calcula las horas semanales de clase (Horas Aula) del profesor en este periodo."""
        from apps.asignaciones.models import Asignacion
        asigs = Asignacion.objects.filter(
            profesor=self.profesor,
            periodo=self.periodo,
            activa=True,
        )
        total_min = sum(a.duracion_minutos() for a in asigs)
        return (Decimal(total_min) / Decimal('60')).quantize(Decimal('0.01'))

    def total_horas(self):
        return (self.horas_clase() + (self.horas_otras_actividades or Decimal('0.00'))).quantize(Decimal('0.01'))

    def clean(self):
        super().clean()
        if self.horas_otras_actividades is None:
            self.horas_otras_actividades = Decimal('0.00')
        if self.horas_otras_actividades < Decimal('0.00'):
            raise ValidationError('Las horas para otras actividades no pueden ser negativas.')
        if self.profesor_id and self.periodo:
            h_clase = self.horas_clase()
            total = (h_clase + self.horas_otras_actividades).quantize(Decimal('0.01'))
            if total > MAX_HORAS_SEMANALES:
                raise ValidationError(
                    f'El total de horas ({h_clase}h de clase + {self.horas_otras_actividades}h de otras actividades = {total}h) '
                    f'supera el límite máximo permitido de {MAX_HORAS_SEMANALES} horas semanales.'
                )
