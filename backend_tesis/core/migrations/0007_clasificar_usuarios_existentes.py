"""
Clasifica a los usuarios que ya existían antes de los grupos del estudio:
- 'sinteticos': los generados por simular_estudiantes.py (tienen verbos que solo usó el simulador).
- 'pruebas': el resto de los estudiantes, que probaron la plataforma antes de noviembre de 2026.
Los administradores no se modifican. Los usuarios nuevos quedan 'sin_asignar' hasta que el
administrador los asigne a 'experimental' o 'control'.
"""
from django.db import migrations

VERBOS_SIMULADOR = ("compiló_proyecto", "editó_código", "MOSTRAR_DIAGRAMA", "OCULTAR_DIAGRAMA")


def clasificar(apps, schema_editor):
    Usuario = apps.get_model("core", "Usuario")
    LogActividad = apps.get_model("core", "LogActividad")
    sinteticos = {
        int(u) for u in LogActividad.objects.filter(accion__in=VERBOS_SIMULADOR)
        .values_list("usuario", flat=True).distinct() if str(u).isdigit()
    }
    estudiantes = Usuario.objects.filter(is_admin=False, grupo="sin_asignar")
    estudiantes.filter(id__in=sinteticos).update(grupo="sinteticos")
    estudiantes.exclude(id__in=sinteticos).update(grupo="pruebas")


def revertir(apps, schema_editor):
    Usuario = apps.get_model("core", "Usuario")
    Usuario.objects.filter(grupo__in=("sinteticos", "pruebas")).update(grupo="sin_asignar")


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_grupo_usuario_tipo_examen"),
    ]

    operations = [
        migrations.RunPython(clasificar, revertir),
    ]
