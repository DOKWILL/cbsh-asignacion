"""
Script de datos iniciales (seed) para el Sistema de Asignación Académica:
Ciencias Naturales, Exactas y Laboratorios — Universidad Simón Bolívar.

Crea:
- Los 4 roles: Administrador, Ciencias Exactas, Ciencias Naturales, Laboratorios
- 4 usuarios de prueba (uno por rol)
- Sedes, Aulas y Laboratorios
- Profesores
- Materias con código por área
- Asignaciones iniciales sin cruces para el periodo 2026-2

Uso:
    python seed/seed_data.py
"""
import os
import sys
from datetime import time
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
django.setup()

from apps.auth_app.models import Rol, Usuario, ConfiguracionSistema
from apps.profesores.models import Profesor
from apps.materias.models import Programa, Materia
from apps.espacios.models import Sede, EspacioFisico
from apps.asignaciones.models import Asignacion


print("=" * 64)
print("  Cargando datos iniciales...")
print("  Asignación Académica — Ciencias Naturales, Exactas y Labs")
print("=" * 64)

# 1. ROLES
rol_admin, _ = Rol.objects.get_or_create(nombre=Rol.ADMIN)
rol_exactas, _ = Rol.objects.get_or_create(nombre=Rol.CIENCIAS_EXACTAS)
rol_naturales, _ = Rol.objects.get_or_create(nombre=Rol.CIENCIAS_NATURALES)
rol_labs, _ = Rol.objects.get_or_create(nombre=Rol.LABORATORIOS)
rol_asistente, _ = Rol.objects.get_or_create(nombre=Rol.ASISTENTE)
print(f"✓ Roles disponibles: {Rol.objects.count()}")

# 2. CONFIGURACIÓN
ConfiguracionSistema.objects.update_or_create(
    clave='periodo_activo',
    defaults={
        'valor': '2026-2',
        'descripcion': 'Periodo académico activo por defecto'
    }
)
print("✓ Periodo activo configurado: 2026-2")

# 3. USUARIOS DE PRUEBA (5 ROLES)
usuarios_seed = [
    ('admin', 'admin123', 'Administrador', 'General', 'admin@unisimon.edu.co', rol_admin, True),
    ('coord_exactas', 'coord123', 'Coord.', 'Ciencias Exactas', 'exactas@unisimon.edu.co', rol_exactas, False),
    ('coord_naturales', 'coord123', 'Coord.', 'Ciencias Naturales', 'naturales@unisimon.edu.co', rol_naturales, False),
    ('coord_labs', 'coord123', 'Coord.', 'Laboratorios', 'laboratorios@unisimon.edu.co', rol_labs, False),
    ('asistente', 'asist123', 'Asistente', 'Académico CBSH', 'asistente@unisimon.edu.co', rol_asistente, False),
]

usuarios_map = {}
for uname, pwd, fname, lname, email, rol, is_super in usuarios_seed:
    user, created = Usuario.objects.get_or_create(
        username=uname,
        defaults={
            'first_name': fname,
            'last_name': lname,
            'email': email,
            'rol': rol,
            'is_staff': is_super,
            'is_superuser': is_super,
            'debe_cambiar_password': False,
        }
    )
    if created:
        user.set_password(pwd)
        user.save()
        print(f"✓ Usuario creado: {uname} / {pwd} ({rol})")
    else:
        print(f"• Usuario ya existe: {uname}")
    usuarios_map[uname] = user

# 4. SEDES
sedes_data = [
    ('Sede Principal', 'Cra. 54 No. 59-102, Barranquilla'),
    ('Sede 3 — Ciencias Básicas', 'Calle 58 No. 55-132, Barranquilla'),
    ('Sede Posgrados e Investigación', 'Cra. 54 No. 64-223, Barranquilla'),
]
sedes = {}
for nombre, direccion in sedes_data:
    sede, _ = Sede.objects.get_or_create(nombre=nombre, defaults={'direccion': direccion})
    sedes[nombre] = sede
print(f"✓ Sedes disponibles: {Sede.objects.count()}")

