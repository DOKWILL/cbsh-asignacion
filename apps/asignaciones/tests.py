"""Pruebas automatizadas de roles, detección global de cruces y reportes Excel/PDF."""
from datetime import time
from django.test import TestCase, Client
from django.urls import reverse

from apps.auth_app.models import Rol, Usuario
from apps.profesores.models import Profesor
from apps.materias.models import Programa, Materia
from apps.espacios.models import Sede, EspacioFisico
from apps.asignaciones.models import Asignacion
from apps.asignaciones.jornadas import obtener_jornada_info


class AsignacionAcademicaTests(TestCase):
    def setUp(self):
        self.rol_admin = Rol.objects.create(nombre=Rol.ADMIN)
        self.rol_exactas = Rol.objects.create(nombre=Rol.CIENCIAS_EXACTAS)
        self.rol_naturales = Rol.objects.create(nombre=Rol.CIENCIAS_NATURALES)
        self.rol_labs = Rol.objects.create(nombre=Rol.LABORATORIOS)

        self.admin = Usuario.objects.create_superuser(
            username='admin_t', password='password123', email='a@u.co', rol=self.rol_admin
        )
        self.coord_exactas = Usuario.objects.create_user(
            username='exactas_t', password='password123', email='e@u.co', rol=self.rol_exactas
        )
        self.coord_naturales = Usuario.objects.create_user(
            username='naturales_t', password='password123', email='n@u.co', rol=self.rol_naturales
        )
        self.coord_labs = Usuario.objects.create_user(
            username='labs_t', password='password123', email='l@u.co', rol=self.rol_labs
        )

        self.sede = Sede.objects.create(nombre='Sede Principal', direccion='Cra 54')
        self.aula1 = EspacioFisico.objects.create(
            nombre='Aula 101', sede=self.sede, tipo=EspacioFisico.TIPO_AULA, capacidad=35
        )
        self.lab1 = EspacioFisico.objects.create(
            nombre='Lab Química', sede=self.sede, tipo=EspacioFisico.TIPO_LABORATORIO, capacidad=20
        )

        self.prof1 = Profesor.objects.create(nombres='Dr. Carlos Mendoza', identificacion='1001')
        self.prof2 = Profesor.objects.create(nombres='Dra. Ana Torres', identificacion='1002')

        self.prog_isi = Programa.objects.create(codigo='ISI', nombre='Ingeniería de Sistemas')
        self.prog_med = Programa.objects.create(codigo='MED', nombre='Medicina')

        self.mat_calc = Materia.objects.create(
            codigo='MAT101', nombre='Cálculo I', programa=self.prog_isi, semestre=1
        )
        self.mat_bio = Materia.objects.create(
            codigo='BIO101', nombre='Biología General', programa=self.prog_med, semestre=1
        )
        self.mat_lab = Materia.objects.create(
            codigo='LAB101', nombre='Lab. Química', programa=self.prog_med, semestre=2
        )

        self.client = Client()

    def test_permisos_catalogos_solo_admin(self):
        # Coordinador no puede crear profesores, materias ni espacios
        self.client.force_login(self.coord_exactas)
        for url_name in ['profesores:crear', 'materias:crear', 'espacios:sede_crear', 'espacios:espacio_crear', 'auth_app:usuario_crear']:
            resp = self.client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 302)
            self.assertEqual(resp.url, reverse('dashboard:index'))

        # Admin sí puede acceder
        self.client.force_login(self.admin)
        for url_name in ['profesores:crear', 'materias:crear', 'espacios:sede_crear', 'espacios:espacio_crear', 'auth_app:usuario_crear']:
            resp = self.client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 200)

    def test_cruce_docente_entre_coordinadores_distintos(self):
        # 1. Ciencias Exactas asigna a prof1 el lunes 08:00-10:00 en Aula 101
        self.client.force_login(self.coord_exactas)
        resp = self.client.post(reverse('asignaciones:crear'), {
            'materia': self.mat_calc.pk,
            'grupo': 'G01',
            'profesor': self.prof1.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2026-2',
            'dia_semana': 'lunes',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Asignacion.objects.count(), 1)

        # 2. Ciencias Naturales intenta asignar al MISMO prof1 el lunes 09:00-11:00 en otro espacio (Lab Química)
        self.client.force_login(self.coord_naturales)
        resp2 = self.client.post(reverse('asignaciones:crear'), {
            'materia': self.mat_bio.pk,
            'grupo': 'G01',
            'profesor': self.prof1.pk,
            'espacio': self.lab1.pk,
            'area_coordinacion': Asignacion.AREA_NATURALES,
            'periodo': '2026-2',
            'dia_semana': 'lunes',
            'hora_inicio': '09:00',
            'hora_fin': '11:00',
            'activa': True,
        })
        self.assertEqual(resp2.status_code, 200)  # Bloqueado por error en formulario
        self.assertEqual(Asignacion.objects.count(), 1)
        self.assertContains(resp2, 'CRUCE DE DOCENTE')
        self.assertContains(resp2, 'Ciencias Exactas')
        self.assertContains(resp2, 'exactas_t')

        # 3. Laboratorios intenta usar Aula 101 el lunes 08:30-09:30 con otro profesor (prof2)
        self.client.force_login(self.coord_labs)
        resp3 = self.client.post(reverse('asignaciones:crear'), {
            'materia': self.mat_lab.pk,
            'grupo': 'L01',
            'profesor': self.prof2.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_LABORATORIOS,
            'periodo': '2026-2',
            'dia_semana': 'lunes',
            'hora_inicio': '08:30',
            'hora_fin': '09:30',
            'activa': True,
        })
        self.assertEqual(resp3.status_code, 200)
        self.assertEqual(Asignacion.objects.count(), 1)
        self.assertContains(resp3, 'CRUCE DE ESPACIO FÍSICO')

        # 4. API AJAX en tiempo real también detecta el cruce
        api_resp = self.client.get(reverse('asignaciones:verificar_cruce_api'), {
            'profesor_id': self.prof1.pk,
            'espacio_id': self.lab1.pk,
            'dia_semana': 'lunes',
            'hora_inicio': '09:00',
            'hora_fin': '11:00',
            'periodo': '2026-2',
        })
        self.assertEqual(api_resp.status_code, 200)
        data = api_resp.json()
        self.assertFalse(data['valido'])
        self.assertEqual(len(data['cruces_profesor']), 1)
        self.assertEqual(data['cruces_profesor'][0]['area'], 'Ciencias Exactas')

        # 5. Horario adyacente (10:00-12:00) para el mismo profesor y otro espacio SÍ debe permitirse
        resp4 = self.client.post(reverse('asignaciones:crear'), {
            'materia': self.mat_lab.pk,
            'grupo': 'L01',
            'profesor': self.prof1.pk,
            'espacio': self.lab1.pk,
            'area_coordinacion': Asignacion.AREA_LABORATORIOS,
            'periodo': '2026-2',
            'dia_semana': 'lunes',
            'hora_inicio': '10:00',
            'hora_fin': '12:00',
            'activa': True,
        })
        self.assertEqual(resp4.status_code, 302)
        self.assertEqual(Asignacion.objects.count(), 2)

    def test_coordinadores_pueden_editar_y_eliminar_cualquier_asignacion(self):
        asig = Asignacion.objects.create(
            profesor=self.prof1, materia=self.mat_calc, grupo='G01',
            espacio=self.aula1, area_coordinacion=Asignacion.AREA_EXACTAS,
            dia_semana='martes', hora_inicio=time(8, 0), hora_fin=time(10, 0),
            periodo='2026-2', creado_por=self.coord_exactas
        )
        # Coordinador de Laboratorios puede editar la asignación creada por Exactas
        self.client.force_login(self.coord_labs)
        resp = self.client.post(reverse('asignaciones:editar', args=[asig.pk]), {
            'materia': self.mat_calc.pk,
            'grupo': 'G02',
            'profesor': self.prof1.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2026-2',
            'dia_semana': 'martes',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
        })
        self.assertEqual(resp.status_code, 302)
        asig.refresh_from_db()
        self.assertEqual(asig.grupo, 'G02')

        # Coordinador de Naturales puede eliminarla
        self.client.force_login(self.coord_naturales)
        resp_del = self.client.post(reverse('asignaciones:eliminar', args=[asig.pk]))
        self.assertEqual(resp_del.status_code, 302)
        self.assertEqual(Asignacion.objects.count(), 0)

    def test_reportes_generales_y_por_profesor_excel_y_pdf(self):
        Asignacion.objects.create(
            profesor=self.prof1, materia=self.mat_calc, grupo='G01',
            espacio=self.aula1, area_coordinacion=Asignacion.AREA_EXACTAS,
            dia_semana='lunes', hora_inicio=time(8, 0), hora_fin=time(10, 0),
            periodo='2026-2', creado_por=self.coord_exactas
        )
        Asignacion.objects.create(
            profesor=self.prof1, materia=self.mat_lab, grupo='L01',
            espacio=self.lab1, area_coordinacion=Asignacion.AREA_LABORATORIOS,
            dia_semana='miercoles', hora_inicio=time(14, 0), hora_fin=time(16, 0),
            periodo='2026-2', creado_por=self.coord_labs
        )

        self.client.force_login(self.coord_naturales)

        # Panel reportes
        self.assertEqual(self.client.get(reverse('reportes:panel')).status_code, 200)

        # General Excel (PK header de zip/xlsx)
        r_g_xlsx = self.client.get(reverse('reportes:general_excel'))
        self.assertEqual(r_g_xlsx.status_code, 200)
        self.assertTrue(r_g_xlsx.content.startswith(b'PK'))

        # General PDF (%PDF header)
        r_g_pdf = self.client.get(reverse('reportes:general_pdf'))
        self.assertEqual(r_g_pdf.status_code, 200)
        self.assertTrue(r_g_pdf.content.startswith(b'%PDF'))

        # Horario por profesor web + Excel + PDF
        self.assertEqual(self.client.get(reverse('asignaciones:horario_docente_detalle', args=[self.prof1.pk])).status_code, 200)

        r_p_xlsx = self.client.get(reverse('reportes:profesor_excel', args=[self.prof1.pk]))
        self.assertEqual(r_p_xlsx.status_code, 200)
        self.assertTrue(r_p_xlsx.content.startswith(b'PK'))

        r_p_pdf = self.client.get(reverse('reportes:profesor_pdf', args=[self.prof1.pk]))
        self.assertEqual(r_p_pdf.status_code, 200)
        self.assertTrue(r_p_pdf.content.startswith(b'%PDF'))

    def test_todas_las_vistas_principales_renderizan_ok(self):
        self.client.force_login(self.admin)
        urls = [
            reverse('dashboard:index'),
            reverse('profesores:lista'),
            reverse('materias:programa_lista'),
            reverse('materias:lista'),
            reverse('espacios:sede_lista'),
            reverse('espacios:espacio_lista'),
            reverse('asignaciones:lista'),
            reverse('asignaciones:crear'),
            reverse('asignaciones:horario_docentes'),
            reverse('asignaciones:horario_docente_detalle', args=[self.prof1.pk]),
            reverse('asignaciones:horario_espacios'),
            reverse('asignaciones:horario_espacio_detalle', args=[self.lab1.pk]),
            reverse('reportes:panel'),
            reverse('auth_app:usuario_lista'),
            reverse('auth_app:configuracion'),
            reverse('auth_app:mi_password'),
        ]
        for url in urls:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f'Falló vista {url}')

    def test_jornadas_particularidades_y_regla_noche_sabado(self):
        # 1. Franja de alta disponibilidad (6:00 a.m. - 8:00 a.m.)
        j1 = obtener_jornada_info('lunes', time(6, 0), time(8, 0))
        self.assertEqual(j1['nombre'], 'Franja de alta disponibilidad')
        self.assertIn('franja nocturna', j1['particularidad'])
        self.assertTrue(j1['es_valida'])

        # 2. Mañana (7:00 a.m. - 1:00 p.m.)
        j2 = obtener_jornada_info('sabado', time(8, 0), time(10, 0))
        self.assertEqual(j2['nombre'], 'Mañana')
        self.assertEqual(j2['particularidad'], 'Franja normal de jornada matinal')
        self.assertTrue(j2['es_valida'])

        # 3. Mediodía (12:00 m. - 2:00 p.m.)
        j3 = obtener_jornada_info('miercoles', time(12, 0), time(14, 0))
        self.assertEqual(j3['nombre'], 'Mediodía')
        self.assertIn('lenguas extranjeras (ILE)', j3['particularidad'])
        self.assertTrue(j3['es_valida'])

        # 4. Tarde (2:00 p.m. - 6:00 p.m.)
        j4 = obtener_jornada_info('jueves', time(14, 0), time(16, 0))
        self.assertEqual(j4['nombre'], 'Tarde')
        self.assertEqual(j4['particularidad'], 'Franja normal de jornada vespertina')
        self.assertTrue(j4['es_valida'])

        # 5. Noche (6:00 p.m. - 9:00 p.m., bloques 45 min, lunes a viernes)
        j5 = obtener_jornada_info('viernes', time(18, 0), time(19, 30))
        self.assertEqual(j5['nombre'], 'Noche')
        self.assertIn('45 minutos', j5['particularidad'])
        self.assertTrue(j5['es_valida'])
        self.assertEqual(j5['aviso_regla'], '')

        # Noche con duración no múltiplo de 45 min genera aviso
        j5_aviso = obtener_jornada_info('viernes', time(18, 0), time(19, 0))
        self.assertIn('45 minutos', j5_aviso['aviso_regla'])

        # 6. Noche en Sábado debe ser bloqueada por el formulario
        self.client.force_login(self.coord_exactas)
        resp = self.client.post(reverse('asignaciones:crear'), {
            'materia': self.mat_calc.pk,
            'grupo': 'G01',
            'profesor': self.prof1.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2026-2',
            'dia_semana': 'sabado',
            'hora_inicio': '18:00',
            'hora_fin': '19:30',
            'activa': True,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Asignacion.objects.count(), 0)
        self.assertContains(resp, 'No aplica sábados')

    def test_crear_curso_con_semestre_y_profesor_con_nuevos_campos(self):
        self.client.force_login(self.admin)

        # Crear curso con programa y semestre numérico
        resp_c = self.client.post(reverse('materias:crear'), {
            'codigo': 'MAT301',
            'nombre': 'Ecuaciones Diferenciales',
            'programa': self.prog_isi.pk,
            'semestre': 4,
            'creditos': 3,
            'activo': True,
        })
        self.assertEqual(resp_c.status_code, 302)
        curso = Materia.objects.get(codigo='MAT301')
        self.assertEqual(curso.programa, self.prog_isi)
        self.assertEqual(curso.semestre, 4)
        self.assertEqual(curso.get_semestre_display(), '4')

        # Crear profesor con tipo documento, área, vinculación, formación y categoría 894-833
        resp_p = self.client.post(reverse('profesores:crear'), {
            'nombres': 'Enf. Laura Salas',
            'tipo_documento': Profesor.TIPO_DOC_CE,
            'identificacion': '99887766',
            'area': Profesor.AREA_NTIC,
            'tipo_vinculacion': Profesor.VINC_MT_PLANTA,
            'nivel_formacion': Profesor.FORM_ENFERMERO,
            'categoria_894_833': Profesor.CAT_ASOCIADO,
            'especialidad': 'Ciencias de la Salud',
            'telefono': '3001112233',
            'correo': 'lsalas@unisimon.edu.co',
            'activo': True,
        })
        self.assertEqual(resp_p.status_code, 302)
        prof = Profesor.objects.get(identificacion='99887766')
        self.assertEqual(prof.get_tipo_documento_display(), 'C.E')
        self.assertEqual(prof.get_area_display(), 'ÁREA NTIC')
        self.assertEqual(prof.get_tipo_vinculacion_display(), 'MT Planta')
        self.assertEqual(prof.get_nivel_formacion_display(), 'Enfermero(a) profesional')
        self.assertEqual(prof.get_categoria_894_833_display(), 'Asociado')

