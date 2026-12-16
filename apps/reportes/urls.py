from django.urls import path
from . import views

app_name = 'reportes'

urlpatterns = [
    path('', views.panel_reportes, name='panel'),
    path('general/excel/', views.descargar_general_excel, name='general_excel'),
    path('general/pdf/', views.descargar_general_pdf, name='general_pdf'),
    path('profesor/<int:profesor_id>/excel/', views.descargar_profesor_excel, name='profesor_excel'),
    path('profesor/<int:profesor_id>/pdf/', views.descargar_profesor_pdf, name='profesor_pdf'),
    path('programa/<int:programa_id>/excel/', views.descargar_programa_excel, name='programa_excel'),
    path('programa/<int:programa_id>/pdf/', views.descargar_programa_pdf, name='programa_pdf'),
    path('por-semestre/', views.reporte_franjas_semestre, name='franjas_semestre'),
    path('por-semestre/excel/', views.descargar_franjas_semestre_excel, name='franjas_semestre_excel'),
    path('asignar-espacio/<int:asignacion_id>/', views.asignar_espacio_reporte, name='asignar_espacio'),
    path('horarios-profesores/excel/', views.descargar_horarios_todos_profesores_excel, name='todos_profesores_excel'),
    path('profesores/excel/', views.descargar_consolidado_profesores_excel, name='profesores_excel'),
    path('profesores/pdf/', views.descargar_consolidado_profesores_pdf, name='profesores_pdf'),
]
