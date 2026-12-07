from django.contrib import admin
from .models import Asignacion


@admin.register(Asignacion)
class AsignacionAdmin(admin.ModelAdmin):
    list_display = ('materia', 'grupo', 'profesor', 'espacio', 'area_coordinacion', 'dia_semana', 'hora_inicio', 'hora_fin', 'periodo', 'activa')
    list_filter = ('periodo', 'area_coordinacion', 'dia_semana', 'activa', 'espacio__tipo')
    search_fields = ('materia__codigo', 'materia__nombre', 'profesor__nombres', 'espacio__nombre')
