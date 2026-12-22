"""Modelos de Espacios Físicos: Sedes, Aulas, Laboratorios y Disponibilidad Horaria."""
from datetime import time
from django.db import models


# Franjas institucionales estándar para configuración de disponibilidad (Días × Horas)
FRANJAS_DISPONIBILIDAD_CATALOGO = [
    ('MAÑANA', [
        (time(6, 0), time(7, 0), '6:00 - 7:00 a.m.'),
        (time(7, 0), time(8, 0), '7:00 - 8:00 a.m.'),
        (time(8, 0), time(9, 0), '8:00 - 9:00 a.m.'),
        (time(9, 0), time(10, 0), '9:00 - 10:00 a.m.'),
        (time(10, 0), time(11, 0), '10:00 - 11:00 a.m.'),
        (time(11, 0), time(12, 0), '11:00 - 12:00 m.'),
    ]),
    ('MEDIODÍA Y TARDE', [
        (time(12, 0), time(13, 0), '12:00 - 1:00 p.m.'),
        (time(13, 0), time(14, 0), '1:00 - 2:00 p.m.'),
        (time(14, 0), time(15, 0), '2:00 - 3:00 p.m.'),
        (time(15, 0), time(16, 0), '3:00 - 4:00 p.m.'),
        (time(16, 0), time(17, 0), '4:00 - 5:00 p.m.'),
        (time(17, 0), time(18, 0), '5:00 - 6:00 p.m.'),
    ]),
    ('NOCHE (Bloques de 45 min)', [
        (time(18, 0), time(18, 45), '6:00 - 6:45 p.m.'),
        (time(18, 45), time(19, 30), '6:45 - 7:30 p.m.'),
        (time(19, 30), time(20, 15), '7:30 - 8:15 p.m.'),
        (time(20, 15), time(21, 0), '8:15 - 9:00 p.m.'),
    ]),
]