# 5. AULAS Y LABORATORIOS
espacios_data = [
    ('Aula 101', 'Sede Principal', EspacioFisico.TIPO_AULA, 40, 'Video beam y tablero acrílico'),
    ('Aula 202', 'Sede Principal', EspacioFisico.TIPO_AULA, 35, 'Aula climatizada con sonido'),
    ('Aula 304', 'Sede 3 — Ciencias Básicas', EspacioFisico.TIPO_AULA, 45, 'Aula magistral de matemáticas'),
    ('Aula 305', 'Sede 3 — Ciencias Básicas', EspacioFisico.TIPO_AULA, 35, 'Aula regular'),
    ('Lab. Física Mecánica', 'Sede 3 — Ciencias Básicas', EspacioFisico.TIPO_LABORATORIO, 24, 'Rieles de aire, sensores y osciloscopios'),
    ('Lab. Química General', 'Sede 3 — Ciencias Básicas', EspacioFisico.TIPO_LABORATORIO, 25, 'Campanas de extracción, balanzas analíticas'),
    ('Lab. Biología Molecular', 'Sede Posgrados e Investigación', EspacioFisico.TIPO_LABORATORIO, 20, 'Microscopios ópticos y centrífugas'),
    ('Lab. Microbiología', 'Sede Posgrados e Investigación', EspacioFisico.TIPO_LABORATORIO, 20, 'Cabinas de bioseguridad e incubadoras'),
]
espacios = {}
for nombre, sede_nom, tipo, cap, desc in espacios_data:
    esp, _ = EspacioFisico.objects.get_or_create(
        nombre=nombre, sede=sedes[sede_nom],
        defaults={'tipo': tipo, 'capacidad': cap, 'descripcion': desc}
    )
    espacios[nombre] = esp
print(f"✓ Espacios físicos (Aulas y Laboratorios): {EspacioFisico.objects.count()}")

# 6. PROFESORES
profesores_data = [
    ('Dr. Carlos Mendoza Ruiz', Profesor.TIPO_DOC_CC, '72145890', Profesor.AREA_CIENCIAS_EXACTAS, Profesor.VINC_TC_PLANTA, Profesor.FORM_DOCTOR, Profesor.CAT_SENIOR, '3004123456', 'cmendoza@unisimon.edu.co', 'Matemáticas Aplicadas y Física'),
    ('Dra. Ana Lucía Torres', Profesor.TIPO_DOC_CC, '45678912', Profesor.AREA_CIENCIAS_NATURALES, Profesor.VINC_TC_PLANTA, Profesor.FORM_DOCTOR, Profesor.CAT_ASOCIADO, '3015234567', 'atorres@unisimon.edu.co', 'Química Orgánica e Inorgánica'),
    ('Mg. Luis Fernando Gómez', Profesor.TIPO_DOC_CC, '72987654', Profesor.AREA_CIENCIAS_NATURALES, Profesor.VINC_TC, Profesor.FORM_MAGISTER, Profesor.CAT_JUNIOR, '3026345678', 'lgomez@unisimon.edu.co', 'Biología Celular y Microbiología'),
    ('Mg. Patricia Herrera Díaz', Profesor.TIPO_DOC_CE, '32654789', Profesor.AREA_CIENCIAS_EXACTAS, Profesor.VINC_MT_PLANTA, Profesor.FORM_MAGISTER, Profesor.CAT_NO_CATEGORIZADO, '3047456789', 'pherrera@unisimon.edu.co', 'Cálculo y Álgebra Lineal'),
    ('Dr. Jorge Iván Castro', Profesor.TIPO_DOC_CC, '8745123', Profesor.AREA_NTIC, Profesor.VINC_MT, Profesor.FORM_DOCTOR, Profesor.CAT_EMERITO, '3108567890', 'jcastro@unisimon.edu.co', 'Física Experimental y Biofísica'),
    ('Esp. María Elena Navarro', Profesor.TIPO_DOC_CC, '22456781', Profesor.AREA_CIENCIAS_EXACTAS, Profesor.VINC_CATEDRA, Profesor.FORM_ESPECIALISTA, Profesor.CAT_NO_CATEGORIZADO, '3159678901', 'mnavarro@unisimon.edu.co', 'Estadística y Probabilidad'),
]
profesores = {}
for nombres, tdoc, doc, area, vinc, form, cat, tel, correo, esp in profesores_data:
    prof, _ = Profesor.objects.update_or_create(
        identificacion=doc,
        defaults={
            'nombres': nombres,
            'tipo_documento': tdoc,
            'area': area,
            'tipo_vinculacion': vinc,
            'nivel_formacion': form,
            'categoria_894_833': cat,
            'telefono': tel,
            'correo': correo,
            'especialidad': esp,
        }
    )
    profesores[doc] = prof
