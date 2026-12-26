"""Pruebas automatizadas de roles, detección global de cruces y reportes Excel/PDF."""
import io
from datetime import time
from django.test import TestCase, Client
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook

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
        self.rol_asistente = Rol.objects.create(nombre=Rol.ASISTENTE)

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
        self.asistente = Usuario.objects.create_user(
            username='asistente_t', password='password123', email='as@u.co', rol=self.rol_asistente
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

        # Crear curso con programa, tipo de malla y semestre numérico
        resp_c = self.client.post(reverse('materias:crear'), {
            'codigo': 'MAT301',
            'nombre': 'Ecuaciones Diferenciales',
            'programa': self.prog_isi.pk,
            'tipo_malla': 'Malla 14, 10 semestres',
            'semestre': 4,
            'creditos': 3,
            'activo': True,
        })
        self.assertEqual(resp_c.status_code, 302)
        curso = Materia.objects.get(codigo='MAT301')
        self.assertEqual(curso.programa, self.prog_isi)
        self.assertEqual(curso.tipo_malla, 'Malla 14, 10 semestres')
        self.assertEqual(curso.semestre, 4)
        self.assertEqual(curso.get_semestre_display(), '4')

        # Crear profesor con tipo documento, área, vinculación, formación, categoría 894-833 y fecha de cumpleaños
        resp_p = self.client.post(reverse('profesores:crear'), {
            'nombres': 'Enf. Laura Salas',
            'tipo_documento': Profesor.TIPO_DOC_CE,
            'identificacion': '99887766',
            'area': Profesor.AREA_NTIC,
            'tipo_vinculacion': Profesor.VINC_MT_PLANTA,
            'nivel_formacion': Profesor.FORM_ENFERMERO,
            'categoria_894_833': Profesor.CAT_ASOCIADO,
            'especialidad': 'Ciencias de la Salud',
            'fecha_cumpleanos': '1991-05-14',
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
        self.assertEqual(str(prof.fecha_cumpleanos), '1991-05-14')

        # Verificar que Especialidad y Cumpleaños se muestran en pantalla en la lista de profesores
        resp_lista_p = self.client.get(reverse('profesores:lista'))
        self.assertEqual(resp_lista_p.status_code, 200)
        self.assertContains(resp_lista_p, 'Ciencias de la Salud')
        self.assertContains(resp_lista_p, '14/05/1991')

    def test_importacion_masiva_excel_profesores_y_cursos(self):
        # Coordinador no puede importar
        self.client.force_login(self.coord_exactas)
        self.assertEqual(self.client.get(reverse('profesores:importar')).status_code, 302)
        self.assertEqual(self.client.get(reverse('materias:importar')).status_code, 302)

        # Admin descarga plantillas Excel válidas
        self.client.force_login(self.admin)
        rp = self.client.get(reverse('profesores:plantilla_excel'))
        self.assertEqual(rp.status_code, 200)
        self.assertTrue(rp.content.startswith(b'PK'))

        rc = self.client.get(reverse('materias:plantilla_excel'))
        self.assertEqual(rc.status_code, 200)
        self.assertTrue(rc.content.startswith(b'PK'))

        # 1. Excel de profesores con encabezado en fila 6 (como el archivo institucional)
        wb_p = Workbook()
        ws_p = wb_p.active
        ws_p.append(['TITULO INSTITUCIONAL'])
        ws_p.append([])
        ws_p.append([])
        ws_p.append([])
        ws_p.append([])
        ws_p.append([
            'N°', 'AREA', 'PROFESOR', 'TIPO DE DOCUMENTO', 'N° DE DOCUMENTO DE IDENTIDAD',
            'CELULAR', 'CORREO ELECTRONICO', 'TIPO DE VINCULACIÓN', 'NIVEL DE FORMACIÓN', 'CATEGORIA 894-833'
        ])
        ws_p.append([
            1, 'CIENCIAS NATURALES', 'DOCENTE EXCEL UNO', 'CÉDULA', '55443322',
            '3009998877', 'uno@unisimon.edu.co', 'TCPLANTA', 'DOCTOR', 'SENIOR'
        ])
        ws_p.append([
            2, 'NTIC', 'DOCENTE EXCEL DOS', 'CE', '66554433',
            '3101112233', 'dos@unisimon.edu.co', 'CATEDRA', 'ENFERMERA PROFESIONAL', 'No Categorizado'
        ])
        buf_p = io.BytesIO()
        wb_p.save(buf_p)
        buf_p.seek(0)

        upload_p = SimpleUploadedFile(
            'profesores.xlsx', buf_p.read(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        resp_imp_p = self.client.post(reverse('profesores:importar'), {'archivo_excel': upload_p})
        self.assertEqual(resp_imp_p.status_code, 200)
        p1 = Profesor.objects.get(identificacion='55443322')
        self.assertEqual(p1.get_area_display(), 'ÁREA CIENCIAS NATURALES')
        self.assertEqual(p1.get_tipo_documento_display(), 'C.C')
        self.assertEqual(p1.get_tipo_vinculacion_display(), 'TC Planta')
        self.assertEqual(p1.get_nivel_formacion_display(), 'Doctor(a)')
        self.assertEqual(p1.get_categoria_894_833_display(), 'Senior')

        p2 = Profesor.objects.get(identificacion='66554433')
        self.assertEqual(p2.get_area_display(), 'ÁREA NTIC')
        self.assertEqual(p2.get_tipo_documento_display(), 'C.E')
        self.assertEqual(p2.get_tipo_vinculacion_display(), 'Cátedra')
        self.assertEqual(p2.get_nivel_formacion_display(), 'Enfermero(a) profesional')

        # 2. Excel de cursos (como Mallas_Activas_Consolidadas.xlsx) creando Programa y extrayendo Tipo de malla automáticamente
        wb_c = Workbook()
        ws_c = wb_c.active
        ws_c.append(['Nombre del programa', 'Semestre', 'codigo_curso', 'Curso', 'Creditos'])
        ws_c.append(['ADMINISTRACIÓN DE EMPRESAS (malla 22, 9 semestres)', 3, '5364', 'ÁLGEBRA Y TRIGONOMETRÍA', 3])
        ws_c.append(['ADMINISTRACIÓN DE EMPRESAS (malla 22, 9 semestres)', 1, '5362', 'PROCESOS COMUNICATIVOS I', 2])
        buf_c = io.BytesIO()
        wb_c.save(buf_c)
        buf_c.seek(0)

        upload_c = SimpleUploadedFile(
            'cursos.xlsx', buf_c.read(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        resp_imp_c = self.client.post(reverse('materias:importar'), {'archivo_excel': upload_c})
        self.assertEqual(resp_imp_c.status_code, 200)
        c1 = Materia.objects.get(codigo='5364')
        self.assertEqual(c1.semestre, 3)
        self.assertEqual(c1.creditos, 3)
        self.assertIsNotNone(c1.programa)
        self.assertEqual(c1.programa.nombre, 'ADMINISTRACIÓN DE EMPRESAS')
        self.assertEqual(c1.tipo_malla, 'Malla 22, 9 semestres')

        # 3. Excel de aulas y laboratorios creando Sede automáticamente
        self.client.force_login(self.coord_exactas)
        self.assertEqual(self.client.get(reverse('espacios:espacio_importar')).status_code, 302)

        self.client.force_login(self.admin)
        re_tpl = self.client.get(reverse('espacios:espacio_plantilla_excel'))
        self.assertEqual(re_tpl.status_code, 200)
        self.assertTrue(re_tpl.content.startswith(b'PK'))

        wb_e = Workbook()
        ws_e = wb_e.active
        ws_e.append(['Sede', 'Nombre del espacio', 'Tipo (Aula / Laboratorio)', 'Capacidad', 'Descripción / Equipamiento'])
        ws_e.append(['Sede Cúcuta', 'Aula 405', 'Aula', 42, 'Video beam'])
        ws_e.append(['Sede Cúcuta', 'Lab. Bioquímica', 'Laboratorio', 22, 'Microscopios y centrífuga'])
        buf_e = io.BytesIO()
        wb_e.save(buf_e)
        buf_e.seek(0)

        upload_e = SimpleUploadedFile(
            'espacios.xlsx', buf_e.read(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        resp_imp_e = self.client.post(reverse('espacios:espacio_importar'), {'archivo_excel': upload_e})
        self.assertEqual(resp_imp_e.status_code, 200)
        e_aula = EspacioFisico.objects.get(nombre='Aula 405', sede__nombre='Sede Cúcuta')
        self.assertEqual(e_aula.tipo, EspacioFisico.TIPO_AULA)
        self.assertEqual(e_aula.capacidad, 42)
        e_lab = EspacioFisico.objects.get(nombre='Lab. Bioquímica', sede__nombre='Sede Cúcuta')
        self.assertEqual(e_lab.tipo, EspacioFisico.TIPO_LABORATORIO)
        self.assertEqual(e_lab.capacidad, 22)

    def test_rol_asistente_y_consolidado_profesores_excel_pdf(self):
        self.client.force_login(self.asistente)

        # Permitido: Reportes, Profesores lista, Editar profesor, Consolidado Profesores Excel/PDF
        self.assertEqual(self.client.get(reverse('reportes:panel')).status_code, 200)
        self.assertEqual(self.client.get(reverse('profesores:lista')).status_code, 200)
        self.assertEqual(self.client.get(reverse('profesores:editar', args=[self.prof1.pk])).status_code, 200)

        resp_edit = self.client.post(reverse('profesores:editar', args=[self.prof1.pk]), {
            'nombres': 'Dr. Carlos Mendoza Actualizado',
            'tipo_documento': Profesor.TIPO_DOC_CC,
            'identificacion': self.prof1.identificacion,
            'area': Profesor.AREA_CIENCIAS_EXACTAS,
            'tipo_vinculacion': Profesor.VINC_TC_PLANTA,
            'nivel_formacion': Profesor.FORM_DOCTOR,
            'categoria_894_833': Profesor.CAT_SENIOR,
            'especialidad': 'Física',
            'telefono': '3001234567',
            'correo': 'cmendoza@unisimon.edu.co',
            'activo': True,
        })
        self.assertEqual(resp_edit.status_code, 302)
        self.prof1.refresh_from_db()
        self.assertEqual(self.prof1.nombres, 'Dr. Carlos Mendoza Actualizado')

        r_xlsx = self.client.get(reverse('reportes:profesores_excel'))
        self.assertEqual(r_xlsx.status_code, 200)
        self.assertTrue(r_xlsx.content.startswith(b'PK'))

        r_pdf = self.client.get(reverse('reportes:profesores_pdf'))
        self.assertEqual(r_pdf.status_code, 200)
        self.assertTrue(r_pdf.content.startswith(b'%PDF'))

        # Bloqueado para Asistente: asignaciones, crear/eliminar/importar profesores, cursos, programas, catálogo espacios, usuarios
        self.assertEqual(self.client.get(reverse('asignaciones:horario_espacios')).status_code, 200)
        bloqueadas = [
            reverse('asignaciones:lista'),
            reverse('asignaciones:crear'),
            reverse('profesores:crear'),
            reverse('profesores:importar'),
            reverse('profesores:eliminar', args=[self.prof1.pk]),
            reverse('materias:lista'),
            reverse('materias:programa_lista'),
            reverse('espacios:espacio_lista'),
            reverse('espacios:sede_lista'),
            reverse('auth_app:usuario_lista'),
        ]
        for url in bloqueadas:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302, f'Asistente NO debería poder entrar a {url}')

    def test_funciones_adicionales_validacion_40h_reportes_y_dashboard(self):
        from decimal import Decimal
        from apps.funciones_adicionales.models import FuncionAdicional, ProyeccionAsignacion

        # Crear asignación de 3 horas (08:00 - 11:00) para prof1 en 2026-2
        asig = Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2026-2',
            grupo='G01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(11, 0),
            creado_por=self.coord_exactas,
        )

        # Coordinador puede gestionar Funciones Adicionales
        self.client.force_login(self.coord_exactas)
        url_gestion = reverse('funciones_adicionales:gestionar_profesor', args=[self.prof1.pk])
        self.assertEqual(self.client.get(reverse('funciones_adicionales:lista') + '?periodo=2026-2').status_code, 200)
        self.assertEqual(self.client.get(url_gestion + '?periodo=2026-2').status_code, 200)

        # 1. Bloquear si suma > 40 horas (3h clase + 38h otras = 41h > 40h)
        resp_fail = self.client.post(url_gestion, {
            'periodo': '2026-2',
            f'est_{asig.pk}': '35',
            'horas_otras_actividades': '38',
            'descripcion_actividad': 'Exceso de carga horaria',
        })
        self.assertEqual(resp_fail.status_code, 200)
        self.assertContains(resp_fail, 'supera el máximo permitido de 40 horas')
        self.assertEqual(FuncionAdicional.objects.count(), 0)

        # 2. Permitir si suma <= 40 horas (3h clase + 12.50h otras = 15.50h)
        resp_ok = self.client.post(url_gestion, {
            'periodo': '2026-2',
            f'est_{asig.pk}': '35',
            'horas_otras_actividades': '12.5',
            'descripcion_actividad': 'Investigación formativa y comité curricular',
        })
        self.assertEqual(resp_ok.status_code, 302)

        func = FuncionAdicional.objects.get(profesor=self.prof1, periodo='2026-2')
        self.assertEqual(func.horas_otras_actividades, Decimal('12.50'))
        self.assertEqual(func.descripcion_actividad, 'Investigación formativa y comité curricular')
        proy = ProyeccionAsignacion.objects.get(asignacion=asig)
        self.assertEqual(proy.estudiantes_proyectados, 35)

        # 3. Asistente NO puede editar funciones adicionales, pero SÍ puede ver y descargar reportes
        self.client.force_login(self.asistente)
        self.assertEqual(self.client.get(url_gestion).status_code, 302)
        self.assertEqual(self.client.get(reverse('funciones_adicionales:lista') + '?periodo=2026-2').status_code, 200)
        self.assertEqual(self.client.get(reverse('funciones_adicionales:reporte_general') + '?periodo=2026-2').status_code, 200)
        self.assertEqual(
            self.client.get(reverse('funciones_adicionales:reporte_profesor', args=[self.prof1.pk]) + '?periodo=2026-2').status_code,
            200,
        )

        # Reportes descargables: general e individual en Excel y PDF
        r_gen_xls = self.client.get(reverse('funciones_adicionales:general_excel') + '?periodo=2026-2')
        self.assertEqual(r_gen_xls.status_code, 200)
        self.assertTrue(r_gen_xls.content.startswith(b'PK'))

        r_gen_pdf = self.client.get(reverse('funciones_adicionales:general_pdf') + '?periodo=2026-2')
        self.assertEqual(r_gen_pdf.status_code, 200)
        self.assertTrue(r_gen_pdf.content.startswith(b'%PDF'))

        r_ind_xls = self.client.get(reverse('funciones_adicionales:profesor_excel', args=[self.prof1.pk]) + '?periodo=2026-2')
        self.assertEqual(r_ind_xls.status_code, 200)
        self.assertTrue(r_ind_xls.content.startswith(b'PK'))

        r_ind_pdf = self.client.get(reverse('funciones_adicionales:profesor_pdf', args=[self.prof1.pk]) + '?periodo=2026-2')
        self.assertEqual(r_ind_pdf.status_code, 200)
        self.assertTrue(r_ind_pdf.content.startswith(b'%PDF'))

        # 4. Dashboard incluye los KPI de Horas Aula, Horas Otras Actividades, Total Horas y Est. Proyectados
        resp_dash = self.client.get(reverse('dashboard:index') + '?periodo=2026-2')
        self.assertEqual(resp_dash.status_code, 200)
        self.assertEqual(resp_dash.context['total_horas_aula'], Decimal('3.00'))
        self.assertEqual(resp_dash.context['total_horas_otras'], Decimal('12.50'))
        self.assertEqual(resp_dash.context['total_horas_docentes'], Decimal('15.50'))
        self.assertEqual(resp_dash.context['total_estudiantes_proyectados'], 35)

    def test_asignacion_multibloque_varios_salones_mismo_profesor(self):
        self.client.force_login(self.coord_exactas)
        url_crear = reverse('asignaciones:crear')

        # 1. Caso exacto del usuario: curso de 3 horas -> 2h en Aula 201 (08:00-10:00) + 1h en Lab 1 (10:00-11:00) mismo día y mismo profesor
        resp_ok = self.client.post(url_crear, {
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
            'extra_dia': ['lunes'],
            'extra_hora_inicio': ['10:00'],
            'extra_hora_fin': ['11:00'],
            'extra_espacio': [str(self.lab1.pk)],
        })
        self.assertEqual(resp_ok.status_code, 302)
        asigs = list(Asignacion.objects.filter(materia=self.mat_calc, profesor=self.prof1, grupo='G01').order_by('hora_inicio'))
        self.assertEqual(len(asigs), 2)
        self.assertEqual(asigs[0].espacio, self.aula1)
        self.assertEqual(asigs[0].duracion_minutos(), 120)
        self.assertEqual(asigs[1].espacio, self.lab1)
        self.assertEqual(asigs[1].duracion_minutos(), 60)
        self.assertEqual(sum(a.duracion_minutos() for a in asigs), 180)

        # Editar uno de los bloques muestra el otro bloque relacionado y total 3h
        resp_edit_view = self.client.get(reverse('asignaciones:editar', args=[asigs[0].pk]))
        self.assertEqual(resp_edit_view.status_code, 200)
        self.assertEqual(len(resp_edit_view.context['bloques_relacionados']), 1)
        self.assertEqual(resp_edit_view.context['total_horas_curso_relacionado'], '3h')

        # Pre-llenado desde URL (?materia=&grupo=&profesor=&periodo=)
        resp_prefill = self.client.get(
            f"{url_crear}?materia={self.mat_calc.pk}&grupo=G01&profesor={self.prof1.pk}&periodo=2026-2"
        )
        self.assertEqual(resp_prefill.status_code, 200)
        self.assertEqual(resp_prefill.context['form'].initial['materia'], self.mat_calc.pk)
        self.assertEqual(resp_prefill.context['form'].initial['profesor'], self.prof1.pk)

        # 2. Cruce interno entre Bloque 1 y Bloque 2 (solapamiento del mismo profesor) -> rollback atómico (no guarda ninguno)
        conteo_antes = Asignacion.objects.count()
        resp_cruce_interno = self.client.post(url_crear, {
            'materia': self.mat_bio.pk,
            'grupo': 'G02',
            'profesor': self.prof1.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2026-2',
            'dia_semana': 'martes',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
            'extra_dia': ['martes'],
            'extra_hora_inicio': ['09:00'],
            'extra_hora_fin': ['11:00'],
            'extra_espacio': [str(self.lab1.pk)],
        })
        self.assertEqual(resp_cruce_interno.status_code, 200)
        self.assertContains(resp_cruce_interno, 'CRUCE ENTRE BLOQUES')
        self.assertEqual(Asignacion.objects.count(), conteo_antes)

        # 3. Cruce global en el Bloque 2 contra una asignación previa de otro coordinador -> rollback atómico (no guarda Bloque 1 ni Bloque 2)
        resp_cruce_bd = self.client.post(url_crear, {
            'materia': self.mat_bio.pk,
            'grupo': 'G03',
            'profesor': self.prof1.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2026-2',
            'dia_semana': 'miercoles',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
            'extra_dia': ['lunes'],
            'extra_hora_inicio': ['10:00'],
            'extra_hora_fin': ['11:00'],
            'extra_espacio': [str(self.lab1.pk)],  # Ya ocupado el lunes 10:00-11:00
        })
        self.assertEqual(resp_cruce_bd.status_code, 200)
        self.assertContains(resp_cruce_bd, 'Bloque 2')
        self.assertEqual(Asignacion.objects.count(), conteo_antes)

    def test_importar_horarios_pm_do_cib_fo14_y_aula_por_asignar(self):
        from decimal import Decimal
        from apps.funciones_adicionales.models import FuncionAdicional

        # 1. Dos profesores distintos con aula "Por asignar" (espacio=None) al mismo horario NO deben generar cruce de espacio
        self.client.force_login(self.coord_exactas)
        r1 = self.client.post(reverse('asignaciones:crear'), {
            'materia': self.mat_calc.pk,
            'grupo': 'T01',
            'profesor': self.prof1.pk,
            'espacio': '',
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'lunes',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
        })
        self.assertEqual(r1.status_code, 302)

        r2 = self.client.post(reverse('asignaciones:crear'), {
            'materia': self.mat_bio.pk,
            'grupo': 'T01',
            'profesor': self.prof2.pk,
            'espacio': '',
            'area_coordinacion': Asignacion.AREA_NATURALES,
            'periodo': '2027-1',
            'dia_semana': 'lunes',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
        })
        self.assertEqual(r2.status_code, 302)

        # Verificar que reportes Excel/PDF y listado renderizan OK con espacio=None
        self.assertEqual(self.client.get(reverse('asignaciones:lista') + '?tipo_espacio=por_asignar').status_code, 200)
        self.assertEqual(self.client.get(reverse('reportes:general_excel')).status_code, 200)
        self.assertEqual(self.client.get(reverse('reportes:general_pdf')).status_code, 200)

        # 2. Importar formato PM-DO-CIB-FO14 (diurno + nocturno 45 min + otras actividades)
        csv_sample = (
            ",,UNIVERSIDAD SIMÓN BOLÍVAR - SEDE CÚCUTA,,,,,,,,,PM-DO-CIB-FO14\n"
            ",,'Departamento de Ciencias Básicas, Sociales y Humanas - Ciencias Exactas',,,,,,,,,Periodo 2027-1\n"
            "DOCENTE:,DOCENTE PRUEBA FO14,,,,,HORAS CLASE,,5,TOTAL,15,LINEAMIENTO\n"
            "HORA,MAÑANA,,,,,,,,,,\n"
            ",LUNES,,MARTES,,MIERCOLES,,JUEVES,,VIERNES ,,SABADO \n"
            "8:00 - 9:00 a.m.,INGENIERIA DE SISTEMAS - SEM 4,,,,,,,,,,\n"
            ",FISICA PRUEBA (5099),,,,,,,,,,\n"
            ",Aula:,Grupo: T01,,,,,,,,,\n"
            "9:00 - 10:00 a.m.,INGENIERIA DE SISTEMAS - SEM 4,,,,,,,,,,\n"
            ",FISICA PRUEBA (5099),,,,,,,,,,\n"
            ",Aula:,Grupo: T01,,,,,,,,,\n"
            "HORA,NOCHE,,,,,,,,,,\n"
            ",LUNES,,MARTES,,MIERCOLES,,JUEVES,,VIERNES ,,SABADO \n"
            "18:00 -18:45 p.m.,INGENIERIA INDUSTRIAL - SEM 4,,,,,,,,,,\n"
            ",FISICA NOCTURNA (5399),,,,,,,,,,\n"
            ",Aula:,Grupo: T01,,,,,,,,,\n"
            "18:45 -19:30 p.m.,INGENIERIA INDUSTRIAL - SEM 4,,,,,,,,,,\n"
            ",FISICA NOCTURNA (5399),,,,,,,,,,\n"
            ",Aula:,Grupo: T01,,,,,,,,,\n"
            "19:30 - 20:15 p.m.,INGENIERIA INDUSTRIAL - SEM 4,,,,,,,,,,\n"
            ",FISICA NOCTURNA (5399),,,,,,,,,,\n"
            ",Aula:,Grupo: T01,,,,,,,,,\n"
            "OTRAS ACTIVIDADES (horas semanales),,,,,,,,,,,\n"
            "TUTORIAS CAMFI,,,,,,,,,,,6\n"
            "PLANIFICACION,,,,,,,,,,,4\n"
        )

        resp_imp = self.client.post(reverse('asignaciones:importar'), {
            'texto_csv': csv_sample,
            'periodo': '2027-1',
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'importar_otras_actividades': 'on',
        })
        self.assertEqual(resp_imp.status_code, 200)
        res = resp_imp.context['resultado']
        self.assertEqual(res['docentes_procesados'], 1)
        self.assertEqual(res['asignaciones_creadas'], 2)  # 1 bloque diurno (2h) + 1 bloque nocturno (3h acad.)
        self.assertEqual(res['horas_clase_importadas'], Decimal('5.00'))
        self.assertEqual(res['horas_otras_importadas'], Decimal('10.00'))

        prof_imp = Profesor.objects.get(nombres='DOCENTE PRUEBA FO14')
        func_imp = FuncionAdicional.objects.get(profesor=prof_imp, periodo='2027-1')
        self.assertEqual(func_imp.horas_otras_actividades, Decimal('10.00'))
        self.assertIn('TUTORIAS CAMFI', func_imp.descripcion_actividad)

        # 3. Re-importar sin reemplazar debe omitir duplicados (0 creadas, 2 omitidas)
        resp_imp2 = self.client.post(reverse('asignaciones:importar'), {
            'texto_csv': csv_sample,
            'periodo': '2027-1',
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'importar_otras_actividades': 'on',
        })
        self.assertEqual(resp_imp2.status_code, 200)
        self.assertEqual(resp_imp2.context['resultado']['asignaciones_creadas'], 0)
        self.assertEqual(resp_imp2.context['resultado']['asignaciones_omitidas'], 2)

    def test_unificar_profesores_duplicados_y_match_apellidos_nombres(self):
        from decimal import Decimal
        from apps.funciones_adicionales.models import FuncionAdicional
        from apps.profesores.unificador import detectar_pares_duplicados

        # 1. Crear profesor oficial (Apellidos Nombres, cédula real, correo, celular, 0 asignaciones)
        prof_oficial = Profesor.objects.create(
            nombres='ZAMBRANO MEDINA NIXON',
            tipo_documento=Profesor.TIPO_DOC_CC,
            identificacion='1130245816',
            area=Profesor.AREA_CIENCIAS_EXACTAS,
            tipo_vinculacion=Profesor.VINC_CATEDRA,
            nivel_formacion=Profesor.FORM_MAGISTER,
            categoria_894_833=Profesor.CAT_JUNIOR,
            telefono='3109998877',
            correo='nzambrano@unisimon.edu.co',
            activo=True,
        )
        # Crear profesor duplicado temporal (Nombres Apellidos, PEND-0070, con asignaciones y función adicional)
        prof_pend = Profesor.objects.create(
            nombres='NIXON ZAMBRANO MEDINA',
            tipo_documento=Profesor.TIPO_DOC_CC,
            identificacion='PEND-0070',
            area=Profesor.AREA_CIENCIAS_EXACTAS,
            activo=True,
        )
        asig1 = Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=prof_pend,
            espacio=None,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='miercoles',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
        )
        asig2 = Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=prof_pend,
            espacio=None,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(18, 0),
            hora_fin=time(19, 30),
        )
        FuncionAdicional.objects.create(
            profesor=prof_pend,
            periodo='2027-1',
            horas_otras_actividades=Decimal('5.00'),
            descripcion_actividad='- TUTORIAS (5 h)',
        )

        # 2. Verificar detección automática del par
        pares = detectar_pares_duplicados()
        self.assertTrue(
            any(p['oficial'].pk == prof_oficial.pk and p['duplicado'].pk == prof_pend.pk for p in pares)
        )

        # 3. Unificar desde la vista web como Admin
        self.client.force_login(self.admin)
        resp_get = self.client.get(reverse('profesores:unificar'))
        self.assertEqual(resp_get.status_code, 200)
        self.assertContains(resp_get, 'ZAMBRANO MEDINA NIXON')
        self.assertContains(resp_get, 'PEND-0070')

        resp_post = self.client.post(reverse('profesores:unificar'), {
            'modo': 'lote',
            'par_unificar': [f'{prof_oficial.pk}:{prof_pend.pk}'],
        })
        self.assertEqual(resp_post.status_code, 200)

        # El registro PEND-0070 fue eliminado y todas las asignaciones/funciones pasaron al oficial
        self.assertFalse(Profesor.objects.filter(identificacion='PEND-0070').exists())
        prof_oficial.refresh_from_db()
        self.assertEqual(prof_oficial.nombres, 'ZAMBRANO MEDINA NIXON')
        self.assertEqual(prof_oficial.identificacion, '1130245816')
        self.assertEqual(prof_oficial.correo, 'nzambrano@unisimon.edu.co')
        self.assertEqual(prof_oficial.telefono, '3109998877')
        self.assertEqual(Asignacion.objects.filter(profesor=prof_oficial).count(), 2)
        self.assertEqual(
            FuncionAdicional.objects.get(profesor=prof_oficial, periodo='2027-1').horas_otras_actividades,
            Decimal('5.00'),
        )

        # 4. Futuro importador con variación de orden y ortografía NO crea duplicados PEND-XXXX
        prof_bravo = Profesor.objects.create(
            nombres='BRAVO VALERO JOSE ANTONIO',
            tipo_documento=Profesor.TIPO_DOC_CE,
            identificacion='99881122',
            area=Profesor.AREA_CIENCIAS_EXACTAS,
            correo='abravo@unisimon.edu.co',
            activo=True,
        )
        csv_match = (
            ",,UNIVERSIDAD SIMÓN BOLÍVAR - SEDE CÚCUTA,,,,,,,,,PM-DO-CIB-FO14\n"
            ",,Ciencias Exactas,,,,,,,,,Periodo 2027-1\n"
            "DOCENTE:,ANTONIO JOSE BRAVO ALERO,,,,,HORAS CLASE,,2,TOTAL,2,LINEAMIENTO\n"
            "HORA,MAÑANA,,,,,,,,,,\n"
            ",LUNES,,MARTES,,MIERCOLES,,JUEVES,,VIERNES ,,SABADO \n"
            "8:00 - 9:00 a.m.,INGENIERIA INDUSTRIAL - SEM 2,,,,,,,,,,\n"
            ",CALCULO DIFERENCIAL (2793),,,,,,,,,,\n"
            ",Aula:,Grupo: T01,,,,,,,,,\n"
            "9:00 - 10:00 a.m.,INGENIERIA INDUSTRIAL - SEM 2,,,,,,,,,,\n"
            ",CALCULO DIFERENCIAL (2793),,,,,,,,,,\n"
            ",Aula:,Grupo: T01,,,,,,,,,\n"
        )
        resp_imp = self.client.post(reverse('asignaciones:importar'), {
            'texto_csv': csv_match,
            'periodo': '2027-1',
            'area_coordinacion': Asignacion.AREA_EXACTAS,
        })
        self.assertEqual(resp_imp.status_code, 200)
        self.assertEqual(resp_imp.context['resultado']['profesores_creados'], 0)
        self.assertEqual(Asignacion.objects.filter(profesor=prof_bravo, periodo='2027-1').count(), 1)

    def test_profesor_provisional_nuevo_1_2_y_edicion_a_real(self):
        self.client.force_login(self.admin)

        # 1. Crear 2 profesores provisionales consecutivos (PROFESOR NUEVO_1 y PROFESOR NUEVO_2)
        resp_create = self.client.post(reverse('profesores:crear_nuevo'), {
            'area': Profesor.AREA_CIENCIAS_EXACTAS,
            'tipo_vinculacion': Profesor.VINC_TC,
            'especialidad': 'Matemáticas',
            'cantidad': '2',
        })
        self.assertEqual(resp_create.status_code, 302)

        p1 = Profesor.objects.get(nombres='PROFESOR NUEVO_1')
        p2 = Profesor.objects.get(nombres='PROFESOR NUEVO_2')
        self.assertTrue(p1.es_por_contratar)
        self.assertTrue(p2.es_por_contratar)
        self.assertEqual(p1.identificacion, 'NUEVO-001')
        self.assertEqual(p2.identificacion, 'NUEVO-002')
        self.assertEqual(Profesor.siguiente_numero_nuevo(), 3)

        # 2. Asignar un curso a PROFESOR NUEVO_1
        asig = Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=p1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
        )

        # 3. Filtrar provisionales en listado
        resp_list = self.client.get(reverse('profesores:lista') + '?provisionales=1')
        self.assertEqual(resp_list.status_code, 200)
        self.assertContains(resp_list, 'PROFESOR NUEVO_1')
        self.assertContains(resp_list, 'PROFESOR NUEVO_2')

        # 4. Al contratar el profesor real, editar PROFESOR NUEVO_1 -> quita es_por_contratar y conserva sus asignaciones
        resp_edit = self.client.post(reverse('profesores:editar', args=[p1.pk]), {
            'nombres': 'RAMIREZ GOMEZ ANDRES FELIPE',
            'tipo_documento': Profesor.TIPO_DOC_CC,
            'identificacion': '1090445566',
            'area': Profesor.AREA_CIENCIAS_EXACTAS,
            'tipo_vinculacion': Profesor.VINC_TC,
            'nivel_formacion': Profesor.FORM_MAGISTER,
            'categoria_894_833': Profesor.CAT_JUNIOR,
            'especialidad': 'Matemáticas Aplicadas',
            'telefono': '3154445566',
            'correo': 'aramirez@unisimon.edu.co',
            'es_por_contratar': True,  # Incluso si olvidan desmarcarla, se desmarca al poner datos reales
            'activo': True,
        })
        self.assertEqual(resp_edit.status_code, 302)

        p1.refresh_from_db()
        self.assertEqual(p1.nombres, 'RAMIREZ GOMEZ ANDRES FELIPE')
        self.assertEqual(p1.identificacion, '1090445566')
        self.assertFalse(p1.es_por_contratar)
        asig.refresh_from_db()
        self.assertEqual(asig.profesor_id, p1.pk)

    def test_chat_asistente_y_excel_horarios_todos_profesores_por_hoja(self):
        import json
        from decimal import Decimal
        from openpyxl import load_workbook
        from apps.funciones_adicionales.models import FuncionAdicional

        # Crear asignaciones: prof1 ocupado lunes 08:00-10:00 en aula1 (2h), prof2 libre (0h)
        Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
        )
        FuncionAdicional.objects.create(
            profesor=self.prof1,
            periodo='2027-1',
            horas_otras_actividades=Decimal('10.00'),
            descripcion_actividad='- INVESTIGACION (10 h)',
        )

        self.client.force_login(self.admin)
        chat_url = reverse('dashboard:chat_api')

        # 1. Chat: Profesores con horas inferiores a 24
        r1 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Listado de profesores con horas asignadas inferiores a 24', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r1.status_code, 200)
        d1 = r1.json()['data']
        self.assertGreaterEqual(len(d1['filas']), 2)
        self.assertIn('24', d1['titulo'])

        # 2. Chat: Disponibilidad lunes de 8 a 10 (prof1 ocupado, prof2 disponible)
        r2 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': '¿Qué profesores tienen disponibilidad el lunes de 8 a 10?', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r2.status_code, 200)
        nombres_disp = [f[0]['texto'] if isinstance(f[0], dict) else f[0] for f in r2.json()['data']['filas']]
        self.assertIn(self.prof2.nombres, nombres_disp)
        self.assertNotIn(self.prof1.nombres, nombres_disp)

        # 2b. Chat: "¿A qué profesores se les puede asignar Cálculo Integral el lunes de 8:00 a 10:00?"
        # Debe mostrar los profesores disponibles en esa franja con sus horas asignadas (incluso si ya completan 40h
        # con Otras Actividades), ordenados de menor a mayor horas asignadas, y NO mostrar a prof1 (ocupado en esa
        # franja) ni el listado de asignaciones de cursos con denominación similar.
        prof3 = Profesor.objects.create(
            nombres='TORRES RAMIREZ LAURA',
            identificacion='99887766',
            area=Profesor.AREA_CIENCIAS_EXACTAS,
            especialidad='Matemáticas',
            activo=True,
        )
        Asignacion.objects.create(
            materia=self.mat_bio,
            profesor=prof3,
            espacio=self.lab1,
            area_coordinacion=Asignacion.AREA_NATURALES,
            periodo='2027-1',
            grupo='T01',
            dia_semana='martes',
            hora_inicio=time(14, 0),
            hora_fin=time(16, 0),
        )
        FuncionAdicional.objects.create(
            profesor=prof3,
            periodo='2027-1',
            horas_otras_actividades=Decimal('38.00'),
            descripcion_actividad='- TUTORIA (38 h)',
        )
        r2b = self.client.post(
            chat_url,
            data=json.dumps({
                'pregunta': '¿A qué profesores se les puede asignar Cálculo Integral el lunes de 8:00 a 10:00?',
                'periodo': '2027-1',
            }),
            content_type='application/json',
        )
        self.assertEqual(r2b.status_code, 200)
        d2b = r2b.json()['data']
        self.assertIn('Profesores Disponibles', d2b['titulo'])
        self.assertIn('Horas Asignadas', d2b['columnas'])
        nombres_2b = [f[0]['texto'] if isinstance(f[0], dict) else f[0] for f in d2b['filas']]
        horas_2b = [f[2] for f in d2b['filas']]
        self.assertNotIn(self.prof1.nombres, nombres_2b)
        self.assertIn(self.prof2.nombres, nombres_2b)
        self.assertIn(prof3.nombres, nombres_2b)
        # Ordenado de menor a mayor horas asignadas: prof2 (0 h) antes que prof3 (2 h)
        self.assertLess(nombres_2b.index(self.prof2.nombres), nombres_2b.index(prof3.nombres))
        self.assertEqual(horas_2b[nombres_2b.index(self.prof2.nombres)], '0 h')
        self.assertEqual(horas_2b[nombres_2b.index(prof3.nombres)], '2 h')

        # 2c. Chat: Curso con palabra "Laboratorio" en el nombre + horario "de 2 a 4 de la tarde" (14:00-16:00)
        # No debe enrutar a espacios físicos y debe excluir a prof3 (ocupado martes 14:00-16:00)
        r2c = self.client.post(
            chat_url,
            data=json.dumps({
                'pregunta': '¿A qué profesor le puedo asignar Laboratorio de Biología el martes de 2 a 4 de la tarde?',
                'periodo': '2027-1',
            }),
            content_type='application/json',
        )
        self.assertEqual(r2c.status_code, 200)
        d2c = r2c.json()['data']
        self.assertIn('Profesores Disponibles', d2c['titulo'])
        nombres_2c = [f[0]['texto'] if isinstance(f[0], dict) else f[0] for f in d2c['filas']]
        self.assertNotIn(prof3.nombres, nombres_2c)
        self.assertIn(self.prof1.nombres, nombres_2c)
        self.assertIn(self.prof2.nombres, nombres_2c)

        # Limpiar prof3 para no alterar el conteo de hojas del Excel en el paso 5
        prof3.asignaciones.all().delete()
        FuncionAdicional.objects.filter(profesor=prof3).delete()
        prof3.delete()

        # 3. Chat: Aulas disponibles lunes de 8 a 10 (aula1 ocupada, lab1 libre)
        r3 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Aulas o espacios disponibles el lunes de 8 a 10', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r3.status_code, 200)
        esp_disp = [f[0] for f in r3.json()['data']['filas']]
        self.assertNotIn(self.aula1.nombre, esp_disp)

        # 4. Chat: Consulta por profesor específico (horario, horas y disponibilidad puntual)
        r4 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Horario de Carlos Mendoza', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r4.status_code, 200)
        self.assertIn('Carlos Mendoza', r4.json()['data']['titulo'])
        self.assertEqual(len(r4.json()['data']['filas']), 1)

        r4_disp = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': '¿Está disponible Carlos Mendoza el lunes de 8 a 10?', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r4_disp.status_code, 200)
        self.assertIn('NO está disponible', r4_disp.json()['data']['respuesta'])

        r4_horas = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': '¿Cuántas horas asignadas tiene Carlos Mendoza?', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r4_horas.status_code, 200)
        self.assertIn('Carlos Mendoza', r4_horas.json()['data']['titulo'])

        # 4a. Chat: Horarios generales / por día / por franja / por aula específica / cumpleaños / funciones / programas / reportes
        r_hor_gen = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Muéstrame los horarios del lunes', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r_hor_gen.status_code, 200)
        self.assertIn('Horarios Programados', r_hor_gen.json()['data']['titulo'])
        self.assertEqual(len(r_hor_gen.json()['data']['filas']), 1)

        r_hor_prof_clase = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': '¿Qué profesores tienen clase el lunes de 8 a 10?', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r_hor_prof_clase.status_code, 200)
        self.assertIn('Horarios Programados', r_hor_prof_clase.json()['data']['titulo'])
        self.assertEqual(len(r_hor_prof_clase.json()['data']['filas']), 1)

        r_hor_aula = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Horario del Aula 101', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r_hor_aula.status_code, 200)
        self.assertIn('Horario de Aula 101', r_hor_aula.json()['data']['titulo'])
        self.assertEqual(len(r_hor_aula.json()['data']['filas']), 1)

        from datetime import date
        self.prof1.fecha_cumpleanos = date(1985, 5, 14)
        self.prof1.save(update_fields=['fecha_cumpleanos'])
        r_cumple = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Cumpleaños de profesores en mayo', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r_cumple.status_code, 200)
        self.assertIn('Cumpleaños de Profesores', r_cumple.json()['data']['titulo'])
        self.assertEqual(len(r_cumple.json()['data']['filas']), 1)

        r_func = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Funciones adicionales', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r_func.status_code, 200)
        self.assertIn('Funciones Adicionales', r_func.json()['data']['titulo'])

        r_dir = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Listado de profesores', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r_dir.status_code, 200)
        self.assertIn('Directorio de Profesores', r_dir.json()['data']['titulo'])
        self.assertEqual(len(r_dir.json()['data']['filas']), 2)

        r_prog = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': '¿Qué programas hay?', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r_prog.status_code, 200)
        self.assertIn('Programas Académicos', r_prog.json()['data']['titulo'])

        # 4b-bis. Chat: Códigos/cursos de un programa o de un curso específico -> solo Código, Nombre del curso, Programa y Malla
        self.mat_calc.tipo_malla = 'Malla 22, 9 semestres'
        self.mat_calc.save(update_fields=['tipo_malla'])

        r_cod_prog = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Códigos de Medicina', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r_cod_prog.status_code, 200)
        d_cp = r_cod_prog.json()['data']
        self.assertEqual(d_cp['columnas'], ['Código', 'Nombre del curso', 'Programa', 'Malla'])
        self.assertEqual(len(d_cp['filas']), 2)  # BIO101 y LAB101 de Medicina

        r_cod_curso = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': '¿Cuál es el código de Cálculo I?', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r_cod_curso.status_code, 200)
        d_cc = r_cod_curso.json()['data']
        self.assertEqual(d_cc['columnas'], ['Código', 'Nombre del curso', 'Programa', 'Malla'])
        self.assertEqual(len(d_cc['filas']), 1)
        self.assertEqual(d_cc['filas'][0], ['MAT101', 'Cálculo I', 'Ingeniería de Sistemas', 'Malla 22, 9 semestres'])

        r_rep = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Descargar reportes en excel', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r_rep.status_code, 200)
        self.assertIn('Reportes y Descargas', r_rep.json()['data']['titulo'])

        # 4b. Verificar que JARVIS CBSH aparece y responde en TODOS los 5 roles
        for usr in [self.admin, self.coord_exactas, self.coord_naturales, self.coord_labs, self.asistente]:
            self.client.force_login(usr)
            r_page = self.client.get(reverse('dashboard:index'))
            self.assertEqual(r_page.status_code, 200)
            self.assertContains(r_page, 'JARVIS CBSH')
            r_chat_rol = self.client.post(
                chat_url,
                data=json.dumps({'pregunta': 'Resumen general', 'periodo': '2027-1'}),
                content_type='application/json',
            )
            self.assertEqual(r_chat_rol.status_code, 200)
            self.assertTrue(r_chat_rol.json()['ok'])
        self.client.force_login(self.admin)

        # 5. Reporte Excel multi-hoja (1 hoja por profesor + hoja RESUMEN)
        r_xls = self.client.get(reverse('reportes:todos_profesores_excel') + '?periodo=2027-1')
        self.assertEqual(r_xls.status_code, 200)
        self.assertTrue(r_xls.content.startswith(b'PK'))
        wb = load_workbook(io.BytesIO(r_xls.content))
        self.assertIn('RESUMEN', wb.sheetnames)
        # RESUMEN + 2 profesores activos = 3 hojas
        self.assertEqual(len(wb.sheetnames), 3)

        # Con filtro solo_con_carga=1: RESUMEN + prof1 (prof2 no tiene clases ni otras act.) = 2 hojas
        r_xls_carga = self.client.get(reverse('reportes:todos_profesores_excel') + '?periodo=2027-1&solo_con_carga=1')
        self.assertEqual(r_xls_carga.status_code, 200)
        wb2 = load_workbook(io.BytesIO(r_xls_carga.content))
        self.assertEqual(len(wb2.sheetnames), 2)

    def test_importar_horarios_protege_otras_areas_y_profesores_ya_cargados(self):
        from decimal import Decimal
        from apps.funciones_adicionales.models import FuncionAdicional

        # 1. Profesor de Ciencias Exactas (otra área) ya cargado
        prof_ex = Profesor.objects.create(
            nombres='PEREZ EXACTO UNO',
            tipo_documento=Profesor.TIPO_DOC_CC,
            identificacion='700001',
            area=Profesor.AREA_CIENCIAS_EXACTAS,
            activo=True,
        )
        Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=prof_ex,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
        )
        FuncionAdicional.objects.create(
            profesor=prof_ex,
            periodo='2027-1',
            horas_otras_actividades=Decimal('16.00'),
            descripcion_actividad='- ORIGINAL EXACTAS (16 h)',
        )

        # 2. Profesor de Ciencias Naturales que YA tiene horario cargado
        prof_nat_ya = Profesor.objects.create(
            nombres='GOMEZ NATURAL CARGADO',
            tipo_documento=Profesor.TIPO_DOC_CC,
            identificacion='700002',
            area=Profesor.AREA_CIENCIAS_NATURALES,
            activo=True,
        )
        Asignacion.objects.create(
            materia=self.mat_bio,
            profesor=prof_nat_ya,
            espacio=self.lab1,
            area_coordinacion=Asignacion.AREA_NATURALES,
            periodo='2027-1',
            grupo='T01',
            dia_semana='martes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
        )
        FuncionAdicional.objects.create(
            profesor=prof_nat_ya,
            periodo='2027-1',
            horas_otras_actividades=Decimal('20.00'),
            descripcion_actividad='- ORIGINAL NATURALES (20 h)',
        )

        # 3. Profesor de Ciencias Naturales SIN horario aún (el único que debe importarse)
        prof_nat_libre = Profesor.objects.create(
            nombres='LOPEZ NATURAL NUEVO',
            tipo_documento=Profesor.TIPO_DOC_CC,
            identificacion='700003',
            area=Profesor.AREA_CIENCIAS_NATURALES,
            activo=True,
        )

        csv_mix = (
            ",,UNIVERSIDAD SIMÓN BOLÍVAR - SEDE CÚCUTA,,,,,,,,,PM-DO-CIB-FO14\n"
            ",,Ciencias Naturales,,,,,,,,,Periodo 2027-1\n"
            "DOCENTE:,PEREZ EXACTO UNO,,,,,HORAS CLASE,,2,TOTAL,10,LINEAMIENTO\n"
            "HORA,MAÑANA,,,,,,,,,,\n"
            ",LUNES,,MARTES,,MIERCOLES,,JUEVES,,VIERNES ,,SABADO \n"
            "10:00 - 11:00 a.m.,MEDICINA - SEM 1,,,,,,,,,,\n"
            ",BIOLOGIA CELULAR (9901),,,,,,,,,,\n"
            ",Aula:,Grupo: T01,,,,,,,,,\n"
            "OTRAS ACTIVIDADES,,,,,,,,,,,\n"
            "SOBRESCRITURA INDEBIDA,,,,,,,,,,,8\n"
            ",,UNIVERSIDAD SIMÓN BOLÍVAR - SEDE CÚCUTA,,,,,,,,,PM-DO-CIB-FO14\n"
            ",,Ciencias Naturales,,,,,,,,,Periodo 2027-1\n"
            "DOCENTE:,GOMEZ NATURAL CARGADO,,,,,HORAS CLASE,,2,TOTAL,10,LINEAMIENTO\n"
            "HORA,MAÑANA,,,,,,,,,,\n"
            ",LUNES,,MARTES,,MIERCOLES,,JUEVES,,VIERNES ,,SABADO \n"
            "10:00 - 11:00 a.m.,MEDICINA - SEM 1,,,,,,,,,,\n"
            ",BIOLOGIA CELULAR (9901),,,,,,,,,,\n"
            ",Aula:,Grupo: T02,,,,,,,,,\n"
            "OTRAS ACTIVIDADES,,,,,,,,,,,\n"
            "SOBRESCRITURA INDEBIDA,,,,,,,,,,,8\n"
            ",,UNIVERSIDAD SIMÓN BOLÍVAR - SEDE CÚCUTA,,,,,,,,,PM-DO-CIB-FO14\n"
            ",,Ciencias Naturales,,,,,,,,,Periodo 2027-1\n"
            "DOCENTE:,LOPEZ NATURAL NUEVO,,,,,HORAS CLASE,,2,TOTAL,12,LINEAMIENTO\n"
            "HORA,MAÑANA,,,,,,,,,,\n"
            ",LUNES,,MARTES,,MIERCOLES,,JUEVES,,VIERNES ,,SABADO \n"
            "8:00 - 9:00 a.m.,MEDICINA - SEM 1,,,,,,,,,,\n"
            ",BIOLOGIA CELULAR (9901),,,,,,,,,,\n"
            ",Aula:,Grupo: T03,,,,,,,,,\n"
            "9:00 - 10:00 a.m.,MEDICINA - SEM 1,,,,,,,,,,\n"
            ",BIOLOGIA CELULAR (9901),,,,,,,,,,\n"
            ",Aula:,Grupo: T03,,,,,,,,,\n"
            "OTRAS ACTIVIDADES,,,,,,,,,,,\n"
            "TUTORIA BIOLOGIA,,,,,,,,,,,10\n"
        )

        # Coordinador de Ciencias Naturales importa (incluso si intentara enviar otra área, el servidor fuerza naturales)
        self.client.force_login(self.coord_naturales)
        resp = self.client.post(reverse('asignaciones:importar'), {
            'texto_csv': csv_mix,
            'periodo': '2027-1',
            'area_coordinacion': Asignacion.AREA_EXACTAS,  # debe ser ignorado por ser coord_naturales
            'importar_otras_actividades': 'on',
            'proteger_con_horario': 'on',
        })
        self.assertEqual(resp.status_code, 200)
        res = resp.context['resultado']
        self.assertEqual(res['area_coordinacion'], Asignacion.AREA_NATURALES)
        self.assertEqual(res['profesores_omitidos_otra_area'], 1)
        self.assertEqual(res['profesores_protegidos_con_horario'], 1)
        self.assertEqual(res['docentes_procesados'], 1)
        self.assertEqual(res['asignaciones_creadas'], 1)

        # Verificar que prof_ex y prof_nat_ya NO fueron tocados ni en asignaciones ni en funciones adicionales
        self.assertEqual(Asignacion.objects.filter(profesor=prof_ex, periodo='2027-1').count(), 1)
        self.assertEqual(
            FuncionAdicional.objects.get(profesor=prof_ex, periodo='2027-1').horas_otras_actividades,
            Decimal('16.00'),
        )
        self.assertEqual(Asignacion.objects.filter(profesor=prof_nat_ya, periodo='2027-1').count(), 1)
        self.assertEqual(
            FuncionAdicional.objects.get(profesor=prof_nat_ya, periodo='2027-1').horas_otras_actividades,
            Decimal('20.00'),
        )
        # Verificar que prof_nat_libre SÍ recibió su horario y sus 10h de otras actividades
        self.assertEqual(Asignacion.objects.filter(profesor=prof_nat_libre, periodo='2027-1').count(), 1)
        self.assertEqual(
            FuncionAdicional.objects.get(profesor=prof_nat_libre, periodo='2027-1').horas_otras_actividades,
            Decimal('10.00'),
        )

    def test_eliminar_asignaciones_por_area_y_permisos_coordinador(self):
        from decimal import Decimal
        from apps.funciones_adicionales.models import FuncionAdicional

        prof_ex = Profesor.objects.create(
            nombres='PEREZ EXACTAS ELIM',
            identificacion='810001',
            area=Profesor.AREA_CIENCIAS_EXACTAS,
            activo=True,
        )
        prof_nat = Profesor.objects.create(
            nombres='GOMEZ NATURALES ELIM',
            identificacion='810002',
            area=Profesor.AREA_CIENCIAS_NATURALES,
            activo=True,
        )

        # Asignaciones en 2027-1 (Exactas y Naturales) y en 2026-2 (Exactas)
        Asignacion.objects.create(
            materia=self.mat_calc, profesor=prof_ex, espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS, periodo='2027-1', grupo='G01',
            dia_semana='lunes', hora_inicio=time(8, 0), hora_fin=time(10, 0),
        )
        Asignacion.objects.create(
            materia=self.mat_calc, profesor=prof_ex, espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS, periodo='2026-2', grupo='G01',
            dia_semana='martes', hora_inicio=time(8, 0), hora_fin=time(10, 0),
        )
        Asignacion.objects.create(
            materia=self.mat_bio, profesor=prof_nat, espacio=self.lab1,
            area_coordinacion=Asignacion.AREA_NATURALES, periodo='2027-1', grupo='G01',
            dia_semana='miercoles', hora_inicio=time(10, 0), hora_fin=time(12, 0),
        )
        FuncionAdicional.objects.create(
            profesor=prof_ex, periodo='2027-1',
            horas_otras_actividades=Decimal('10.00'), descripcion_actividad='Tutorías',
        )
        FuncionAdicional.objects.create(
            profesor=prof_nat, periodo='2027-1',
            horas_otras_actividades=Decimal('12.00'), descripcion_actividad='Lab',
        )

        url_elim = reverse('asignaciones:eliminar_por_area')

        # 1. Asistente NO puede acceder
        self.client.force_login(self.asistente)
        resp_asist = self.client.post(url_elim, {
            'area_objetivo': Profesor.AREA_CIENCIAS_EXACTAS,
            'periodo': '2027-1',
            'confirmar_eliminacion': 'on',
        })
        self.assertEqual(resp_asist.status_code, 302)
        self.assertEqual(Asignacion.objects.count(), 3)

        # 2. Coordinador de Ciencias Exactas NO puede eliminar Ciencias Naturales
        self.client.force_login(self.coord_exactas)
        resp_forb = self.client.post(url_elim, {
            'area_objetivo': Profesor.AREA_CIENCIAS_NATURALES,
            'periodo': '2027-1',
            'confirmar_eliminacion': 'on',
        })
        self.assertEqual(resp_forb.status_code, 302)
        self.assertEqual(Asignacion.objects.filter(profesor=prof_nat).count(), 1)

        # 3. Sin marcar confirmación NO elimina nada
        resp_noconf = self.client.post(url_elim, {
            'area_objetivo': Profesor.AREA_CIENCIAS_EXACTAS,
            'periodo': '2027-1',
        })
        self.assertEqual(resp_noconf.status_code, 302)
        self.assertEqual(Asignacion.objects.filter(profesor=prof_ex, periodo='2027-1').count(), 1)

        # 4. Coordinador de Ciencias Exactas SÍ elimina Exactas en 2027-1 (sin tocar 2026-2 ni Naturales)
        resp_ok = self.client.post(url_elim, {
            'area_objetivo': Profesor.AREA_CIENCIAS_EXACTAS,
            'periodo': '2027-1',
            'confirmar_eliminacion': 'on',
            'eliminar_funciones_adicionales': 'on',
        })
        self.assertEqual(resp_ok.status_code, 302)
        self.assertEqual(Asignacion.objects.filter(profesor=prof_ex, periodo='2027-1').count(), 0)
        self.assertEqual(Asignacion.objects.filter(profesor=prof_ex, periodo='2026-2').count(), 1)
        self.assertEqual(Asignacion.objects.filter(profesor=prof_nat, periodo='2027-1').count(), 1)
        self.assertFalse(FuncionAdicional.objects.filter(profesor=prof_ex, periodo='2027-1').exists())
        self.assertTrue(FuncionAdicional.objects.filter(profesor=prof_nat, periodo='2027-1').exists())
        # Los profesores siguen intactos en el catálogo
        self.assertTrue(Profesor.objects.filter(pk=prof_ex.pk).exists())

        # 5. Administrador SÍ puede eliminar cualquier área (ej. Ciencias Naturales en todos los periodos)
        self.client.force_login(self.admin)
        resp_list = self.client.get(reverse('asignaciones:lista'))
        self.assertEqual(resp_list.status_code, 200)
        self.assertContains(resp_list, 'Eliminar por Área')

        resp_admin = self.client.post(url_elim, {
            'area_objetivo': Profesor.AREA_CIENCIAS_NATURALES,
            'periodo': '',
            'confirmar_eliminacion': 'on',
        })
        self.assertEqual(resp_admin.status_code, 302)
        self.assertEqual(Asignacion.objects.filter(profesor=prof_nat).count(), 0)
        # Funciones adicionales de prof_nat siguen intactas porque no se marcó el checkbox opcional
        self.assertTrue(FuncionAdicional.objects.filter(profesor=prof_nat, periodo='2027-1').exists())

    def test_profesor_doctor_no_puede_asignarse_en_la_noche(self):
        import json

        prof_doc = Profesor.objects.create(
            nombres='VALENCIA RAMOS RICARDO',
            identificacion='820001',
            area=Profesor.AREA_CIENCIAS_EXACTAS,
            nivel_formacion=Profesor.FORM_DOCTOR,
            activo=True,
        )
        self.client.force_login(self.coord_exactas)
        url_crear = reverse('asignaciones:crear')

        # 1. Crear asignación en Noche (18:00-19:30) para profesor Doctor -> bloqueado con alerta de título de Doctor
        resp_noche = self.client.post(url_crear, {
            'materia': self.mat_calc.pk,
            'grupo': 'G01',
            'profesor': prof_doc.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'lunes',
            'hora_inicio': '18:00',
            'hora_fin': '19:30',
            'activa': True,
        })
        self.assertEqual(resp_noche.status_code, 200)
        self.assertContains(resp_noche, 'título de Doctor')
        self.assertEqual(Asignacion.objects.filter(profesor=prof_doc).count(), 0)

        # 2. Horario que cruza después de las 18:00 (17:00-19:00) para Doctor -> también bloqueado
        resp_cruce_noche = self.client.post(url_crear, {
            'materia': self.mat_calc.pk,
            'grupo': 'G01',
            'profesor': prof_doc.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'martes',
            'hora_inicio': '17:00',
            'hora_fin': '19:00',
            'activa': True,
        })
        self.assertEqual(resp_cruce_noche.status_code, 200)
        self.assertContains(resp_cruce_noche, 'título de Doctor')
        self.assertEqual(Asignacion.objects.filter(profesor=prof_doc).count(), 0)

        # 3. Multi-bloque: Bloque 1 en mañana y Bloque 2 en noche para Doctor -> rollback atómico (0 creados)
        resp_multi = self.client.post(url_crear, {
            'materia': self.mat_calc.pk,
            'grupo': 'G01',
            'profesor': prof_doc.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'miercoles',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
            'extra_dia': ['miercoles'],
            'extra_hora_inicio': ['18:00'],
            'extra_hora_fin': ['19:30'],
            'extra_espacio': [str(self.aula1.pk)],
        })
        self.assertEqual(resp_multi.status_code, 200)
        self.assertContains(resp_multi, 'título de Doctor')
        self.assertEqual(Asignacion.objects.filter(profesor=prof_doc).count(), 0)

        # 4. Tarde terminando exactamente a las 18:00 (16:00-18:00) para Doctor -> SÍ permitido
        resp_tarde = self.client.post(url_crear, {
            'materia': self.mat_calc.pk,
            'grupo': 'G01',
            'profesor': prof_doc.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'jueves',
            'hora_inicio': '16:00',
            'hora_fin': '18:00',
            'activa': True,
        })
        self.assertEqual(resp_tarde.status_code, 302)
        asig_ok = Asignacion.objects.get(profesor=prof_doc)

        # 5. Editar esa asignación para pasarla a Noche -> bloqueado
        resp_edit = self.client.post(reverse('asignaciones:editar', args=[asig_ok.pk]), {
            'materia': self.mat_calc.pk,
            'grupo': 'G01',
            'profesor': prof_doc.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'jueves',
            'hora_inicio': '18:00',
            'hora_fin': '19:30',
            'activa': True,
        })
        self.assertEqual(resp_edit.status_code, 200)
        self.assertContains(resp_edit, 'título de Doctor')

        # 6. Profesor Magíster (prof1) en la noche -> SÍ permitido
        resp_mag = self.client.post(url_crear, {
            'materia': self.mat_calc.pk,
            'grupo': 'G02',
            'profesor': self.prof1.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'lunes',
            'hora_inicio': '18:00',
            'hora_fin': '19:30',
            'activa': True,
        })
        self.assertEqual(resp_mag.status_code, 302)

        # 7. API AJAX en tiempo real retorna valido=False y error_doctor_noche
        r_api = self.client.get(reverse('asignaciones:verificar_cruce_api'), {
            'profesor_id': prof_doc.pk,
            'dia_semana': 'lunes',
            'hora_inicio': '18:00',
            'hora_fin': '19:30',
            'periodo': '2027-1',
        })
        self.assertEqual(r_api.status_code, 200)
        data_api = r_api.json()
        self.assertFalse(data_api['valido'])
        self.assertIn('Doctor', data_api['error_doctor_noche'])

        # 8. JARVIS excluye al profesor Doctor al consultar disponibilidad en la noche
        r_jarvis = self.client.post(
            reverse('dashboard:chat_api'),
            data=json.dumps({
                'pregunta': '¿A qué profesores se les puede asignar Cálculo el lunes de 6 a 8 de la noche?',
                'periodo': '2027-1',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_jarvis.status_code, 200)
        nombres_noche = [f[0]['texto'] if isinstance(f[0], dict) else f[0] for f in r_jarvis.json()['data']['filas']]
        self.assertNotIn(prof_doc.nombres, nombres_noche)
        self.assertIn(self.prof2.nombres, nombres_noche)

    def test_fusion_cursos_entre_programas_y_horario_por_programa(self):
        import json

        # Crear cursos con igual/similar denominación en programas distintos y otro en el mismo programa
        mat_calc_med = Materia.objects.create(
            codigo='MAT101M', nombre='Cálculo I', programa=self.prog_med, semestre=1, tipo_malla='Malla 22, 9 semestres'
        )
        mat_calc_isi_2 = Materia.objects.create(
            codigo='MAT102', nombre='Cálculo II', programa=self.prog_isi, semestre=2, tipo_malla='Malla 22, 9 semestres'
        )

        self.client.force_login(self.coord_exactas)
        url_crear = reverse('asignaciones:crear')

        # 1. Bloquear fusión entre cursos del MISMO programa
        resp_mismo_prog = self.client.post(url_crear, {
            'materia': self.mat_calc.pk,
            'materias_fusionadas': [mat_calc_isi_2.pk],
            'grupo': 'G01',
            'profesor': self.prof1.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'lunes',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
        })
        self.assertEqual(resp_mismo_prog.status_code, 200)
        self.assertContains(resp_mismo_prog, 'programas diferentes')
        self.assertEqual(Asignacion.objects.count(), 0)

        # 2. Permitir fusión entre Cálculo I (Ingeniería de Sistemas) y Cálculo I (Medicina) incluso con 2 bloques
        resp_ok = self.client.post(url_crear, {
            'materia': self.mat_calc.pk,
            'materias_fusionadas': [mat_calc_med.pk],
            'grupo': 'F01',
            'profesor': self.prof1.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'lunes',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
            'extra_dia': ['miercoles'],
            'extra_hora_inicio': ['08:00'],
            'extra_hora_fin': ['09:00'],
            'extra_espacio': [str(self.aula1.pk)],
        })
        self.assertEqual(resp_ok.status_code, 302)
        asigs = list(Asignacion.objects.filter(profesor=self.prof1, periodo='2027-1').order_by('dia_semana'))
        self.assertEqual(len(asigs), 2)
        # Ambos bloques quedan fusionados con mat_calc_med y solo cuentan 3h totales para el profesor (2h + 1h)
        for a in asigs:
            self.assertTrue(a.es_fusionado)
            self.assertIn(mat_calc_med, a.cursos_fusionados_lista())
        self.assertEqual(sum(a.duracion_minutos() for a in asigs), 180)

        # 3. Horario por Programa: listado y detalle de AMBOS programas muestran "Curso fusionado con [otro programa]"
        r_prog_list = self.client.get(reverse('asignaciones:horario_programas') + '?periodo=2027-1')
        self.assertEqual(r_prog_list.status_code, 200)
        self.assertContains(r_prog_list, '2 fusionado(s)')

        r_isi = self.client.get(reverse('asignaciones:horario_programa_detalle', args=[self.prog_isi.pk]) + '?periodo=2027-1')
        self.assertEqual(r_isi.status_code, 200)
        self.assertContains(r_isi, 'Curso fusionado con Medicina')

        r_med = self.client.get(reverse('asignaciones:horario_programa_detalle', args=[self.prog_med.pk]) + '?periodo=2027-1')
        self.assertEqual(r_med.status_code, 200)
        self.assertContains(r_med, 'MAT101M')
        self.assertContains(r_med, 'Curso fusionado con Ingeniería de Sistemas')

        # 4. Listado de Asignaciones y Horario del Profesor también muestran la insignia de fusión
        r_asig_list = self.client.get(reverse('asignaciones:lista'))
        self.assertContains(r_asig_list, 'Curso fusionado con Medicina')

        r_prof = self.client.get(reverse('asignaciones:horario_docente_detalle', args=[self.prof1.pk]) + '?periodo=2027-1')
        self.assertContains(r_prof, 'Curso fusionado con Medicina')

        # 5. JARVIS CBSH al consultar "Horarios de Medicina" incluye el curso fusionado indicando con qué programa
        r_jarvis = self.client.post(
            reverse('dashboard:chat_api'),
            data=json.dumps({'pregunta': 'Horarios de Medicina', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r_jarvis.status_code, 200)
        d_j = r_jarvis.json()['data']
        self.assertEqual(len(d_j['filas']), 2)
        self.assertIn('Curso fusionado con Ingeniería de Sistemas', d_j['filas'][0][4])

    def test_fusion_automatica_desde_curso_ya_asignado_sin_cruces(self):
        # 1. Curso A (Cálculo I - Ingeniería de Sistemas) YA está asignado en 2 bloques (Lun 08:00-10:00 y Mie 08:00-09:00)
        mat_calc_med = Materia.objects.create(
            codigo='MAT101M2', nombre='Cálculo I', programa=self.prog_med, semestre=1, tipo_malla='Malla 22, 9 semestres'
        )
        asig_b1 = Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
            activa=True,
        )
        asig_b2 = Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='miercoles',
            hora_inicio=time(8, 0),
            hora_fin=time(9, 0),
            activa=True,
        )

        self.client.force_login(self.coord_exactas)

        # 2. Al abrir Nueva Asignación, el contexto expone el curso ya asignado en asignaciones_fusionables_json
        resp_get = self.client.get(reverse('asignaciones:crear'))
        self.assertEqual(resp_get.status_code, 200)
        self.assertContains(resp_get, 'Dr. Carlos Mendoza')
        self.assertContains(resp_get, 'Aula 101')

        # 3. API AJAX verificar_cruce_api con exclude_pks de los bloques base -> valido=True, 0 cruces de profesor ni espacio
        base_ids_str = f'{asig_b1.pk},{asig_b2.pk}'
        r_api = self.client.get(reverse('asignaciones:verificar_cruce_api'), {
            'profesor_id': self.prof1.pk,
            'espacio_id': self.aula1.pk,
            'dia_semana': 'lunes',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'periodo': '2027-1',
            'exclude_pks': base_ids_str,
        })
        self.assertEqual(r_api.status_code, 200)
        d_api = r_api.json()
        self.assertTrue(d_api['valido'])
        self.assertEqual(len(d_api['cruces_profesor']), 0)
        self.assertEqual(len(d_api['cruces_espacio']), 0)

        # 4. Guardar Nueva Asignación para Cálculo I (Medicina) fusionado con la asignación existente
        #    usando exactamente el mismo profesor, día, horas y aula -> DEBE guardar sin cruces y sin duplicar horas
        resp_post = self.client.post(reverse('asignaciones:crear'), {
            'materia': mat_calc_med.pk,
            'materias_fusionadas': [self.mat_calc.pk],
            'fusion_base_asignacion_ids': base_ids_str,
            'grupo': 'T01',
            'profesor': self.prof1.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'lunes',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
            'extra_dia': ['miercoles'],
            'extra_hora_inicio': ['08:00'],
            'extra_hora_fin': ['09:00'],
            'extra_espacio': [str(self.aula1.pk)],
        })
        self.assertEqual(resp_post.status_code, 302)

        # No duplicó bloques ni horas del profesor (siguen siendo exactamente 2 bloques = 3h totales)
        self.assertEqual(Asignacion.objects.filter(profesor=self.prof1, periodo='2027-1').count(), 2)
        asig_b1.refresh_from_db()
        asig_b2.refresh_from_db()
        self.assertIn(mat_calc_med, asig_b1.cursos_fusionados_lista())
        self.assertIn(mat_calc_med, asig_b2.cursos_fusionados_lista())

        # 5. En Horario por Programa ambos programas muestran la fusión con el otro programa
        r_med = self.client.get(reverse('asignaciones:horario_programa_detalle', args=[self.prog_med.pk]) + '?periodo=2027-1')
        self.assertEqual(r_med.status_code, 200)
        self.assertContains(r_med, 'MAT101M2')
        self.assertContains(r_med, 'Curso fusionado con Ingeniería de Sistemas')

        r_isi = self.client.get(reverse('asignaciones:horario_programa_detalle', args=[self.prog_isi.pk]) + '?periodo=2027-1')
        self.assertEqual(r_isi.status_code, 200)
        self.assertContains(r_isi, 'Curso fusionado con Medicina')

    def test_reporte_horarios_por_programa_excel_hoja_por_semestre_y_pdf(self):
        from openpyxl import load_workbook

        # Crear cursos en Semestre 1 y Semestre 2 de Ingeniería de Sistemas + curso fusionado de Medicina (Semestre 1)
        mat_isi_s2 = Materia.objects.create(
            codigo='MAT201', nombre='Cálculo II', programa=self.prog_isi, semestre=2, tipo_malla='Malla 22, 9 semestres'
        )
        mat_med_s1 = Materia.objects.create(
            codigo='MAT101MED', nombre='Cálculo I', programa=self.prog_med, semestre=1, tipo_malla='Malla 22, 9 semestres'
        )
        a1 = Asignacion.objects.create(
            materia=self.mat_calc,  # Semestre 1 ISI
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='G01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
            activa=True,
        )
        a1.materias_fusionadas.add(mat_med_s1)

        Asignacion.objects.create(
            materia=mat_isi_s2,  # Semestre 2 ISI
            profesor=self.prof2,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='G01',
            dia_semana='martes',
            hora_inicio=time(10, 0),
            hora_fin=time(12, 0),
            activa=True,
        )

        # Verificar que incluso el rol Asistente puede ver el panel y descargar Excel/PDF por programa
        self.client.force_login(self.asistente)
        r_panel = self.client.get(reverse('reportes:panel'))
        self.assertEqual(r_panel.status_code, 200)
        self.assertContains(r_panel, 'Horarios por Programa Académico')

        # 1. Excel de Ingeniería de Sistemas -> RESUMEN + Semestre 1 + Semestre 2 (1 hoja por semestre)
        r_xls = self.client.get(reverse('reportes:programa_excel', args=[self.prog_isi.pk]) + '?periodo=2027-1')
        self.assertEqual(r_xls.status_code, 200)
        self.assertTrue(r_xls.content.startswith(b'PK'))
        wb = load_workbook(io.BytesIO(r_xls.content))
        self.assertEqual(wb.sheetnames, ['RESUMEN', 'Semestre 1', 'Semestre 2'])
        ws_s1_text = ' '.join(
            str(cell.value) for row in wb['Semestre 1'].iter_rows() for cell in row if cell.value is not None
        )
        self.assertIn('Curso fusionado con Medicina', ws_s1_text)

        # 2. Excel de Medicina (participa vía fusión en Semestre 1) -> RESUMEN + Semestre 1
        r_xls_med = self.client.get(reverse('reportes:programa_excel', args=[self.prog_med.pk]) + '?periodo=2027-1')
        self.assertEqual(r_xls_med.status_code, 200)
        wb_med = load_workbook(io.BytesIO(r_xls_med.content))
        self.assertEqual(wb_med.sheetnames, ['RESUMEN', 'Semestre 1'])
        ws_med_s1 = ' '.join(
            str(cell.value) for row in wb_med['Semestre 1'].iter_rows() for cell in row if cell.value is not None
        )
        self.assertIn('MAT101MED', ws_med_s1)
        self.assertIn('Curso fusionado con Ingeniería de Sistemas', ws_med_s1)

        # 3. PDF por programa (con múltiples semestres y con programa vacío)
        r_pdf = self.client.get(reverse('reportes:programa_pdf', args=[self.prog_isi.pk]) + '?periodo=2027-1')
        self.assertEqual(r_pdf.status_code, 200)
        self.assertTrue(r_pdf.content.startswith(b'%PDF'))

        r_pdf_vacio = self.client.get(reverse('reportes:programa_pdf', args=[self.prog_isi.pk]) + '?periodo=2099-1')
        self.assertEqual(r_pdf_vacio.status_code, 200)
        self.assertTrue(r_pdf_vacio.content.startswith(b'%PDF'))

    def test_cruce_curso_mismo_curso_diferente_profesor(self):
        self.client.force_login(self.coord_exactas)
        url_crear = reverse('asignaciones:crear')

        # 1. Asignar MAT101 (Grupo G01) a prof1 el lunes 08:00-10:00
        r1 = self.client.post(url_crear, {
            'materia': self.mat_calc.pk,
            'grupo': 'G01',
            'profesor': self.prof1.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'lunes',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
        })
        self.assertEqual(r1.status_code, 302)

        # 2. Intentar asignar el MISMO curso y MISMO grupo (G01) a OTRO profesor (prof2),
        #    incluso en otro día y otro salón -> DEBE bloquear con CRUCE DE CURSO
        r_dup = self.client.post(url_crear, {
            'materia': self.mat_calc.pk,
            'grupo': 'G01',
            'profesor': self.prof2.pk,
            'espacio': self.lab1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'martes',
            'hora_inicio': '10:00',
            'hora_fin': '12:00',
            'activa': True,
        })
        self.assertEqual(r_dup.status_code, 200)
        self.assertContains(r_dup, 'CRUCE DE CURSO')
        self.assertEqual(Asignacion.objects.filter(materia=self.mat_calc, grupo='G01', periodo='2027-1').count(), 1)

        # 3. API en tiempo real detecta CRUCE DE CURSO incluso antes de escribir las horas
        r_api = self.client.get(reverse('asignaciones:verificar_cruce_api'), {
            'materia_id': self.mat_calc.pk,
            'grupo': 'g01',
            'profesor_id': self.prof2.pk,
            'periodo': '2027-1',
        })
        self.assertEqual(r_api.status_code, 200)
        d_api = r_api.json()
        self.assertFalse(d_api['valido'])
        self.assertEqual(len(d_api['cruces_curso']), 1)

        # 4. Asignar otro bloque del MISMO curso y grupo (G01) al MISMO profesor (prof1) -> SÍ permitido
        r_mismo_prof = self.client.post(url_crear, {
            'materia': self.mat_calc.pk,
            'grupo': 'G01',
            'profesor': self.prof1.pk,
            'espacio': self.lab1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'miercoles',
            'hora_inicio': '08:00',
            'hora_fin': '09:00',
            'activa': True,
        })
        self.assertEqual(r_mismo_prof.status_code, 302)

        # 5. Asignar el MISMO curso con OTRO grupo (G02) a prof2 -> SÍ permitido
        r_otro_grupo = self.client.post(url_crear, {
            'materia': self.mat_calc.pk,
            'grupo': 'G02',
            'profesor': self.prof2.pk,
            'espacio': self.lab1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'martes',
            'hora_inicio': '10:00',
            'hora_fin': '12:00',
            'activa': True,
        })
        self.assertEqual(r_otro_grupo.status_code, 302)

        # 6. Si un curso está asignado vía FUSIÓN a prof1 (G01), tampoco permite asignarlo a prof2 (G01)
        asig1 = Asignacion.objects.filter(materia=self.mat_calc, grupo='G01', profesor=self.prof1).first()
        asig1.materias_fusionadas.add(self.mat_bio)
        r_fus_dup = self.client.post(url_crear, {
            'materia': self.mat_bio.pk,
            'grupo': 'G01',
            'profesor': self.prof2.pk,
            'espacio': self.lab1.pk,
            'area_coordinacion': Asignacion.AREA_NATURALES,
            'periodo': '2027-1',
            'dia_semana': 'jueves',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
        })
        self.assertEqual(r_fus_dup.status_code, 200)
        self.assertContains(r_fus_dup, 'CRUCE DE CURSO')

    def test_rol_funciones_adicionales_permisos_y_reportes(self):
        from decimal import Decimal
        from apps.funciones_adicionales.models import FuncionAdicional, ProyeccionAsignacion

        # El rol Funciones Adicionales debe existir automáticamente por la migración
        rol_func, _ = Rol.objects.get_or_create(nombre=Rol.FUNCIONES_ADICIONALES)
        user_func = Usuario.objects.create_user(
            username='func_adic_t', password='password123', email='fa@u.co', rol=rol_func
        )

        # Crear una asignación base de 2h para prof1 en 2027-1
        asig = Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='G01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
            activa=True,
        )

        self.client.force_login(user_func)

        # 1. PERMITIDO: Ver y editar Funciones Adicionales (con validación <= 40h)
        r_fa_list = self.client.get(reverse('funciones_adicionales:lista') + '?periodo=2027-1')
        self.assertEqual(r_fa_list.status_code, 200)
        self.assertContains(r_fa_list, 'Gestionar')

        url_gest = reverse('funciones_adicionales:gestionar_profesor', args=[self.prof1.pk])
        self.assertEqual(self.client.get(url_gest + '?periodo=2027-1').status_code, 200)

        r_save = self.client.post(url_gest, {
            'periodo': '2027-1',
            f'est_{asig.pk}': '28',
            'horas_otras_actividades': '14.00',
            'descripcion_actividad': 'Tutorías e investigación',
        })
        self.assertEqual(r_save.status_code, 302)
        self.assertEqual(
            FuncionAdicional.objects.get(profesor=self.prof1, periodo='2027-1').horas_otras_actividades,
            Decimal('14.00'),
        )
        self.assertEqual(ProyeccionAsignacion.objects.get(asignacion=asig).estudiantes_proyectados, 28)

        # 2. PERMITIDO: Ver horarios por profesor y por programa
        self.assertEqual(self.client.get(reverse('asignaciones:horario_docentes')).status_code, 200)
        self.assertEqual(self.client.get(reverse('asignaciones:horario_docente_detalle', args=[self.prof1.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('asignaciones:horario_programas')).status_code, 200)
        self.assertEqual(self.client.get(reverse('asignaciones:horario_programa_detalle', args=[self.prog_isi.pk])).status_code, 200)

        # 3. PERMITIDO: Panel de reportes y descargas de horarios por programa y por profesor (Excel y PDF)
        self.assertEqual(self.client.get(reverse('reportes:panel')).status_code, 200)
        r_px = self.client.get(reverse('reportes:programa_excel', args=[self.prog_isi.pk]) + '?periodo=2027-1')
        self.assertEqual(r_px.status_code, 200)
        self.assertTrue(r_px.content.startswith(b'PK'))
        r_pp = self.client.get(reverse('reportes:programa_pdf', args=[self.prog_isi.pk]) + '?periodo=2027-1')
        self.assertEqual(r_pp.status_code, 200)
        self.assertTrue(r_pp.content.startswith(b'%PDF'))
        r_dx = self.client.get(reverse('reportes:profesor_excel', args=[self.prof1.pk]) + '?periodo=2027-1')
        self.assertEqual(r_dx.status_code, 200)
        self.assertTrue(r_dx.content.startswith(b'PK'))
        r_dp = self.client.get(reverse('reportes:profesor_pdf', args=[self.prof1.pk]) + '?periodo=2027-1')
        self.assertEqual(r_dp.status_code, 200)
        self.assertTrue(r_dp.content.startswith(b'%PDF'))
        r_all = self.client.get(reverse('reportes:todos_profesores_excel') + '?periodo=2027-1')
        self.assertEqual(r_all.status_code, 200)
        self.assertTrue(r_all.content.startswith(b'PK'))

        # 4. BLOQUEADO: No puede gestionar asignaciones, editar profesores, ni acceder a catálogos/usuarios (sí puede ver disponibilidad de espacios)
        self.assertEqual(self.client.get(reverse('asignaciones:horario_espacios')).status_code, 200)
        bloqueadas = [
            reverse('asignaciones:lista'),
            reverse('asignaciones:crear'),
            reverse('profesores:crear'),
            reverse('profesores:editar', args=[self.prof1.pk]),
            reverse('profesores:eliminar', args=[self.prof1.pk]),
            reverse('materias:lista'),
            reverse('materias:programa_lista'),
            reverse('espacios:espacio_lista'),
            reverse('auth_app:usuario_lista'),
        ]
        for url in bloqueadas:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302, f'Rol Funciones Adicionales NO debería acceder a {url}')

    def test_cursos_transversales_mismo_codigo_diferente_programa_y_malla(self):
        self.client.force_login(self.admin)
        url_mat_crear = reverse('materias:crear')

        # 1. Crear curso transversal 11144 para Ingeniería de Sistemas (Malla 22)
        r1 = self.client.post(url_mat_crear, {
            'codigo': '11144',
            'nombre': 'PENSAMIENTO LOGICO Y MATEMATICO',
            'programa': self.prog_isi.pk,
            'tipo_malla': 'Malla 22, 9 semestres',
            'semestre': 1,
            'creditos': 3,
            'activo': True,
        })
        self.assertEqual(r1.status_code, 302)

        # 2. Crear MISMO código 11144 para Medicina (Malla 14) -> PERMITIDO (diferente programa y malla)
        r2 = self.client.post(url_mat_crear, {
            'codigo': '11144',
            'nombre': 'PENSAMIENTO LOGICO Y MATEMATICO',
            'programa': self.prog_med.pk,
            'tipo_malla': 'Malla 14, 10 semestres',
            'semestre': 1,
            'creditos': 3,
            'activo': True,
        })
        self.assertEqual(r2.status_code, 302)

        # 3. Crear MISMO código 11144 para Ingeniería de Sistemas con OTRA malla (Malla 14) -> PERMITIDO
        r3 = self.client.post(url_mat_crear, {
            'codigo': '11144',
            'nombre': 'PENSAMIENTO LOGICO Y MATEMATICO',
            'programa': self.prog_isi.pk,
            'tipo_malla': 'Malla 14, 10 semestres',
            'semestre': 1,
            'creditos': 3,
            'activo': True,
        })
        self.assertEqual(r3.status_code, 302)
        self.assertEqual(Materia.objects.filter(codigo='11144').count(), 3)

        # 4. Intentar duplicar exactamente (11144 + Medicina + Malla 14) -> BLOQUEADO
        r_dup = self.client.post(url_mat_crear, {
            'codigo': '11144',
            'nombre': 'PENSAMIENTO LOGICO Y MATEMATICO',
            'programa': self.prog_med.pk,
            'tipo_malla': 'Malla 14, 10 semestres',
            'semestre': 1,
            'creditos': 3,
            'activo': True,
        })
        self.assertEqual(r_dup.status_code, 200)
        self.assertContains(r_dup, 'Ya existe el curso con código')
        self.assertEqual(Materia.objects.filter(codigo='11144').count(), 3)

        # 5. Importación masiva desde Excel con el MISMO código 11199 en dos programas diferentes crea ambos registros
        wb = Workbook()
        ws = wb.active
        ws.append(['Nombre del programa', 'Tipo de malla', 'Semestre', 'codigo_curso', 'Curso', 'Creditos'])
        ws.append(['Ingeniería de Sistemas', 'Malla 22, 9 semestres', 1, '11199', 'CATEDRA TRANSVERSAL', 2])
        ws.append(['Medicina', 'Malla 14, 10 semestres', 1, '11199', 'CATEDRA TRANSVERSAL', 2])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        r_imp = self.client.post(reverse('materias:importar'), {
            'archivo_excel': SimpleUploadedFile(
                'transversales.xlsx',
                buf.getvalue(),
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            )
        })
        self.assertEqual(r_imp.status_code, 200)
        self.assertEqual(Materia.objects.filter(codigo='11199').count(), 2)

        # 6. Asignar el curso transversal 11144 en cada programa diferenciando por grupo T01 y T02
        m_isi = Materia.objects.get(codigo='11144', programa=self.prog_isi, tipo_malla='Malla 22, 9 semestres')
        m_med = Materia.objects.get(codigo='11144', programa=self.prog_med, tipo_malla='Malla 14, 10 semestres')

        # El dropdown de Nueva Asignación muestra Programa y Malla para distinguirlos y el grupo por defecto es T01
        r_form = self.client.get(reverse('asignaciones:crear'))
        self.assertContains(r_form, 'value="T01"')
        self.assertEqual(Asignacion._meta.get_field('grupo').default, 'T01')
        self.assertContains(r_form, '11144 - PENSAMIENTO LOGICO Y MATEMATICO — Ingeniería de Sistemas | Malla 22, 9 semestres')
        self.assertContains(r_form, '11144 - PENSAMIENTO LOGICO Y MATEMATICO — Medicina | Malla 14, 10 semestres')

        # Si se envía grupo vacío, guarda por defecto T01
        r_a1 = self.client.post(reverse('asignaciones:crear'), {
            'materia': m_isi.pk,
            'grupo': '',
            'profesor': self.prof1.pk,
            'espacio': self.aula1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'lunes',
            'hora_inicio': '08:00',
            'hora_fin': '10:00',
            'activa': True,
        })
        self.assertEqual(r_a1.status_code, 302)
        self.assertEqual(Asignacion.objects.get(materia=m_isi, periodo='2027-1').grupo, 'T01')

        r_a2 = self.client.post(reverse('asignaciones:crear'), {
            'materia': m_med.pk,
            'grupo': 'T02',
            'profesor': self.prof2.pk,
            'espacio': self.lab1.pk,
            'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1',
            'dia_semana': 'martes',
            'hora_inicio': '10:00',
            'hora_fin': '12:00',
            'activa': True,
        })
        self.assertEqual(r_a2.status_code, 302)

        # Cada programa muestra únicamente su grupo correspondiente en Horario por Programa
        r_h_isi = self.client.get(reverse('asignaciones:horario_programa_detalle', args=[self.prog_isi.pk]) + '?periodo=2027-1')
        self.assertContains(r_h_isi, 'T01')
        self.assertNotContains(r_h_isi, 'Grp T02')

        r_h_med = self.client.get(reverse('asignaciones:horario_programa_detalle', args=[self.prog_med.pk]) + '?periodo=2027-1')
        self.assertContains(r_h_med, 'T02')
        self.assertNotContains(r_h_med, 'Grp T01')

    def test_reporte_franjas_por_semestre_excel_y_vista(self):
        from openpyxl import load_workbook

        # Curso Semestre 1 con 2 bloques en la semana (Lunes y Miércoles) + curso fusionado en Semestre 1
        mat_s1_med = Materia.objects.create(
            codigo='11501', nombre='CÁLCULO I MEDICINA', programa=self.prog_med, semestre=1, tipo_malla='Malla 22, 9 semestres'
        )
        # Curso Semestre 2 (no debe aparecer al filtrar por semestre=1)
        mat_s2 = Materia.objects.create(
            codigo='11502', nombre='CÁLCULO II', programa=self.prog_isi, semestre=2, tipo_malla='Malla 22, 9 semestres'
        )

        a1 = Asignacion.objects.create(
            materia=self.mat_calc,  # Semestre 1 ISI
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
            activa=True,
        )
        a1.materias_fusionadas.add(mat_s1_med)

        a2 = Asignacion.objects.create(
            materia=self.mat_calc,  # Segundo bloque del mismo curso/grupo
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='miercoles',
            hora_inicio=time(8, 0),
            hora_fin=time(9, 0),
            activa=True,
        )
        a2.materias_fusionadas.add(mat_s1_med)

        Asignacion.objects.create(
            materia=mat_s2,  # Semestre 2
            profesor=self.prof2,
            espacio=self.lab1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T02',
            dia_semana='viernes',
            hora_inicio=time(14, 0),
            hora_fin=time(16, 0),
            activa=True,
        )

        self.client.force_login(self.coord_exactas)

        # 1. Vista previa filtrada por Semestre 1 (muestra cursos y sus grupos fusionados)
        r_view = self.client.get(reverse('reportes:franjas_semestre') + '?semestre=1&periodo=2027-1')
        self.assertEqual(r_view.status_code, 200)
        self.assertContains(r_view, self.mat_calc.codigo)
        self.assertContains(r_view, '11501')
        self.assertContains(r_view, 'Lunes 08:00 - 10:00')
        self.assertContains(r_view, 'Miércoles 08:00 - 09:00')
        self.assertContains(r_view, 'Grupos Fusionados')
        self.assertContains(r_view, '11501 - CÁLCULO I MEDICINA (Medicina · Sem. 1 · Grp T01)')
        self.assertNotContains(r_view, '11502')

        # 2. Descarga Excel filtrada por Semestre 1
        r_xls = self.client.get(reverse('reportes:franjas_semestre_excel') + '?semestre=1&periodo=2027-1')
        self.assertEqual(r_xls.status_code, 200)
        self.assertIn('Horarios_Franjas_Semestre_1_2027-1.xlsx', r_xls['Content-Disposition'])

        wb = load_workbook(io.BytesIO(r_xls.content))
        ws = wb['Franjas por Semestre']
        encabezados = [ws.cell(row=6, column=c).value for c in range(1, 6)]
        self.assertEqual(encabezados, ['Código del Curso', 'Nombre del Curso', 'Grupo', 'Horario', 'Grupos Fusionados'])

        filas_xls = {}
        for r_i in range(7, ws.max_row + 1):
            cod = ws.cell(row=r_i, column=1).value
            if cod:
                filas_xls[cod] = (
                    ws.cell(row=r_i, column=2).value,
                    ws.cell(row=r_i, column=3).value,
                    ws.cell(row=r_i, column=4).value,
                    ws.cell(row=r_i, column=5).value,
                )

        # Ambos cursos de Semestre 1 (principal y fusionado) consolidados con sus 2 bloques y su fusión; Semestre 2 excluido
        self.assertIn(self.mat_calc.codigo, filas_xls)
        self.assertIn('11501', filas_xls)
        self.assertNotIn('11502', filas_xls)
        self.assertEqual(filas_xls[self.mat_calc.codigo][1], 'T01')
        self.assertEqual(filas_xls[self.mat_calc.codigo][2], 'Lunes 08:00 - 10:00 | Miércoles 08:00 - 09:00')
        self.assertIn('11501 - CÁLCULO I MEDICINA', filas_xls[self.mat_calc.codigo][3])
        self.assertIn(self.mat_calc.codigo, filas_xls['11501'][3])

        # 3. Filtro solo_fusionados=1 devuelve únicamente los cursos fusionados (excluye mat_s2 no fusionado)
        r_fus = self.client.get(reverse('reportes:franjas_semestre_excel') + '?periodo=2027-1&solo_fusionados=1')
        self.assertEqual(r_fus.status_code, 200)
        wb_fus = load_workbook(io.BytesIO(r_fus.content))
        ws_fus = wb_fus['Franjas por Semestre']
        cods_fus = [ws_fus.cell(row=r_i, column=1).value for r_i in range(7, ws_fus.max_row + 1) if ws_fus.cell(row=r_i, column=1).value]
        self.assertIn(self.mat_calc.codigo, cods_fus)
        self.assertIn('11501', cods_fus)
        self.assertNotIn('11502', cods_fus)

        # 4. Filtro Semestre 2 solo devuelve el curso de Semestre 2 (sin fusión -> '-')
        r_xls2 = self.client.get(reverse('reportes:franjas_semestre_excel') + '?semestre=2&periodo=2027-1')
        self.assertEqual(r_xls2.status_code, 200)
        wb2 = load_workbook(io.BytesIO(r_xls2.content))
        ws2 = wb2['Franjas por Semestre']
        cods_s2 = [ws2.cell(row=r_i, column=1).value for r_i in range(7, ws2.max_row + 1) if ws2.cell(row=r_i, column=1).value]
        self.assertEqual(cods_s2, ['11502'])
        self.assertEqual(ws2.cell(row=7, column=5).value, '-')

    def test_asignar_aula_laboratorio_desde_reporte_con_validacion_cruces_y_permisos(self):
        # Bloque 1 sin salón (Por asignar) y Bloque 2 con aula1 en el mismo horario
        a_sin_salon = Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=self.prof1,
            espacio=None,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
            activa=True,
        )
        Asignacion.objects.create(
            materia=self.mat_bio,
            profesor=self.prof2,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_NATURALES,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
            activa=True,
        )

        # 1. Coordinador ve los selectores en ambos reportes
        self.client.force_login(self.coord_exactas)
        r_sem = self.client.get(reverse('reportes:franjas_semestre') + '?periodo=2027-1')
        self.assertEqual(r_sem.status_code, 200)
        self.assertContains(r_sem, 'select-espacio-reporte')
        self.assertContains(r_sem, f'data-asig-id="{a_sin_salon.pk}"')

        r_pan = self.client.get(reverse('reportes:panel') + '?periodo=2027-1')
        self.assertEqual(r_pan.status_code, 200)
        self.assertContains(r_pan, 'select-espacio-reporte')

        # 2. Intentar asignar aula1 ocupada en ese mismo horario -> 409 CRUCE DE ESPACIO
        r_cruce = self.client.post(reverse('reportes:asignar_espacio', args=[a_sin_salon.pk]), {
            'espacio_id': str(self.aula1.pk),
        })
        self.assertEqual(r_cruce.status_code, 409)
        d_cruce = r_cruce.json()
        self.assertFalse(d_cruce['ok'])
        self.assertIn('CRUCE DE ESPACIO', d_cruce['error'])
        a_sin_salon.refresh_from_db()
        self.assertIsNone(a_sin_salon.espacio)

        # 3. Asignar lab1 disponible -> 200 OK y actualiza BD
        r_ok = self.client.post(reverse('reportes:asignar_espacio', args=[a_sin_salon.pk]), {
            'espacio_id': str(self.lab1.pk),
        })
        self.assertEqual(r_ok.status_code, 200)
        d_ok = r_ok.json()
        self.assertTrue(d_ok['ok'])
        self.assertEqual(d_ok['espacio_id'], str(self.lab1.pk))
        a_sin_salon.refresh_from_db()
        self.assertEqual(a_sin_salon.espacio_id, self.lab1.pk)

        # 4. Dejar nuevamente "Por asignar" (espacio_id vacío) -> 200 OK
        r_clear = self.client.post(reverse('reportes:asignar_espacio', args=[a_sin_salon.pk]), {
            'espacio_id': '',
        })
        self.assertEqual(r_clear.status_code, 200)
        a_sin_salon.refresh_from_db()
        self.assertIsNone(a_sin_salon.espacio)

        # 5. Rol sin permiso de asignación (Asistente) recibe 403 y ve solo lectura
        rol_asist, _ = Rol.objects.get_or_create(nombre=Rol.ASISTENTE, defaults={'descripcion': 'Asistente'})
        u_asist = Usuario.objects.create_user(username='asist_esp', password='Password123!', rol=rol_asist)
        self.client.force_login(u_asist)
        r_forb = self.client.post(reverse('reportes:asignar_espacio', args=[a_sin_salon.pk]), {
            'espacio_id': str(self.lab1.pk),
        })
        self.assertEqual(r_forb.status_code, 403)
        r_sem_asist = self.client.get(reverse('reportes:franjas_semestre') + '?periodo=2027-1')
        self.assertEqual(r_sem_asist.status_code, 200)
        self.assertNotContains(r_sem_asist, 'btn-guardar-espacio')

    def test_reporte_funciones_adicionales_filtro_por_coordinacion(self):
        from openpyxl import load_workbook

        # prof1 tiene curso en Ciencias Exactas; prof2 tiene curso en Ciencias Naturales
        Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
            activa=True,
        )
        Asignacion.objects.create(
            materia=self.mat_bio,
            profesor=self.prof2,
            espacio=self.lab1,
            area_coordinacion=Asignacion.AREA_NATURALES,
            periodo='2027-1',
            grupo='T01',
            dia_semana='martes',
            hora_inicio=time(10, 0),
            hora_fin=time(12, 0),
            activa=True,
        )

        self.client.force_login(self.coord_exactas)

        # Reporte general filtrado por Ciencias Exactas -> incluye prof1 y excluye prof2
        r_ex = self.client.get(reverse('funciones_adicionales:reporte_general') + '?periodo=2027-1&coordinacion=ciencias_exactas')
        self.assertEqual(r_ex.status_code, 200)
        self.assertContains(r_ex, self.prof1.nombres)
        self.assertNotContains(r_ex, self.prof2.nombres)

        # Reporte general filtrado por Ciencias Naturales -> incluye prof2 y excluye prof1
        r_nat = self.client.get(reverse('funciones_adicionales:reporte_general') + '?periodo=2027-1&coordinacion=ciencias_naturales')
        self.assertEqual(r_nat.status_code, 200)
        self.assertContains(r_nat, self.prof2.nombres)
        self.assertNotContains(r_nat, self.prof1.nombres)

        # Excel y PDF filtrados por coordinación incluyen el diseño FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA
        r_xls = self.client.get(reverse('funciones_adicionales:general_excel') + '?periodo=2027-1&coordinacion=ciencias_exactas')
        self.assertEqual(r_xls.status_code, 200)
        self.assertIn('ciencias_exactas.xlsx', r_xls['Content-Disposition'])
        wb = load_workbook(io.BytesIO(r_xls.content))
        ws = wb.active
        self.assertEqual(ws['D1'].value, 'FORMATO PROYECCIÓN DE ASIGNACIÓN ACADÉMICA')
        self.assertEqual(ws['A3'].value, 'PROGRAMA ACADEMICO Y/O DEPENDENCIA:')
        self.assertEqual(ws['C5'].value, 'PROGRAMA (CASILLA PARA CURSOS DE CBSH)')
        self.assertEqual(ws['C5'].fill.start_color.rgb[-6:], 'FFFF00')
        self.assertEqual(ws['M5'].value, 'TOTAL HORAS')
        self.assertEqual(ws['M5'].alignment.textRotation, 90)
        self.assertEqual(ws['O5'].value, 'LINEAMIENTO APLICADO AL PROFESOR')
        texto_hoja = ' '.join(
            str(cell.value) for row in ws.iter_rows() for cell in row if cell.value is not None
        )
        self.assertIn('Coordinación: Ciencias Exactas', texto_hoja)
        self.assertIn(self.prof1.nombres, texto_hoja)
        self.assertNotIn(self.prof2.nombres, texto_hoja)

        r_pdf = self.client.get(reverse('funciones_adicionales:general_pdf') + '?periodo=2027-1&coordinacion=ciencias_exactas')
        self.assertEqual(r_pdf.status_code, 200)
        self.assertIn('ciencias_exactas.pdf', r_pdf['Content-Disposition'])

    def test_dashboard_filtros_detallados_y_api_todos_los_roles(self):
        # Crear asignaciones variadas (diferente coordinación, programa, espacio y día)
        Asignacion.objects.create(
            materia=self.mat_calc,  # ISI Sem 1
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
            activa=True,
        )
        Asignacion.objects.create(
            materia=self.mat_bio,  # Medicina Sem 1
            profesor=self.prof2,
            espacio=None,  # Por asignar
            area_coordinacion=Asignacion.AREA_NATURALES,
            periodo='2027-1',
            grupo='T01',
            dia_semana='miercoles',
            hora_inicio=time(14, 0),
            hora_fin=time(16, 0),
            activa=True,
        )

        # Todos los roles pueden ver el dashboard y consultar su API interactiva
        rol_fa, _ = Rol.objects.get_or_create(nombre=Rol.FUNCIONES_ADICIONALES)
        u_fa = Usuario.objects.create_user(username='fa_dash', password='Password123!', rol=rol_fa)
        for usr in (self.coord_exactas, self.asistente, u_fa):
            self.client.force_login(usr)
            r_html = self.client.get(reverse('dashboard:index') + '?periodo=2027-1')
            self.assertEqual(r_html.status_code, 200)
            self.assertContains(r_html, 'chartProgramas')
            self.assertContains(r_html, 'chartProfesores')
            self.assertContains(r_html, 'chartJornadas')
            r_api = self.client.get(reverse('dashboard:datos_api') + '?periodo=2027-1')
            self.assertEqual(r_api.status_code, 200)
            payload = r_api.json()
            self.assertTrue(payload['ok'])
            self.assertEqual(payload['kpis']['total_asignaciones'], 2)
            self.assertEqual(payload['kpis']['asig_por_asignar'], 1)
            self.assertEqual(payload['kpis']['pct_con_espacio'], 50.0)

        # Filtros detallados: coordinación + tipo_espacio=por_asignar + día
        r_f1 = self.client.get(reverse('dashboard:datos_api') + '?periodo=2027-1&coordinacion=ciencias_exactas')
        d1 = r_f1.json()
        self.assertEqual(d1['kpis']['total_asignaciones'], 1)
        self.assertEqual(d1['kpis']['total_horas_aula'], 2.0)
        self.assertEqual(len(d1['por_programa']), 1)
        self.assertEqual(d1['por_programa'][0]['programa'], self.prog_isi.nombre)

        r_f2 = self.client.get(reverse('dashboard:datos_api') + '?periodo=2027-1&tipo_espacio=por_asignar&dia=miercoles')
        d2 = r_f2.json()
        self.assertEqual(d2['kpis']['total_asignaciones'], 1)
        self.assertEqual(d2['kpis']['asig_por_asignar'], 1)
        self.assertEqual(d2['ultimas_asignaciones'][0]['codigo'], self.mat_bio.codigo)
        self.assertTrue(len(d2['filtros_activos']) >= 3)

    def test_disponibilidad_aulas_y_laboratorios_tiempo_real_y_permisos(self):
        from apps.espacios.models import DisponibilidadEspacio

        rol_lab, _ = Rol.objects.get_or_create(nombre=Rol.LABORATORIOS)
        u_lab = Usuario.objects.create_user(username='coord_lab_disp', password='Password123!', rol=rol_lab)
        rol_fa, _ = Rol.objects.get_or_create(nombre=Rol.FUNCIONES_ADICIONALES)
        u_fa = Usuario.objects.create_user(username='fa_disp', password='Password123!', rol=rol_fa)

        url_disp_lab = reverse('espacios:espacio_disponibilidad', args=[self.lab1.pk])
        url_disp_aula = reverse('espacios:espacio_disponibilidad', args=[self.aula1.pk])

        # 1. Solo Admin y Coordinador de Laboratorios pueden configurar disponibilidad (Exactas y Asistente bloqueados)
        self.client.force_login(self.coord_exactas)
        self.assertEqual(self.client.get(url_disp_lab).status_code, 302)
        self.client.force_login(self.asistente)
        self.assertEqual(self.client.get(url_disp_lab).status_code, 302)

        # 2. Coordinador de Laboratorios configura lab1 disponible SOLO Lunes 08:00-10:00 (2 franjas de 1h)
        self.client.force_login(u_lab)
        self.assertEqual(self.client.get(url_disp_lab).status_code, 200)
        r_cfg = self.client.post(url_disp_lab, {
            'modo_disponibilidad': 'parcial',
            'nota_disponibilidad': 'Solo lunes en la mañana por mantenimiento',
            'franjas': ['lunes|08:00|09:00', 'lunes|09:00|10:00'],
        })
        self.assertEqual(r_cfg.status_code, 302)
        self.lab1.refresh_from_db()
        self.assertTrue(self.lab1.disponible_para_asignacion)
        self.assertTrue(self.lab1.controlar_disponibilidad)
        self.assertEqual(DisponibilidadEspacio.objects.filter(espacio=self.lab1).count(), 2)

        # 3. API en tiempo real: Lunes 08:00-10:00 -> lab1 LIBRE; Lunes 14:00-16:00 -> lab1 NO HABILITADO
        self.client.force_login(self.coord_exactas)
        r_api_ok = self.client.get(reverse('asignaciones:espacios_disponibles_api'), {
            'dia_semana': 'lunes', 'hora_inicio': '08:00', 'hora_fin': '10:00', 'periodo': '2027-1'
        })
        d_ok = {e['id']: e for e in r_api_ok.json()['espacios']}
        self.assertEqual(d_ok[str(self.lab1.pk)]['estado'], 'libre')

        r_api_nh = self.client.get(reverse('asignaciones:espacios_disponibles_api'), {
            'dia_semana': 'lunes', 'hora_inicio': '14:00', 'hora_fin': '16:00', 'periodo': '2027-1'
        })
        d_nh = {e['id']: e for e in r_api_nh.json()['espacios']}
        self.assertEqual(d_nh[str(self.lab1.pk)]['estado'], 'no_habilitado')

        # 4. Intentar asignar lab1 fuera de franja habilitada (Lunes 14:00-16:00) -> BLOQUEADO
        r_chk_nh = self.client.get(reverse('asignaciones:verificar_cruce_api'), {
            'profesor_id': self.prof1.pk, 'espacio_id': self.lab1.pk,
            'dia_semana': 'lunes', 'hora_inicio': '14:00', 'hora_fin': '16:00', 'periodo': '2027-1'
        })
        self.assertFalse(r_chk_nh.json()['valido'])
        self.assertTrue(bool(r_chk_nh.json()['error_disponibilidad_espacio']))

        r_post_nh = self.client.post(reverse('asignaciones:crear'), {
            'materia': self.mat_calc.pk, 'grupo': 'T01', 'profesor': self.prof1.pk,
            'espacio': self.lab1.pk, 'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1', 'dia_semana': 'lunes', 'hora_inicio': '14:00', 'hora_fin': '16:00', 'activa': True,
        })
        self.assertEqual(r_post_nh.status_code, 200)
        self.assertContains(r_post_nh, 'ESPACIO NO DISPONIBLE')

        # 5. Asignar lab1 en franja habilitada (Lunes 08:00-10:00) -> PERMITIDO y cambia en vivo a OCUPADO
        r_post_ok = self.client.post(reverse('asignaciones:crear'), {
            'materia': self.mat_calc.pk, 'grupo': 'T01', 'profesor': self.prof1.pk,
            'espacio': self.lab1.pk, 'area_coordinacion': Asignacion.AREA_EXACTAS,
            'periodo': '2027-1', 'dia_semana': 'lunes', 'hora_inicio': '08:00', 'hora_fin': '10:00', 'activa': True,
        })
        self.assertEqual(r_post_ok.status_code, 302)

        r_api_occ = self.client.get(reverse('asignaciones:espacios_disponibles_api'), {
            'dia_semana': 'lunes', 'hora_inicio': '08:00', 'hora_fin': '10:00', 'periodo': '2027-1'
        })
        d_occ = {e['id']: e for e in r_api_occ.json()['espacios']}
        self.assertEqual(d_occ[str(self.lab1.pk)]['estado'], 'ocupado')

        # 6. Marcar aula1 como NO DISPONIBLE -> bloquea asignación también desde el reporte (409)
        self.client.force_login(u_lab)
        self.client.post(url_disp_aula, {
            'modo_disponibilidad': 'no_disponible',
            'nota_disponibilidad': 'En mantenimiento eléctrico',
        })
        asig_sin_sal = Asignacion.objects.create(
            materia=self.mat_bio, profesor=self.prof2, espacio=None,
            area_coordinacion=Asignacion.AREA_NATURALES, periodo='2027-1',
            grupo='T01', dia_semana='martes', hora_inicio=time(10, 0), hora_fin=time(12, 0), activa=True,
        )
        r_rep_nh = self.client.post(reverse('reportes:asignar_espacio', args=[asig_sin_sal.pk]), {
            'espacio_id': str(self.aula1.pk),
        })
        self.assertEqual(r_rep_nh.status_code, 409)
        self.assertIn('ESPACIO NO DISPONIBLE', r_rep_nh.json()['error'])

        # 7. TODOS los roles pueden ver la disponibilidad en tiempo real (lista con filtro de franja y matriz detalle)
        for usr in (self.coord_exactas, u_lab, self.asistente, u_fa):
            self.client.force_login(usr)
            r_list = self.client.get(
                reverse('asignaciones:horario_espacios') + '?periodo=2027-1&dia=lunes&hora_inicio=08:00&hora_fin=10:00'
            )
            self.assertEqual(r_list.status_code, 200)
            self.assertContains(r_list, 'OCUPADO')
            r_det = self.client.get(reverse('asignaciones:horario_espacio_detalle', args=[self.lab1.pk]) + '?periodo=2027-1')
            self.assertEqual(r_det.status_code, 200)
            self.assertContains(r_det, 'No habilitado')

    def test_periodos_academicos_y_migracion_asignaciones(self):
        from decimal import Decimal
        from apps.auth_app.models import PeriodoAcademico, ConfiguracionSistema
        from apps.funciones_adicionales.models import FuncionAdicional, ProyeccionAsignacion

        # Crear asignación en 2027-1 con curso fusionado, aula, proyección de estudiantes y función adicional
        mat_fus = Materia.objects.create(
            codigo='11901', nombre='CÁLCULO I MED', programa=self.prog_med, semestre=1, tipo_malla='Malla 22, 9 semestres'
        )
        asig_orig = Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
            observaciones='Observación inicial',
            activa=True,
        )
        asig_orig.materias_fusionadas.add(mat_fus)
        ProyeccionAsignacion.objects.create(asignacion=asig_orig, estudiantes_proyectados=38)
        FuncionAdicional.objects.create(
            profesor=self.prof1,
            periodo='2027-1',
            horas_otras_actividades=Decimal('6.00'),
            descripcion_actividad='Comité curricular',
        )

        # 1. Coordinador no tiene permiso para crear periodos ni migrar
        self.client.force_login(self.coord_exactas)
        self.assertEqual(self.client.post(reverse('auth_app:periodo_crear'), {'codigo': '2027-2'}).status_code, 302)
        self.assertFalse(PeriodoAcademico.objects.filter(codigo='2027-2').exists())

        # 2. Administrador crea periodo 2027-2 con fechas y verifica que aparece en todos los módulos
        self.client.force_login(self.admin)
        r_new = self.client.post(reverse('auth_app:periodo_crear'), {
            'codigo': '2027-2',
            'nombre': 'Segundo Semestre 2027',
            'fecha_inicio': '2027-08-02',
            'fecha_fin': '2027-11-30',
        })
        self.assertEqual(r_new.status_code, 302)
        self.assertTrue(PeriodoAcademico.objects.filter(codigo='2027-2').exists())
        self.assertIn('2027-2', PeriodoAcademico.todos_los_periodos())

        # 3. Migrar todas las asignaciones de 2027-1 -> 2027-2 (con fusiones, salones, proyecciones y funciones)
        r_mig = self.client.post(reverse('auth_app:migrar_periodo'), {
            'periodo_origen': '2027-1',
            'periodo_destino': '2027-2',
            'coordinacion': '',
            'copiar_fusionadas': '1',
            'mantener_espacios': '1',
            'copiar_proyecciones': '1',
            'copiar_funciones': '1',
            'activar_destino': '1',
        })
        self.assertEqual(r_mig.status_code, 302)

        # Verificar periodo activo actualizado y origen intacto
        self.assertEqual(ConfiguracionSistema.get_periodo_activo(), '2027-2')
        self.assertEqual(Asignacion.objects.filter(periodo='2027-1').count(), 1)
        asigs_dest = list(Asignacion.objects.filter(periodo='2027-2'))
        self.assertEqual(len(asigs_dest), 1)
        a_dest = asigs_dest[0]
        self.assertEqual(a_dest.profesor_id, self.prof1.pk)
        self.assertEqual(a_dest.espacio_id, self.aula1.pk)
        self.assertIn(mat_fus, a_dest.cursos_fusionados_lista())
        self.assertEqual(ProyeccionAsignacion.objects.get(asignacion=a_dest).estudiantes_proyectados, 38)
        fa_dest = FuncionAdicional.objects.get(profesor=self.prof1, periodo='2027-2')
        self.assertEqual(fa_dest.horas_otras_actividades, Decimal('6.00'))

        # 4. Re-ejecutar sin reemplazar omite duplicados (sigue habiendo exactamente 1 en 2027-2)
        self.client.post(reverse('auth_app:migrar_periodo'), {
            'periodo_origen': '2027-1',
            'periodo_destino': '2027-2',
            'copiar_fusionadas': '1',
            'mantener_espacios': '1',
        })
        self.assertEqual(Asignacion.objects.filter(periodo='2027-2').count(), 1)

        # 5. Migrar a 2028-1 sin mantener espacios -> crea asignación con espacio=None (Por asignar)
        self.client.post(reverse('auth_app:migrar_periodo'), {
            'periodo_origen': '2027-1',
            'periodo_destino': '2028-1',
            'copiar_fusionadas': '1',
        })
        a_2028 = Asignacion.objects.get(periodo='2028-1')
        self.assertIsNone(a_2028.espacio)

        # 6. Eliminar periodo vacío no activo funciona; periodo con asignaciones o activo está protegido
        p_vacio = PeriodoAcademico.objects.create(codigo='2028-2', nombre='Vacío')
        self.client.post(reverse('auth_app:periodo_eliminar', args=[p_vacio.pk]))
        self.assertFalse(PeriodoAcademico.objects.filter(codigo='2028-2').exists())

        p_activo_obj = PeriodoAcademico.objects.get(codigo='2027-2')
        self.client.post(reverse('auth_app:periodo_eliminar', args=[p_activo_obj.pk]))
        self.assertTrue(PeriodoAcademico.objects.filter(codigo='2027-2').exists())

    def test_jarvis_crear_y_descargar_informe_ejecutivo_pdf(self):
        import json
        from decimal import Decimal
        from apps.funciones_adicionales.models import FuncionAdicional, ProyeccionAsignacion

        a1 = Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
            activa=True,
        )
        Asignacion.objects.create(
            materia=self.mat_bio,
            profesor=self.prof2,
            espacio=None,
            area_coordinacion=Asignacion.AREA_NATURALES,
            periodo='2027-1',
            grupo='T01',
            dia_semana='miercoles',
            hora_inicio=time(14, 0),
            hora_fin=time(16, 0),
            activa=True,
        )
        ProyeccionAsignacion.objects.create(asignacion=a1, estudiantes_proyectados=40)
        FuncionAdicional.objects.create(
            profesor=self.prof1,
            periodo='2027-1',
            horas_otras_actividades=Decimal('8.00'),
            descripcion_actividad='Tutorías y comité curricular',
        )

        # 1. JARVIS responde con resumen ejecutivo y botón PDF general
        self.client.force_login(self.coord_exactas)
        r_chat = self.client.post(
            reverse('dashboard:chat_api'),
            data=json.dumps({'pregunta': 'Crea un informe ejecutivo en PDF del periodo 2027-1', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        self.assertEqual(r_chat.status_code, 200)
        data = r_chat.json()['data']
        self.assertIn('Informe Ejecutivo PDF', data['titulo'])
        enlaces_pdf = [e for e in data['enlaces'] if e.get('estilo') == 'pdf']
        self.assertEqual(len(enlaces_pdf), 1)
        pdf_url = enlaces_pdf[0]['url']
        self.assertIn('/dashboard/api/informe-pdf/', pdf_url)
        self.assertIn('periodo=2027-1', pdf_url)

        # 2. Descarga real del PDF institucional -> válido, multipágina y accesible para todos los roles
        for usr in (self.coord_exactas, self.asistente):
            self.client.force_login(usr)
            r_pdf = self.client.get(pdf_url)
            self.assertEqual(r_pdf.status_code, 200)
            self.assertEqual(r_pdf['Content-Type'], 'application/pdf')
            self.assertTrue(r_pdf.content.startswith(b'%PDF'))
            self.assertGreater(len(r_pdf.content), 4000)

        # 3. JARVIS genera informe filtrado por coordinación y por programa
        self.client.force_login(self.coord_exactas)
        r_coord = self.client.post(
            reverse('dashboard:chat_api'),
            data=json.dumps({'pregunta': 'Genera un informe de Ciencias Exactas en PDF', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        url_coord = [e['url'] for e in r_coord.json()['data']['enlaces'] if e.get('estilo') == 'pdf'][0]
        self.assertIn('coordinacion=ciencias_exactas', url_coord)
        r_pdf_c = self.client.get(url_coord)
        self.assertEqual(r_pdf_c.status_code, 200)
        self.assertTrue(r_pdf_c.content.startswith(b'%PDF'))

        r_prog = self.client.post(
            reverse('dashboard:chat_api'),
            data=json.dumps({'pregunta': 'Elabora un informe de Medicina', 'periodo': '2027-1'}),
            content_type='application/json',
        )
        url_prog = [e['url'] for e in r_prog.json()['data']['enlaces'] if e.get('estilo') == 'pdf'][0]
        self.assertIn(f'programa={self.prog_med.pk}', url_prog)
        self.assertTrue(self.client.get(url_prog).content.startswith(b'%PDF'))

    def test_jarvis_historial_max_tres_consultas_y_nueva_conversacion(self):
        import json

        # prof1 (Exactas) tiene clase el lunes 08:00-10:00; prof2 (Naturales) tiene clase el martes 08:00-10:00
        Asignacion.objects.create(
            materia=self.mat_calc,
            profesor=self.prof1,
            espacio=self.aula1,
            area_coordinacion=Asignacion.AREA_EXACTAS,
            periodo='2027-1',
            grupo='T01',
            dia_semana='lunes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
            activa=True,
        )
        Asignacion.objects.create(
            materia=self.mat_bio,
            profesor=self.prof2,
            espacio=self.lab1,
            area_coordinacion=Asignacion.AREA_NATURALES,
            periodo='2027-1',
            grupo='T01',
            dia_semana='martes',
            hora_inicio=time(8, 0),
            hora_fin=time(10, 0),
            activa=True,
        )

        self.client.force_login(self.admin)
        chat_url = reverse('dashboard:chat_api')
        hist_url = reverse('dashboard:chat_historial')
        nueva_url = reverse('dashboard:chat_nueva')

        # 0. Verificar controles de UI presentes en la página
        r_dash = self.client.get(reverse('dashboard:index'))
        self.assertEqual(r_dash.status_code, 200)
        self.assertContains(r_dash, 'Nueva conversación')
        self.assertContains(r_dash, 'Hilo: 0/3 consultas')

        # 1. Hilo de disponibilidad de profesores (4 consultas consecutivas -> máximo 3 en historial)
        r1 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': '¿A qué profesores se les puede asignar un curso el lunes de 8 a 10?', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertEqual(r1['historial_count'], 1)
        self.assertEqual(r1['max_historial'], 3)
        noms1 = [f[0]['texto'] for f in r1['data']['filas']]
        self.assertNotIn(self.prof1.nombres, noms1)
        self.assertIn(self.prof2.nombres, noms1)

        # Turno 2: "¿Y el martes?" -> hereda 08:00-10:00 y disponibilidad, ahora prof1 libre y prof2 ocupado
        r2 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': '¿Y el martes?', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertEqual(r2['historial_count'], 2)
        self.assertTrue(r2['data'].get('contexto_usado'))
        self.assertIn('Profesores Disponibles', r2['data']['titulo'])
        self.assertIn('Martes 08:00 - 10:00', r2['data']['respuesta'])
        noms2 = [f[0]['texto'] for f in r2['data']['filas']]
        self.assertIn(self.prof1.nombres, noms2)
        self.assertNotIn(self.prof2.nombres, noms2)

        # Turno 3: "Solo de Ciencias Exactas" -> mantiene Martes 08:00-10:00 y filtra área Exactas
        r3 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Solo de Ciencias Exactas', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertEqual(r3['historial_count'], 3)
        self.assertIn('CIENCIAS EXACTAS', r3['data']['respuesta'].upper())
        self.assertIn('Martes 08:00 - 10:00', r3['data']['respuesta'])

        # Turno 4: "Y con menos de 20 horas" -> sigue en el hilo y el historial se mantiene en máximo 3
        r4 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Y con menos de 20 horas', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertEqual(r4['historial_count'], 3)
        self.assertIn('Profesores Disponibles', r4['data']['titulo'])
        self.assertIn(self.prof1.nombres, [f[0]['texto'] for f in r4['data']['filas']])

        # Verificar GET /dashboard/api/chat/historial/ -> exactamente 3 consultas (turnos 2, 3 y 4)
        r_hist = self.client.get(hist_url).json()
        self.assertTrue(r_hist['ok'])
        self.assertEqual(r_hist['historial_count'], 3)
        self.assertEqual(len(r_hist['historial']), 3)
        self.assertEqual(
            [h['pregunta'] for h in r_hist['historial']],
            ['¿Y el martes?', 'Solo de Ciencias Exactas', 'Y con menos de 20 horas'],
        )

        # 2. Botón "Nueva conversación" borra el historial completamente
        r_reset = self.client.post(nueva_url, data=json.dumps({}), content_type='application/json').json()
        self.assertTrue(r_reset['ok'])
        self.assertTrue(r_reset['reset'])
        self.assertEqual(r_reset['historial_count'], 0)
        self.assertEqual(self.client.get(hist_url).json()['historial_count'], 0)

        # 3. Hilo cruzado de Programa -> Horarios -> Informe PDF de ese programa
        r_p1 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Cursos de Medicina', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertIn('Cursos de Medicina', r_p1['data']['titulo'])

        r_p2 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': '¿Y sus horarios?', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertIn('Horarios Programados', r_p2['data']['titulo'])
        self.assertIn('Medicina', r_p2['data']['respuesta'])
        self.assertIn('Medicina', r_p2['data'].get('contexto_usado', ''))

        r_p3 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Crea un informe en PDF de ese programa', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertIn('Informe Ejecutivo PDF', r_p3['data']['titulo'])
        pdf_urls = [e['url'] for e in r_p3['data']['enlaces'] if e.get('estilo') == 'pdf']
        self.assertEqual(len(pdf_urls), 1)
        self.assertIn(f'programa={self.prog_med.pk}', pdf_urls[0])

        # 4. Comando por texto/voz "Nueva conversación" también reinicia el hilo
        r_cmd = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Nueva conversación', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertTrue(r_cmd['ok'])
        self.assertTrue(r_cmd['reset'])
        self.assertEqual(r_cmd['historial_count'], 0)

        # 5. Hilo sobre un profesor específico -> seguimiento de disponibilidad
        r_doc1 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': f'Horario de {self.prof1.nombres}', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertIn(self.prof1.nombres, r_doc1['data']['titulo'])

        r_doc2 = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': '¿Está disponible el viernes de 10 a 12?', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertIn(self.prof1.nombres, r_doc2['data']['titulo'])
        self.assertIn('SÍ está disponible el Viernes', r_doc2['data']['respuesta'])
        self.assertIn(self.prof1.nombres, r_doc2['data'].get('contexto_usado', ''))

    def test_manual_usuario_por_rol_pdf_jarvis_y_preguntas_guia(self):
        import json
        from apps.dashboard.manual_pdf import ROLES_MANUAL_ORDEN

        manual_url = reverse('dashboard:manual_pdf')
        chat_url = reverse('dashboard:chat_api')

        # 1. Todos los roles pueden ver el botón visible de Manual de Usuario en topbar/sidebar y descargar su PDF
        self.client.force_login(self.asistente)
        r_dash = self.client.get(reverse('dashboard:index'))
        self.assertEqual(r_dash.status_code, 200)
        self.assertContains(r_dash, 'Manual de Usuario')
        self.assertContains(r_dash, 'Manual de Usuario (PDF)')

        r_rep = self.client.get(reverse('reportes:panel'))
        self.assertEqual(r_rep.status_code, 200)
        self.assertContains(r_rep, 'Manual de Usuario PDF')

        # Sin parámetro rol -> genera el manual del rol actual (asistente)
        r_auto = self.client.get(manual_url)
        self.assertEqual(r_auto.status_code, 200)
        self.assertEqual(r_auto['Content-Type'], 'application/pdf')
        self.assertIn('Manual_Usuario_CBSH_asistente.pdf', r_auto['Content-Disposition'])
        self.assertTrue(r_auto.content.startswith(b'%PDF'))
        self.assertGreater(len(r_auto.content), 4000)

        # 2. Descarga válida para CADA uno de los 6 roles seleccionables (incluyendo capturas embebidas)
        from django.conf import settings
        from apps.dashboard.manual_pdf import CATALOGO_ILUSTRACIONES
        for spec in CATALOGO_ILUSTRACIONES.values():
            self.assertTrue(
                (settings.BASE_DIR / 'static' / 'img' / 'manual' / spec['archivo']).exists(),
                f"Falta imagen ilustrativa del manual: {spec['archivo']}",
            )
        for rol_cod, _rol_nom in ROLES_MANUAL_ORDEN:
            r_rol = self.client.get(f'{manual_url}?rol={rol_cod}')
            self.assertEqual(r_rol.status_code, 200)
            self.assertEqual(r_rol['Content-Type'], 'application/pdf')
            self.assertIn(f'Manual_Usuario_CBSH_{rol_cod}.pdf', r_rol['Content-Disposition'])
            self.assertTrue(r_rol.content.startswith(b'%PDF'))
            self.assertIn(b'/Subtype /Image', r_rol.content)
            self.assertGreater(len(r_rol.content), 80000)

        # 3. JARVIS descarga el manual del rol actual y responde preguntas guía para otros roles
        r_j_man = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': 'Manual de usuario en PDF', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertIn('Manual de Usuario PDF — Rol Asistente', r_j_man['data']['titulo'])
        enlaces_pdf = [e for e in r_j_man['data']['enlaces'] if e.get('estilo') == 'pdf']
        self.assertEqual(len(enlaces_pdf), 1)
        self.assertIn('rol=asistente', enlaces_pdf[0]['url'])
        self.assertTrue(r_j_man['data'].get('pregunta_guia'))
        self.assertGreaterEqual(len(r_j_man['data'].get('preguntas_sugeridas', [])), 3)

        # Seguimiento en el mismo hilo: "¿Y el de Laboratorios?"
        r_j_lab = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': '¿Y el de Laboratorios?', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertIn('Manual de Usuario PDF — Rol Laboratorios', r_j_lab['data']['titulo'])
        self.assertIn('rol=laboratorios', r_j_lab['data']['enlaces'][0]['url'])

        # 4. JARVIS formula preguntas aclaratorias (pregunta_guia + preguntas_sugeridas) para hacer más exactas las respuestas
        self.client.post(reverse('dashboard:chat_nueva'), data=json.dumps({}), content_type='application/json')
        r_amb = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': '¿Qué profesores están disponibles?', 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertIn('Profesores Disponibles', r_amb['data']['titulo'])
        self.assertIn('día', r_amb['data'].get('pregunta_guia', '').lower())
        sugs = r_amb['data'].get('preguntas_sugeridas', [])
        self.assertGreaterEqual(len(sugs), 2)

        # Al responder usando la primera pregunta sugerida de JARVIS, la búsqueda se afina en el mismo hilo
        r_afinado = self.client.post(
            chat_url,
            data=json.dumps({'pregunta': sugs[0], 'periodo': '2027-1'}),
            content_type='application/json',
        ).json()
        self.assertIn('Profesores Disponibles', r_afinado['data']['titulo'])
        self.assertTrue(r_afinado['data'].get('contexto_usado'))
        self.assertIn('Lunes 08:00 - 10:00', r_afinado['data']['respuesta'])








