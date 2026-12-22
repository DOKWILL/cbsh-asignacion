from django.urls import path
from . import views

app_name = 'dashboard'

urlpatterns = [
    path('', views.index, name='index'),
    path('api/datos/', views.datos_api, name='datos_api'),
    path('api/chat/', views.chat_api, name='chat_api'),
]
