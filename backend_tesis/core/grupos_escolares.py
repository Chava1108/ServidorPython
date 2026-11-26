"""
Grupo escolar del alumno (semestre + letra, p. ej. 3°A) y destinatarios de los exámenes.

Un examen sin destinatarios es visible para todos los alumnos; con destinatarios, solo para
los alumnos cuyo semestre y grupo escolar coinciden con alguno de ellos.
"""
import re

from django.db.models import Count, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import Examen, ExamenGrupo, IntentoExamen, Usuario

PATRON_GRUPO = re.compile(r'^[A-Z0-9]{1,3}$')


def normalizar_grupo(texto):
    """'a ' -> 'A'. Lanza ValueError si no es una letra o clave corta (A, B, 1, 3B…)."""
    grupo = str(texto or '').strip().upper()
    if not PATRON_GRUPO.match(grupo):
        raise ValueError("El grupo debe ser una letra o clave de hasta 3 caracteres (por ejemplo: A).")
    return grupo


def normalizar_semestre(valor):
    try:
        semestre = int(valor)
    except (TypeError, ValueError):
        raise ValueError("El semestre debe ser un número del 1 al 12.")
    if not 1 <= semestre <= 12:
        raise ValueError("El semestre debe ser un número del 1 al 12.")
    return semestre


def leer_destinatarios(lista):
    """[{semestre, grupo_escolar}, …] -> [(semestre, grupo), …] sin repetidos. Lanza ValueError."""
    if lista in (None, ''):
        return []
    if not isinstance(lista, list):
        raise ValueError("Los destinatarios deben ser una lista de {semestre, grupo_escolar}.")
    pares = []
    for d in lista:
        if not isinstance(d, dict):
            raise ValueError("Cada destinatario debe tener semestre y grupo_escolar.")
        par = (normalizar_semestre(d.get('semestre')), normalizar_grupo(d.get('grupo_escolar')))
        if par not in pares:
            pares.append(par)
    return pares


def guardar_destinatarios(examen, pares):
    """Reemplaza los destinatarios del examen. Lista vacía = examen para todos."""
    examen.destinatarios.all().delete()
    ExamenGrupo.objects.bulk_create(
        [ExamenGrupo(examen=examen, semestre=s, grupo_escolar=g) for s, g in pares])


def destinatarios_de(examen):
    return [{"semestre": d.semestre, "grupo_escolar": d.grupo_escolar}
            for d in examen.destinatarios.order_by('semestre', 'grupo_escolar')]


def filtro_examenes_para(usuario):
    """Q para Examen.objects.filter(): exámenes sin destinatarios o dirigidos al grupo del alumno."""
    sin_destinatarios = Q(destinatarios__isnull=True)
    if not usuario.semestre or not usuario.grupo_escolar:
        return sin_destinatarios
    return sin_destinatarios | Q(destinatarios__semestre=usuario.semestre,
                                 destinatarios__grupo_escolar=usuario.grupo_escolar.upper())


def grupos_existentes():
    """Semestre-grupo que tienen alumnos registrados, con cuántos alumnos hay en cada uno."""
    filas = (Usuario.objects.filter(is_admin=False, semestre__isnull=False).exclude(grupo_escolar='')
             .values('semestre', 'grupo_escolar').annotate(alumnos=Count('id'))
             .order_by('semestre', 'grupo_escolar'))
    return list(filas)


# ---------------------------------------------------------------------------
# Fechas del examen y exámenes pendientes
# ---------------------------------------------------------------------------
def leer_fecha(valor):
    """'2026-11-20T23:59' o ISO con zona -> datetime con zona (hora de México si viene sin zona).
    None o '' -> None. Lanza ValueError si el texto no es una fecha."""
    if valor in (None, ''):
        return None
    fecha = parse_datetime(str(valor))
    if fecha is None:
        raise ValueError("La fecha no tiene un formato válido.")
    return timezone.make_aware(fecha) if timezone.is_naive(fecha) else fecha


def validar_fechas(disponible, limite):
    if limite is not None and disponible is not None and limite <= disponible:
        raise ValueError("La fecha límite debe ser posterior a la fecha en que se abre el examen.")


def examenes_pendientes(usuario):
    """
    Exámenes que el alumno debe contestar ahora: activos, ya abiertos, sin pasar su fecha límite,
    dirigidos a su grupo (o a todos) y sin un intento completado.
    """
    ahora = timezone.now()
    completados = IntentoExamen.objects.filter(estudiante=usuario, completado=True).values_list('examen_id', flat=True)
    return (Examen.objects.filter(filtro_examenes_para(usuario), activo=True, fecha_disponible__lte=ahora)
            .filter(Q(fecha_limite__isnull=True) | Q(fecha_limite__gte=ahora))
            .exclude(id__in=completados).distinct().order_by('fecha_limite', '-fecha_disponible'))
