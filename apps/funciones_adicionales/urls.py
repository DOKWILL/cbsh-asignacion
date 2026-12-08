from django.urls import path
from . import views

app_name = 'funciones_adicionales'

urlpatterns = [
    path('', views.lista_profesores, name='lista'),
    path('profesor/<int:profesor_id>/', views.gestionar_profesor, name='gestionar_profesor'),
    path('reporte/', views.reporte_general, name='reporte_general'),
    path('reporte/profesor/<int:profesor_id>/', views.reporte_profesor, name='reporte_profesor'),
    path('reporte/general/excel/', views.descargar_general_excel, name='general_excel'),
    path('reporte/general/pdf/', views.descargar_general_pdf, name='general_pdf'),
    path('reporte/profesor/<int:profesor_id>/excel/', views.descargar_profesor_excel, name='profesor_excel'),
    path('reporte/profesor/<int:profesor_id>/pdf/', views.descargar_profesor_pdf, name='profesor_pdf'),
]
