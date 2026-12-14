from django.urls import path
from . import views

app_name = 'profesores'

urlpatterns = [
    path('', views.profesor_lista, name='lista'),
    path('crear/', views.profesor_crear, name='crear'),
    path('crear-nuevo/', views.profesor_crear_nuevo, name='crear_nuevo'),
    path('importar/', views.profesor_importar, name='importar'),
    path('unificar/', views.profesor_unificar, name='unificar'),
    path('plantilla-excel/', views.profesor_plantilla_excel, name='plantilla_excel'),
    path('<int:pk>/editar/', views.profesor_editar, name='editar'),
    path('<int:pk>/eliminar/', views.profesor_eliminar, name='eliminar'),
]
