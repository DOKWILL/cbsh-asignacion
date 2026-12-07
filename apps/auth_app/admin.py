from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Rol, Usuario, ConfiguracionSistema

admin.site.register(Rol)
admin.site.register(ConfiguracionSistema)


@admin.register(Usuario)
class UsuarioAdmin(UserAdmin):
    list_display = ('username', 'first_name', 'last_name', 'email', 'rol', 'is_active', 'bloqueado')
    list_filter = ('rol', 'is_active', 'bloqueado')
    fieldsets = UserAdmin.fieldsets + (
        ('Rol y Control', {'fields': ('rol', 'bloqueado', 'debe_cambiar_password')}),
    )
