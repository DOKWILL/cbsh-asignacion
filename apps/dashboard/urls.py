from django.urls import path
from . import views

app_name = 'dashboard'

urlpatterns = [
    path('', views.index, name='index'),
    path('api/datos/', views.datos_api, name='datos_api'),
    path('api/chat/', views.chat_api, name='chat_api'),
    path('api/chat/historial/', views.chat_historial_api, name='chat_historial'),
    path('api/chat/nueva/', views.chat_nueva_conversacion_api, name='chat_nueva'),
    path('api/informe-pdf/', views.descargar_informe_ejecutivo_pdf, name='informe_pdf'),
    path('api/manual-pdf/', views.descargar_manual_usuario_pdf, name='manual_pdf'),
]
