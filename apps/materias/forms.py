"""Formularios del módulo de Programas y Cursos."""
from django import forms
from .models import Programa, Materia


class ProgramaForm(forms.ModelForm):
    class Meta:
        model = Programa
        fields = ['codigo', 'nombre', 'activo']
        widgets = {
            'codigo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: ISI, MED, ENF, MIC'}),
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Ingeniería de Sistemas'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_codigo(self):
        return self.cleaned_data['codigo'].strip().upper()


class MateriaForm(forms.ModelForm):
    class Meta:
        model = Materia
        fields = ['codigo', 'nombre', 'programa', 'tipo_malla', 'semestre', 'creditos', 'activo']
        widgets = {
            'codigo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: MAT101, BIO201, LAB301'}),
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Cálculo Diferencial'}),
            'programa': forms.Select(attrs={'class': 'form-select'}),
            'tipo_malla': forms.TextInput(attrs={
                'class': 'form-control',
                'list': 'mallas-sugeridas',
                'placeholder': 'Ej: Malla 14, 10 semestres o Malla 22, 9 semestres'
            }),
            'semestre': forms.Select(attrs={'class': 'form-select'}),
            'creditos': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 12}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        prog_qs = Programa.objects.filter(activo=True)
        if self.instance and self.instance.pk and self.instance.programa_id:
            prog_qs = Programa.objects.filter(pk=self.instance.programa_id) | prog_qs
        self.fields['programa'].queryset = prog_qs.distinct().order_by('nombre')
        self.fields['programa'].required = True
        self.fields['programa'].empty_label = '-- Seleccione un programa --'

    def clean_codigo(self):
        return self.cleaned_data['codigo'].strip().upper()

    def clean_tipo_malla(self):
        return (self.cleaned_data.get('tipo_malla') or '').strip()

    def clean(self):
        cleaned_data = super().clean()
        codigo = cleaned_data.get('codigo')
        programa = cleaned_data.get('programa')
        tipo_malla = cleaned_data.get('tipo_malla') or ''

        if codigo and programa:
            qs = Materia.objects.filter(
                codigo__iexact=codigo,
                programa=programa,
                tipo_malla__iexact=tipo_malla,
            )
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                malla_txt = tipo_malla or 'sin malla especificada'
                raise forms.ValidationError(
                    f'Ya existe el curso con código "{codigo}" para el programa "{programa.nombre}" '
                    f'({malla_txt}). Para registrar un curso transversal con el mismo código, '
                    f'seleccione un programa diferente o una malla diferente.'
                )
        return cleaned_data
