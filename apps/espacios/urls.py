from django.urls import path
from . import views

app_name = 'espacios'

urlpatterns = [
    path('sedes/', views.sede_lista, name='sede_lista'),
    path('sedes/crear/', views.sede_crear, name='sede_crear'),
    path('sedes/<int:pk>/editar/', views.sede_editar, name='sede_editar'),
    path('sedes/<int:pk>/eliminar/', views.sede_eliminar, name='sede_eliminar'),
    path('', views.espacio_lista, name='espacio_lista'),
    path('crear/', views.espacio_crear, name='espacio_crear'),
    path('<int:pk>/editar/', views.espacio_editar, name='espacio_editar'),
    path('<int:pk>/eliminar/', views.espacio_eliminar, name='espacio_eliminar'),
]