print(f"✓ Profesores disponibles: {Profesor.objects.count()}")

# 7. PROGRAMAS Y CURSOS CON CÓDIGO Y SEMESTRE
programas_data = [
    ('ISI', 'Ingeniería de Sistemas'),
    ('IND', 'Ingeniería Industrial'),
    ('IBM', 'Ingeniería Biomédica'),
    ('MED', 'Medicina'),
    ('ENF', 'Enfermería'),
    ('MIC', 'Microbiología'),
]
programas = {}
for cod_p, nom_p in programas_data:
    prog, _ = Programa.objects.update_or_create(codigo=cod_p, defaults={'nombre': nom_p, 'activo': True})
    programas[cod_p] = prog
print(f"✓ Programas disponibles: {Programa.objects.count()}")

materias_data = [
    ('MAT101', 'Cálculo Diferencial', 'ISI', 'Malla 22, 9 semestres', 1, 4),
    ('MAT102', 'Álgebra Lineal', 'ISI', 'Malla 22, 9 semestres', 2, 3),
    ('MAT201', 'Cálculo Integral', 'IND', 'Malla 14, 10 semestres', 2, 4),
    ('EST105', 'Estadística Descriptiva', 'IND', 'Malla 14, 10 semestres', 3, 3),
    ('FIS101', 'Física Mecánica', 'IBM', 'Malla 21, 10 semestres', 2, 4),
    ('QUI101', 'Química General', 'MED', 'Malla 21, 10 semestres', 1, 4),
    ('BIO101', 'Biología Celular', 'ENF', 'Malla 22, 9 semestres', 1, 3),
    ('BIO204', 'Microbiología General', 'MIC', 'Malla 14, 10 semestres', 4, 3),
    ('LAB-FIS101', 'Laboratorio de Física Mecánica', 'IBM', 'Malla 21, 10 semestres', 2, 1),
    ('LAB-QUI101', 'Laboratorio de Química General', 'MED', 'Malla 21, 10 semestres', 1, 1),
    ('LAB-BIO101', 'Laboratorio de Biología Celular', 'ENF', 'Malla 22, 9 semestres', 1, 1),
    ('LAB-MIC204', 'Laboratorio de Microbiología', 'MIC', 'Malla 14, 10 semestres', 4, 1),
]
materias = {}
for codigo, nombre, cod_prog, malla, sem, cred in materias_data:
    mat, _ = Materia.objects.update_or_create(
        codigo=codigo,
        defaults={
            'nombre': nombre,
            'programa': programas[cod_prog],
            'tipo_malla': malla,
            'semestre': sem,
            'creditos': cred,
        }
    )
    materias[codigo] = mat
print(f"✓ Cursos disponibles: {Materia.objects.count()}")