DIAS_DISPONIBILIDAD_CHOICES = [
    ('lunes', 'Lunes'),
    ('martes', 'Martes'),
    ('miercoles', 'Miércoles'),
    ('jueves', 'Jueves'),
    ('viernes', 'Viernes'),
    ('sabado', 'Sábado'),
    ('domingo', 'Domingo'),
]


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
    """Aula o Laboratorio físico dentro de una sede con control de disponibilidad."""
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
    disponible_para_asignacion = models.BooleanField(
        default=True,
        verbose_name='Disponible para asignación',
        help_text='Desmarque si el espacio está temporalmente inhabilitado o en mantenimiento.'
    )
    controlar_disponibilidad = models.BooleanField(
        default=False,
        verbose_name='Restringir por franjas de disponibilidad',
        help_text='Si está activo, el espacio solo podrá asignarse en los días y horas habilitados.'
    )
    nota_disponibilidad = models.CharField(
        max_length=255,
        blank=True,
        verbose_name='Nota de disponibilidad',
        help_text='Ej: Disponible solo mañanas lunes a viernes / En mantenimiento.'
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

    @property
    def estado_disponibilidad_codigo(self):
        if not self.disponible_para_asignacion:
            return 'no_disponible'
        if self.controlar_disponibilidad:
            return 'parcial'
        return 'disponible'

    @property
    def estado_disponibilidad_label(self):
        if not self.disponible_para_asignacion:
            return 'No disponible'
        if self.controlar_disponibilidad:
            return 'Por franjas'
        return 'Disponible total'

    def _franjas_por_dia(self):
        """Retorna mapa {dia_semana: [(hora_inicio, hora_fin), ...]} usando caché prefetched si existe."""
        franjas_dia = {}
        for d in self.disponibilidades.all():
            franjas_dia.setdefault(d.dia_semana, []).append((d.hora_inicio, d.hora_fin))
        return franjas_dia

    def esta_habilitado_en_franja(self, dia_semana, hora_inicio, hora_fin):
        """
        Verifica si el espacio está habilitado para ser asignado en el intervalo [hora_inicio, hora_fin)
        del día indicado, uniendo bloques adyacentes de DisponibilidadEspacio.
        Retorna (bool_habilitado, str_motivo).
        """
        if not self.disponible_para_asignacion:
            nota = f' ({self.nota_disponibilidad})' if self.nota_disponibilidad else ''
            return False, f'El espacio "{self.nombre}" está marcado como NO DISPONIBLE para asignación{nota}.'

        if not self.controlar_disponibilidad:
            return True, ''

        if not (dia_semana and hora_inicio and hora_fin):
            return True, ''

        intervalos = sorted(self._franjas_por_dia().get(dia_semana, []), key=lambda x: x[0])
        if not intervalos:
            dia_lbl = dict(DIAS_DISPONIBILIDAD_CHOICES).get(dia_semana, dia_semana)
            return False, (
                f'El espacio "{self.nombre}" no tiene disponibilidad habilitada el {dia_lbl}. '
                f'Verifique la disponibilidad configurada por el encargado de aulas y laboratorios.'
            )

        # Unir intervalos adyacentes o solapados para cubrir clases de múltiples horas (ej. 08:00-10:00)
        unidos = []
        for ini, fin in intervalos:
            if not unidos or ini > unidos[-1][1]:
                unidos.append([ini, fin])
            else:
                if fin > unidos[-1][1]:
                    unidos[-1][1] = fin

        for ini, fin in unidos:
            if ini <= hora_inicio and fin >= hora_fin:
                return True, ''

        dia_lbl = dict(DIAS_DISPONIBILIDAD_CHOICES).get(dia_semana, dia_semana)
        rangos_txt = ', '.join(f"{i.strftime('%H:%M')}-{f.strftime('%H:%M')}" for i, f in unidos)
        return False, (
            f'El espacio "{self.nombre}" no está disponible el {dia_lbl} de '
            f'{hora_inicio.strftime("%H:%M")} a {hora_fin.strftime("%H:%M")}. '
            f'Franjas habilitadas ese día: {rangos_txt}.'
        )

    def total_bloques_habilitados_semana(self):
        """Número de franjas semanales habilitadas (Lunes a Sábado: 96 bloques si es total)."""
        if not self.disponible_para_asignacion:
            return 0
        if not self.controlar_disponibilidad:
            # 16 franjas diarias × 6 días (Lunes a Sábado)
            return sum(len(franjas) for _, franjas in FRANJAS_DISPONIBILIDAD_CATALOGO) * 6
        return len(list(self.disponibilidades.all()))


class DisponibilidadEspacio(models.Model):
    """Franja horaria habilitada para un Aula o Laboratorio específico."""
    espacio = models.ForeignKey(
        EspacioFisico,
        on_delete=models.CASCADE,
        related_name='disponibilidades',
        verbose_name='Espacio físico'
    )
    dia_semana = models.CharField(
        max_length=12,
        choices=DIAS_DISPONIBILIDAD_CHOICES,
        verbose_name='Día de la semana'
    )
    hora_inicio = models.TimeField(verbose_name='Hora de inicio')
    hora_fin = models.TimeField(verbose_name='Hora de fin')
    actualizado_por = models.ForeignKey(
        'auth_app.Usuario',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='disponibilidades_configuradas',
        verbose_name='Configurado por'
    )
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'espacios_disponibilidad'
        verbose_name = 'Disponibilidad de Espacio'
        verbose_name_plural = 'Disponibilidades de Espacios'
        ordering = ['espacio', 'dia_semana', 'hora_inicio']
        constraints = [
            models.UniqueConstraint(
                fields=['espacio', 'dia_semana', 'hora_inicio', 'hora_fin'],
                name='unique_espacio_dia_franja_disp',
            )
        ]

    def __str__(self):
        return f"{self.espacio.nombre} · {self.get_dia_semana_display()} {self.hora_inicio.strftime('%H:%M')}-{self.hora_fin.strftime('%H:%M')}"
