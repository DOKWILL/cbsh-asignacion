"""Formularios del módulo de Sedes, Aulas y Laboratorios."""
from django import forms
from .models import Sede, EspacioFisico


class SedeForm(forms.ModelForm):
    class Meta:
        model = Sede
        fields = ['nombre', 'direccion', 'activa']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Sede Principal'}),
            'direccion': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Dirección física'}),
            'activa': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class EspacioFisicoForm(forms.ModelForm):
    class Meta:
        model = EspacioFisico
        fields = ['nombre', 'sede', 'tipo', 'capacidad', 'descripcion', 'activo']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Aula 201 o Lab. Química Orgánica'}),
            'sede': forms.Select(attrs={'class': 'form-select'}),
            'tipo': forms.Select(attrs={'class': 'form-select'}),
            'capacidad': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Equipamiento o características'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
