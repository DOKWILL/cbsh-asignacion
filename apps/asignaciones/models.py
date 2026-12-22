"""
Modelos del módulo de Asignación Académica.

Vincula Profesor + Materia (con código) + Espacio Físico (Aula o Laboratorio) + Horario.
Incluye detección GLOBAL de cruces de horario por docente y espacio físico
sin importar qué coordinador o rol realizó la asignación.
"""
from datetime import timedelta
from decimal import Decimal
from django.db import models
from django.db.models import Q
from django.core.exceptions import ValidationError

from .jornadas import obtener_jornada_info, validar_doctor_en_noche


class Asignacion(models.Model):
    """Asignación de horario y espacio físico para un profesor y una materia."""
    DIA_CHOICES = [
        ('lunes', 'Lunes'),
        ('martes', 'Martes'),
        ('miercoles', 'Miércoles'),
        ('jueves', 'Jueves'),
        ('viernes', 'Viernes'),
        ('sabado', 'Sábado'),
        ('domingo', 'Domingo'),
    ]

    AREA_EXACTAS = 'ciencias_exactas'
    AREA_NATURALES = 'ciencias_naturales'
    AREA_LABORATORIOS = 'laboratorios'
    AREA_ADMIN = 'administrador'

    AREA_CHOICES = [
        (AREA_EXACTAS, 'Ciencias Exactas'),
        (AREA_NATURALES, 'Ciencias Naturales'),
        (AREA_LABORATORIOS, 'Laboratorios'),
        (AREA_ADMIN, 'Administración'),
    ]

    profesor = models.ForeignKey(
        'profesores.Profesor', on_delete=models.PROTECT,
        related_name='asignaciones', verbose_name='Profesor'
    )
    materia = models.ForeignKey(
        'materias.Materia', on_delete=models.PROTECT,
        related_name='asignaciones', verbose_name='Curso'
    )
    materias_fusionadas = models.ManyToManyField(
        'materias.Materia',
        blank=True,
        related_name='asignaciones_fusionadas',
        verbose_name='Cursos fusionados (otros programas)',
        help_text='Cursos de igual o similar denominación de otros programas que se dictan en conjunto en este mismo bloque.',
    )
    grupo = models.CharField(
        max_length=20, blank=True, default='T01',
        verbose_name='Grupo / Sección',
        help_text='Ej: T01, T02, L01'
    )
    espacio = models.ForeignKey(
        'espacios.EspacioFisico', on_delete=models.PROTECT,
        null=True, blank=True,
        related_name='asignaciones', verbose_name='Aula / Laboratorio'
    )
    area_coordinacion = models.CharField(
        max_length=25, choices=AREA_CHOICES, default=AREA_EXACTAS,
        verbose_name='Coordinación que asigna'
    )
    dia_semana = models.CharField(
        max_length=12, choices=DIA_CHOICES,
        verbose_name='Día de la semana'
    )
    hora_inicio = models.TimeField(verbose_name='Hora de inicio')
    hora_fin = models.TimeField(verbose_name='Hora de fin')
    periodo = models.CharField(max_length=20, verbose_name='Periodo académico')
    observaciones = models.TextField(blank=True, verbose_name='Observaciones')
    creado_por = models.ForeignKey(
        'auth_app.Usuario', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='asignaciones_creadas',
        verbose_name='Registrado por'
    )
    actualizado_por = models.ForeignKey(
        'auth_app.Usuario', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='asignaciones_actualizadas',
        verbose_name='Última modificación por'
    )
    fecha_creacion = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')
    fecha_actualizacion = models.DateTimeField(auto_now=True, verbose_name='Fecha de actualización')
    activa = models.BooleanField(default=True, verbose_name='Activa')

    class Meta:
        db_table = 'asignaciones'
        verbose_name = 'Asignación Académica'
        verbose_name_plural = 'Asignaciones Académicas'
        ordering = ['periodo', 'dia_semana', 'hora_inicio', 'profesor__nombres']

    def __str__(self):
        grp = f" ({self.grupo})" if self.grupo else ""
        return f"{self.materia.codigo} {self.materia.nombre}{grp} - {self.profesor} [{self.horario_display()}]"

    def horario_display(self):
        if self.dia_semana and self.hora_inicio and self.hora_fin:
            return f"{self.get_dia_semana_display()} {self.hora_inicio.strftime('%H:%M')}-{self.hora_fin.strftime('%H:%M')}"
        return '-'

    def duracion_minutos(self):
        if self.hora_inicio and self.hora_fin:
            ini = timedelta(hours=self.hora_inicio.hour, minutes=self.hora_inicio.minute)
            fin = timedelta(hours=self.hora_fin.hour, minutes=self.hora_fin.minute)
            diff = fin - ini
            return max(0, int(diff.total_seconds() // 60))
        return 0

    def duracion_display(self):
        total_min = self.duracion_minutos()
        if total_min <= 0:
            return '-'
        horas = total_min // 60
        minutos = total_min % 60
        if horas and minutos:
            return f"{horas}h {minutos}min"
        if horas:
            return f"{horas}h"
        return f"{minutos}min"

    def horas_academicas(self):
        """
        Retorna las horas académicas de clase (Decimal con 2 decimales).
        En jornada Noche (18:00-21:00) cada bloque de 45 min equivale a 1 hora académica;
        en las demás jornadas cada 60 min equivale a 1 hora académica.
        """
        mins = self.duracion_minutos()
        if mins <= 0:
            return Decimal('0.00')
        if self.jornada_codigo == 'noche':
            return (Decimal(mins) / Decimal('45')).quantize(Decimal('0.01'))
        return (Decimal(mins) / Decimal('60')).quantize(Decimal('0.01'))

    @property
    def espacio_display(self):
        return str(self.espacio) if self.espacio else 'Por asignar'

    @property
    def espacio_nombre(self):
        return self.espacio.nombre if self.espacio else 'Por asignar'

    @property
    def espacio_sede_nombre(self):
        return self.espacio.sede.nombre if self.espacio else 'Por asignar'

    @property
    def espacio_tipo_display(self):
        return self.espacio.get_tipo_display() if self.espacio else 'Por asignar'

    @property
    def espacio_es_laboratorio(self):
        return bool(self.espacio and self.espacio.es_laboratorio)

    def cursos_fusionados_lista(self):
        """Retorna lista de cursos fusionados (aprovecha prefetch_related si existe)."""
        if not self.pk:
            return []
        return list(self.materias_fusionadas.all())

    @property
    def es_fusionado(self):
        return len(self.cursos_fusionados_lista()) > 0

    @property
    def programas_fusionados_texto(self):
        """Ej: 'Ingeniería Multimedia (2797), Ingeniería Industrial (5320)'."""
        fusionados = self.cursos_fusionados_lista()
        if not fusionados:
            return ''
        partes = []
        for m in fusionados:
            prog_nom = m.programa.nombre if m.programa else 'Sin programa'
            partes.append(f"{prog_nom} ({m.codigo})")
        return ', '.join(partes)

    @property
    def etiqueta_fusion(self):
        """Texto corto para mostrar en listas, horarios de profesor y reportes."""
        txt = self.programas_fusionados_texto
        return f"Curso fusionado con {txt}" if txt else ''

    @property
    def programas_display(self):
        """Programa principal + programas fusionados si aplica."""
        nombres = []
        if self.materia and self.materia.programa:
            nombres.append(self.materia.programa.nombre)
        for m in self.cursos_fusionados_lista():
            if m.programa and m.programa.nombre not in nombres:
                nombres.append(m.programa.nombre)
        return ' + '.join(nombres) if nombres else '-'

    def info_para_programa(self, programa_id):
        """
        Para la vista 'Horario por Programa', determina:
        - curso_local: el curso perteneciente a `programa_id` (principal o uno de los fusionados)
        - es_fusionado: True si tiene al menos un curso fusionado
        - fusion_con_texto: 'Curso fusionado con [Otro(s) Programa(s)]'
        """
        todos = [self.materia] + self.cursos_fusionados_lista()
        curso_local = self.materia
        for m in todos:
            if m.programa_id == programa_id:
                curso_local = m
                break
        otros = [m for m in todos if m.pk != curso_local.pk]
        if not otros:
            return {
                'curso_local': curso_local,
                'es_fusionado': False,
                'fusion_con_texto': '',
                'otros_cursos': [],
            }
        partes = []
        for m in otros:
            p_nom = m.programa.nombre if m.programa else 'Sin programa'
            partes.append(f"{p_nom} ({m.codigo} - {m.nombre})")
        return {
            'curso_local': curso_local,
            'es_fusionado': True,
            'fusion_con_texto': f"Curso fusionado con {', '.join(partes)}",
            'otros_cursos': otros,
        }

    @property
    def area_badge_class(self):
        return {
            self.AREA_EXACTAS: 'bg-primary',
            self.AREA_NATURALES: 'bg-success',
            self.AREA_LABORATORIOS: 'bg-warning text-dark',
            self.AREA_ADMIN: 'bg-dark',
        }.get(self.area_coordinacion, 'bg-secondary')

    @property
    def jornada_info(self):
        return obtener_jornada_info(self.dia_semana, self.hora_inicio, self.hora_fin)

    @property
    def jornada_codigo(self):
        return self.jornada_info['codigo']

    @property
    def jornada_nombre(self):
        return self.jornada_info['nombre']

    @property
    def jornada_particularidad(self):
        return self.jornada_info['particularidad']

    @property
    def jornada_badge_class(self):
        return self.jornada_info['badge_class']

    @classmethod
    def buscar_cruces_globales(
        cls,
        profesor_id,
        espacio_id,
        dia_semana,
        hora_inicio,
        hora_fin,
        periodo,
        exclude_pk=None,
        exclude_pks=None,
        materia_id=None,
        grupo=None,
        materias_fusionadas_ids=None,
    ):
        """
        Detecta cruces de horario y de curso GLOBALMENTE entre TODAS las coordinaciones y roles:
        - Cruce de docente: mismo profesor en el mismo periodo, día y franja horaria solapada.
        - Cruce de espacio físico: mismo salón/laboratorio en el mismo periodo, día y franja solapada.
        - Cruce de curso: mismo curso (directo o fusionado) + mismo grupo en el mismo periodo ya
          asignado a un profesor diferente.
        """
        resultado = {'cruces_profesor': [], 'cruces_espacio': [], 'cruces_curso': []}

        if not periodo:
            return resultado

        periodo_clean = periodo.strip()

        if dia_semana and hora_inicio and hora_fin:
            qs = cls.objects.filter(
                activa=True,
                periodo=periodo_clean,
                dia_semana=dia_semana,
                hora_inicio__lt=hora_fin,
                hora_fin__gt=hora_inicio,
            ).select_related('profesor', 'materia', 'espacio', 'espacio__sede', 'creado_por', 'creado_por__rol')

            if exclude_pk:
                qs = qs.exclude(pk=exclude_pk)
            if exclude_pks:
                qs = qs.exclude(pk__in=exclude_pks)

            if profesor_id:
                resultado['cruces_profesor'] = list(qs.filter(profesor_id=profesor_id))

            if espacio_id:
                resultado['cruces_espacio'] = list(qs.filter(espacio_id=espacio_id))

        # Validar cruce de curso (mismo curso + mismo grupo + mismo periodo asignado a OTRO profesor)
        mat_ids = []
        if materia_id:
            mat_ids.append(materia_id)
        if materias_fusionadas_ids:
            for mid in materias_fusionadas_ids:
                if mid and mid not in mat_ids:
                    mat_ids.append(mid)

        if mat_ids and profesor_id:
            grupo_norm = (grupo or '').strip()
            qs_curso = cls.objects.filter(
                activa=True,
                periodo=periodo_clean,
                grupo__iexact=grupo_norm,
            ).filter(
                Q(materia_id__in=mat_ids) | Q(materias_fusionadas__id__in=mat_ids)
            ).exclude(
                profesor_id=profesor_id
            ).select_related(
                'profesor', 'materia', 'materia__programa', 'espacio', 'espacio__sede', 'creado_por', 'creado_por__rol'
            ).distinct()

            if exclude_pk:
                qs_curso = qs_curso.exclude(pk=exclude_pk)
            if exclude_pks:
                qs_curso = qs_curso.exclude(pk__in=exclude_pks)

            resultado['cruces_curso'] = list(qs_curso)

        return resultado

    def clean(self):
        """Validación a nivel de modelo para integridad de horarios y cruces globales."""
        super().clean()
        if self.hora_inicio and self.hora_fin and self.hora_inicio >= self.hora_fin:
            raise ValidationError('La hora de inicio debe ser anterior a la hora de fin.')

        if self.dia_semana and self.hora_inicio and self.hora_fin:
            info_jornada = obtener_jornada_info(self.dia_semana, self.hora_inicio, self.hora_fin)
            if info_jornada['error_regla']:
                raise ValidationError(info_jornada['error_regla'])

        if self.profesor_id and self.hora_inicio and self.hora_fin:
            error_doctor = validar_doctor_en_noche(self.profesor, self.hora_inicio, self.hora_fin)
            if error_doctor:
                raise ValidationError(error_doctor)

        if self.activa and self.espacio_id and self.dia_semana and self.hora_inicio and self.hora_fin:
            hab_esp, msg_disp = self.espacio.esta_habilitado_en_franja(self.dia_semana, self.hora_inicio, self.hora_fin)
            if not hab_esp:
                raise ValidationError(f'ESPACIO NO DISPONIBLE: {msg_disp}')

        if self.activa and self.dia_semana and self.hora_inicio and self.hora_fin and self.periodo:
            cruces = self.buscar_cruces_globales(
                profesor_id=self.profesor_id,
                espacio_id=self.espacio_id,
                dia_semana=self.dia_semana,
                hora_inicio=self.hora_inicio,
                hora_fin=self.hora_fin,
                periodo=self.periodo,
                exclude_pk=self.pk,
                exclude_pks=getattr(self, '_exclude_pks_fusion', None),
                materia_id=self.materia_id,
                grupo=self.grupo,
            )
            errores = []
            for c in cruces['cruces_curso']:
                coord_info = c.get_area_coordinacion_display()
                if c.creado_por:
                    coord_info += f" (usuario: {c.creado_por.username})"
                errores.append(
                    f'CRUCE DE CURSO: El curso "{c.materia.codigo} - {c.materia.nombre}" (Grupo {c.grupo or "N/A"}) '
                    f'ya está asignado por {coord_info} al profesor "{c.profesor}" '
                    f'el {c.get_dia_semana_display()} de {c.hora_inicio.strftime("%H:%M")} a '
                    f'{c.hora_fin.strftime("%H:%M")} en {c.espacio_display} (periodo {c.periodo}). '
                    f'No puede asignar el mismo curso y grupo a otro profesor; si desea abrir otro grupo, cambie el campo Grupo.'
                )
            for c in cruces['cruces_profesor']:
                coord_info = c.get_area_coordinacion_display()
                if c.creado_por:
                    coord_info += f" (usuario: {c.creado_por.username})"
                errores.append(
                    f'CRUCE DE DOCENTE: El profesor "{c.profesor}" ya fue asignado por {coord_info} '
                    f'en "{c.materia.codigo} - {c.materia.nombre}" (Grupo {c.grupo or "N/A"}) '
                    f'el {c.get_dia_semana_display()} de {c.hora_inicio.strftime("%H:%M")} a '
                    f'{c.hora_fin.strftime("%H:%M")} en {c.espacio_display} (periodo {c.periodo}).'
                )
            for c in cruces['cruces_espacio']:
                coord_info = c.get_area_coordinacion_display()
                if c.creado_por:
                    coord_info += f" (usuario: {c.creado_por.username})"
                errores.append(
                    f'CRUCE DE ESPACIO FÍSICO: "{c.espacio_display}" ya está ocupado por {coord_info} '
                    f'con "{c.materia.codigo} - {c.materia.nombre}" (Prof. {c.profesor}) '
                    f'el {c.get_dia_semana_display()} de {c.hora_inicio.strftime("%H:%M")} a '
                    f'{c.hora_fin.strftime("%H:%M")} (periodo {c.periodo}).'
                )
            if errores:
                raise ValidationError(errores)
