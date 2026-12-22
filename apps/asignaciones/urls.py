from django.urls import path
from . import views

app_name = 'asignaciones'

urlpatterns = [
    path('', views.asignacion_lista, name='lista'),
    path('crear/', views.asignacion_crear, name='crear'),
    path('importar/', views.asignacion_importar, name='importar'),
    path('eliminar-por-area/', views.asignacion_eliminar_por_area, name='eliminar_por_area'),
    path('<int:pk>/editar/', views.asignacion_editar, name='editar'),
    path('<int:pk>/eliminar/', views.asignacion_eliminar, name='eliminar'),
    path('api/verificar-cruce/', views.verificar_cruce_api, name='verificar_cruce_api'),
    path('api/espacios-disponibles/', views.espacios_disponibles_api, name='espacios_disponibles_api'),
    path('horarios/', views.horario_docentes, name='horario_docentes'),
    path('horarios/<int:profesor_id>/', views.horario_docente_detalle, name='horario_docente_detalle'),
    path('programas-horarios/', views.horario_programas, name='horario_programas'),
    path('programas-horarios/<int:programa_id>/', views.horario_programa_detalle, name='horario_programa_detalle'),
    path('espacios-horarios/', views.horario_espacios, name='horario_espacios'),
    path('espacios-horarios/<int:espacio_id>/', views.horario_espacio_detalle, name='horario_espacio_detalle'),
]
