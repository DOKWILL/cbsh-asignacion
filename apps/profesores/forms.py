"""Formularios del módulo de Profesores."""
from django import forms
from .models import Profesor


class ProfesorForm(forms.ModelForm):
    class Meta:
        model = Profesor
        fields = [
            'nombres', 'tipo_documento', 'identificacion',
            'area', 'tipo_vinculacion', 'nivel_formacion', 'categoria_894_833',
            'especialidad', 'fecha_cumpleanos', 'telefono', 'correo', 'es_por_contratar', 'activo'
        ]
        widgets = {
            'nombres': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: APELLIDOS NOMBRES'}),
            'tipo_documento': forms.Select(attrs={'class': 'form-select'}),
            'identificacion': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Número de documento'}),
            'area': forms.Select(attrs={'class': 'form-select'}),
            'tipo_vinculacion': forms.Select(attrs={'class': 'form-select'}),
            'nivel_formacion': forms.Select(attrs={'class': 'form-select'}),
            'categoria_894_833': forms.Select(attrs={'class': 'form-select'}),
            'especialidad': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Matemáticas, Física, Química, Biología'}),
            'fecha_cumpleanos': forms.DateInput(
                format='%Y-%m-%d',
                attrs={'class': 'form-control', 'type': 'date'}
            ),
            'telefono': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Teléfono de contacto'}),
            'correo': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'profesor@unisimon.edu.co'}),
            'es_por_contratar': forms.CheckboxInput(attrs={'class': 'form-check-input', 'id': 'chk-por-contratar'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
