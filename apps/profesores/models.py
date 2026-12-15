"""Modelo del módulo de Profesores."""
import re
from django.db import models


class Profesor(models.Model):
    """Docente disponible para asignación académica."""
    TIPO_DOC_CC = 'CC'
    TIPO_DOC_CE = 'CE'
    TIPO_DOCUMENTO_CHOICES = [
        (TIPO_DOC_CC, 'C.C'),
        (TIPO_DOC_CE, 'C.E'),
    ]

    VINC_TC_PLANTA = 'tc_planta'
    VINC_TC = 'tc'
    VINC_MT_PLANTA = 'mt_planta'
    VINC_MT = 'mt'
    VINC_CATEDRA = 'catedra'
    TIPO_VINCULACION_CHOICES = [
        (VINC_TC_PLANTA, 'TC Planta'),
        (VINC_TC, 'TC'),
        (VINC_MT_PLANTA, 'MT Planta'),
        (VINC_MT, 'MT'),
        (VINC_CATEDRA, 'Cátedra'),
    ]

    FORM_ESPECIALISTA = 'especialista'
    FORM_MAGISTER = 'magister'
    FORM_DOCTOR = 'doctor'
    FORM_ENFERMERO = 'enfermero_profesional'
    NIVEL_FORMACION_CHOICES = [
        (FORM_ESPECIALISTA, 'Especialista'),
        (FORM_MAGISTER, 'Magíster'),
        (FORM_DOCTOR, 'Doctor(a)'),
        (FORM_ENFERMERO, 'Enfermero(a) profesional'),
    ]

    CAT_JUNIOR = 'junior'
    CAT_SENIOR = 'senior'
    CAT_ASOCIADO = 'asociado'
    CAT_EMERITO = 'emerito'
    CAT_NO_CATEGORIZADO = 'no_categorizado'
    CATEGORIA_894_833_CHOICES = [
        (CAT_JUNIOR, 'Junior'),
        (CAT_SENIOR, 'Senior'),
        (CAT_ASOCIADO, 'Asociado'),
        (CAT_EMERITO, 'Emérito'),
        (CAT_NO_CATEGORIZADO, 'No categorizado'),
    ]

    AREA_CIENCIAS_EXACTAS = 'area_ciencias_exactas'
    AREA_CIENCIAS_NATURALES = 'area_ciencias_naturales'
    AREA_LENGUAJE = 'area_lenguaje_procesos_comunicativos'
    AREA_FORMACION_PERSONAL = 'area_formacion_personal_valores'
    AREA_HUMANIDADES = 'area_humanidades_ciencias_sociales'
    AREA_NTIC = 'area_ntic'
    AREA_CHOICES = [
        (AREA_CIENCIAS_EXACTAS, 'ÁREA CIENCIAS EXACTAS'),
        (AREA_CIENCIAS_NATURALES, 'ÁREA CIENCIAS NATURALES'),
        (AREA_LENGUAJE, 'ÁREA DE LENGUAJE Y PROCESOS COMUNICATIVOS'),
        (AREA_FORMACION_PERSONAL, 'ÁREA DE FORMACIÓN PERSONAL VALORES Y AUTODESARROLLO'),
        (AREA_HUMANIDADES, 'ÁREA DE HUMANIDADES Y CIENCIAS SOCIALES'),
        (AREA_NTIC, 'ÁREA NTIC'),
    ]

    nombres = models.CharField(max_length=200, verbose_name='Nombres y apellidos')
    tipo_documento = models.CharField(
        max_length=5, choices=TIPO_DOCUMENTO_CHOICES, default=TIPO_DOC_CC,
        verbose_name='Tipo de documento'
    )
    identificacion = models.CharField(max_length=20, unique=True, verbose_name='Número de documento')
    area = models.CharField(
        max_length=60, choices=AREA_CHOICES, default=AREA_CIENCIAS_EXACTAS,
        verbose_name='Área'
    )
    tipo_vinculacion = models.CharField(
        max_length=20, choices=TIPO_VINCULACION_CHOICES, default=VINC_TC,
        verbose_name='Tipo de vinculación'
    )
    nivel_formacion = models.CharField(
        max_length=30, choices=NIVEL_FORMACION_CHOICES, default=FORM_MAGISTER,
        verbose_name='Nivel de formación'
    )
    categoria_894_833 = models.CharField(
        max_length=25, choices=CATEGORIA_894_833_CHOICES, default=CAT_NO_CATEGORIZADO,
        verbose_name='Categoría 894-833'
    )
    telefono = models.CharField(max_length=20, blank=True, verbose_name='Teléfono')
    correo = models.EmailField(blank=True, verbose_name='Correo electrónico')
    especialidad = models.CharField(
        max_length=150, blank=True,
        verbose_name='Especialidad / Perfil'
    )
    fecha_cumpleanos = models.DateField(
        null=True, blank=True,
        verbose_name='Fecha de cumpleaños'
    )
    es_por_contratar = models.BooleanField(
        default=False,
        verbose_name='Por contratar (provisional)',
        help_text='Marque si es un profesor provisional (ej. PROFESOR NUEVO_1) mientras se contrata el docente real.'
    )
    activo = models.BooleanField(default=True, verbose_name='Activo')

    class Meta:
        db_table = 'profesores'
        verbose_name = 'Profesor'
        verbose_name_plural = 'Profesores'
        ordering = ['nombres']

    def __str__(self):
        return self.nombres

    @property
    def documento_completo(self):
        return f"{self.get_tipo_documento_display()} {self.identificacion}"

    @classmethod
    def siguiente_numero_nuevo(cls):
        """Retorna el siguiente consecutivo disponible para PROFESOR NUEVO_1, PROFESOR NUEVO_2, etc."""
        max_n = 0
        pat_nom = re.compile(r'^(?:PROFESOR\s+)?NUEVO[_\s-]*(\d+)$', re.IGNORECASE)
        pat_id = re.compile(r'^NUEVO-(\d+)$', re.IGNORECASE)
        for nom, ident in cls.objects.values_list('nombres', 'identificacion'):
            m1 = pat_nom.match((nom or '').strip())
            if m1:
                max_n = max(max_n, int(m1.group(1)))
            m2 = pat_id.match((ident or '').strip())
            if m2:
                max_n = max(max_n, int(m2.group(1)))
        return max_n + 1

    @classmethod
    def crear_profesor_nuevo(cls, area=None, tipo_vinculacion=None, especialidad=''):
        """Crea un profesor provisional consecutivo (PROFESOR NUEVO_1, PROFESOR NUEVO_2, ...)."""
        num = cls.siguiente_numero_nuevo()
        ident = f"NUEVO-{num:03d}"
        while cls.objects.filter(identificacion=ident).exists():
            num += 1
            ident = f"NUEVO-{num:03d}"
        return cls.objects.create(
            nombres=f"PROFESOR NUEVO_{num}",
            tipo_documento=cls.TIPO_DOC_CC,
            identificacion=ident,
            area=area or cls.AREA_CIENCIAS_EXACTAS,
            tipo_vinculacion=tipo_vinculacion or cls.VINC_TC,
            nivel_formacion=cls.FORM_MAGISTER,
            categoria_894_833=cls.CAT_NO_CATEGORIZADO,
            especialidad=(especialidad or 'Por contratar').strip(),
            es_por_contratar=True,
            activo=True,
        )