# 8. ASIGNACIONES INICIALES DE EJEMPLO (Periodo 2026-2, sin cruces)
asignaciones_seed = [
    # Ciencias Exactas
    ('72145890', 'MAT101', 'G01', 'Aula 304', Asignacion.AREA_EXACTAS, 'lunes', time(8, 0), time(10, 0), 'coord_exactas'),
    ('72145890', 'FIS101', 'G01', 'Aula 101', Asignacion.AREA_EXACTAS, 'miercoles', time(8, 0), time(10, 0), 'coord_exactas'),
    ('32654789', 'MAT102', 'G01', 'Aula 202', Asignacion.AREA_EXACTAS, 'martes', time(10, 0), time(12, 0), 'coord_exactas'),
    ('22456781', 'EST105', 'G02', 'Aula 305', Asignacion.AREA_EXACTAS, 'jueves', time(14, 0), time(16, 0), 'coord_exactas'),

    # Ciencias Naturales
    ('45678912', 'QUI101', 'G01', 'Aula 101', Asignacion.AREA_NATURALES, 'lunes', time(10, 0), time(12, 0), 'coord_naturales'),
    ('72987654', 'BIO101', 'G01', 'Aula 202', Asignacion.AREA_NATURALES, 'miercoles', time(10, 0), time(12, 0), 'coord_naturales'),
    ('72987654', 'BIO204', 'G01', 'Aula 305', Asignacion.AREA_NATURALES, 'viernes', time(8, 0), time(10, 0), 'coord_naturales'),

    # Laboratorios (mismos profesores en otros horarios, demostrando coordinación integrada)
    ('72145890', 'LAB-FIS101', 'L01', 'Lab. Física Mecánica', Asignacion.AREA_LABORATORIOS, 'lunes', time(14, 0), time(16, 0), 'coord_labs'),
    ('45678912', 'LAB-QUI101', 'L01', 'Lab. Química General', Asignacion.AREA_LABORATORIOS, 'martes', time(8, 0), time(10, 0), 'coord_labs'),
    ('72987654', 'LAB-BIO101', 'L01', 'Lab. Biología Molecular', Asignacion.AREA_LABORATORIOS, 'jueves', time(8, 0), time(10, 0), 'coord_labs'),
    ('8745123', 'LAB-FIS101', 'L02', 'Lab. Física Mecánica', Asignacion.AREA_LABORATORIOS, 'viernes', time(10, 0), time(12, 0), 'coord_labs'),

    # Ejemplos adicionales cubriendo Franja de alta disponibilidad, Mediodía y Noche (bloques 45 min)
    ('32654789', 'MAT201', 'G01', 'Aula 304', Asignacion.AREA_EXACTAS, 'martes', time(6, 0), time(8, 0), 'coord_exactas'),
    ('22456781', 'EST105', 'G03', 'Aula 202', Asignacion.AREA_EXACTAS, 'miercoles', time(12, 0), time(14, 0), 'coord_exactas'),
    ('8745123', 'FIS101', 'G02', 'Aula 101', Asignacion.AREA_EXACTAS, 'jueves', time(18, 0), time(19, 30), 'coord_exactas'),
]

creadas = 0
for doc, cod, grp, esp_nom, area, dia, h_ini, h_fin, uname in asignaciones_seed:
    existe = Asignacion.objects.filter(
        profesor=profesores[doc],
        materia=materias[cod],
        grupo=grp,
        dia_semana=dia,
        hora_inicio=h_ini,
        hora_fin=h_fin,
        periodo='2026-2',
    ).exists()
    if not existe:
        asig = Asignacion(
            profesor=profesores[doc],
            materia=materias[cod],
            grupo=grp,
            espacio=espacios[esp_nom],
            area_coordinacion=area,
            dia_semana=dia,
            hora_inicio=h_ini,
            hora_fin=h_fin,
            periodo='2026-2',
            creado_por=usuarios_map[uname],
            actualizado_por=usuarios_map[uname],
            activa=True,
        )
        asig.full_clean()
        asig.save()
        creadas += 1

print(f"✓ Asignaciones de prueba creadas: {creadas} (Total activas: {Asignacion.objects.filter(activa=True).count()})")
print("=" * 64)
print("  Credenciales de acceso:")
print("  - Administrador:      admin / admin123")
print("  - Ciencias Exactas:   coord_exactas / coord123")
print("  - Ciencias Naturales: coord_naturales / coord123")
print("  - Laboratorios:       coord_labs / coord123")
print("=" * 64)
