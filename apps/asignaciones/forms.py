"""Formularios del módulo de Asignación Académica con validación global de cruces."""
from django import forms
from .models import Asignacion
from .jornadas import obtener_jornada_info
from apps.profesores.models import Profesor
from apps.materias.models import Materia
from apps.espacios.models import EspacioFisico


class AsignacionForm(forms.ModelForm):
    class Meta:
        model = Asignacion
        fields = [
            'materia', 'grupo', 'profesor', 'espacio',
            'area_coordinacion', 'periodo',
            'dia_semana', 'hora_inicio', 'hora_fin',
            'observaciones', 'activa',
        ]
        widgets = {
            'materia': forms.Select(attrs={'class': 'form-select', 'id': 'asig-materia'}),
            'grupo': forms.TextInput(attrs={'class': 'form-control', 'id': 'asig-grupo', 'placeholder': 'Ej: G01, L01'}),
            'profesor': forms.Select(attrs={'class': 'form-select', 'id': 'asig-profesor'}),
            'espacio': forms.Select(attrs={'class': 'form-select', 'id': 'asig-espacio'}),
            'area_coordinacion': forms.Select(attrs={'class': 'form-select', 'id': 'asig-area'}),
            'periodo': forms.TextInput(attrs={'class': 'form-control', 'id': 'asig-periodo', 'placeholder': 'Ej: 2026-2'}),
            'dia_semana': forms.Select(attrs={'class': 'form-select', 'id': 'asig-dia'}),
            'hora_inicio': forms.TimeInput(
                format='%H:%M',
                attrs={'class': 'form-control', 'type': 'time', 'id': 'asig-hora-inicio'}
            ),
            'hora_fin': forms.TimeInput(
                format='%H:%M',
                attrs={'class': 'form-control', 'type': 'time', 'id': 'asig-hora-fin'}
            ),
            'observaciones': forms.Textarea(attrs={
                'class': 'form-control', 'rows': 2,
                'placeholder': 'Notas adicionales opcionales sobre el espacio o grupo'
            }),
            'activa': forms.CheckboxInput(attrs={'class': 'form-check-input', 'id': 'asig-activa'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Mostrar activos (pero mantener el actual si se está editando uno inactivo)
        prof_qs = Profesor.objects.filter(activo=True)
        mat_qs = Materia.objects.filter(activo=True)
        esp_qs = EspacioFisico.objects.filter(activo=True).select_related('sede')

        if self.instance and self.instance.pk:
            prof_qs = Profesor.objects.filter(pk=self.instance.profesor_id) | prof_qs
            mat_qs = Materia.objects.filter(pk=self.instance.materia_id) | mat_qs
            if self.instance.espacio_id:
                esp_qs = EspacioFisico.objects.filter(pk=self.instance.espacio_id).select_related('sede') | esp_qs

        self.fields['profesor'].queryset = prof_qs.distinct().order_by('nombres')
        self.fields['materia'].queryset = mat_qs.select_related('programa').distinct().order_by('programa__nombre', 'semestre', 'codigo')
        self.fields['espacio'].queryset = esp_qs.distinct().order_by('sede__nombre', 'tipo', 'nombre')
        self.fields['espacio'].required = False
        self.fields['espacio'].empty_label = '-- Por asignar (definir salón después) --'

    def clean_periodo(self):
        return self.cleaned_data['periodo'].strip()

    def clean(self):
        cleaned_data = super().clean()
        hora_inicio = cleaned_data.get('hora_inicio')
        hora_fin = cleaned_data.get('hora_fin')
        dia_semana = cleaned_data.get('dia_semana')
        profesor = cleaned_data.get('profesor')
        espacio = cleaned_data.get('espacio')
        periodo = cleaned_data.get('periodo')
        activa = cleaned_data.get('activa', True)

        if hora_inicio and hora_fin and hora_inicio >= hora_fin:
            raise forms.ValidationError('La hora de inicio debe ser anterior a la hora de fin.')

        if dia_semana and hora_inicio and hora_fin:
            info_jornada = obtener_jornada_info(dia_semana, hora_inicio, hora_fin)
            if info_jornada['error_regla']:
                raise forms.ValidationError(info_jornada['error_regla'])

        if activa and dia_semana and hora_inicio and hora_fin and periodo:
            cruces = Asignacion.buscar_cruces_globales(
                profesor_id=profesor.pk if profesor else None,
                espacio_id=espacio.pk if espacio else None,
                dia_semana=dia_semana,
                hora_inicio=hora_inicio,
                hora_fin=hora_fin,
                periodo=periodo,
                exclude_pk=self.instance.pk if self.instance else None,
            )

            errores = []
            for c in cruces['cruces_profesor']:
                coord_info = c.get_area_coordinacion_display()
                if c.creado_por:
                    coord_info += f" (usuario: {c.creado_por.username})"
                errores.append(
                    f'CRUCE DE DOCENTE: El profesor "{c.profesor}" ya fue asignado por {coord_info} '
                    f'a "{c.materia.codigo} - {c.materia.nombre}" (Grupo {c.grupo or "N/A"}) '
                    f'el {c.get_dia_semana_display()} de {c.hora_inicio.strftime("%H:%M")} a '
                    f'{c.hora_fin.strftime("%H:%M")} en {c.espacio_display} (periodo {c.periodo}). '
                    f'No puede asignarse de {hora_inicio.strftime("%H:%M")} a {hora_fin.strftime("%H:%M")}.'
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
                raise forms.ValidationError(errores)

        return cleaned_data
