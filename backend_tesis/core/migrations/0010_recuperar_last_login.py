"""
Recupera tc_usuarios.last_login a partir de la bitácora.

Hasta octubre de 2026 el inicio de sesión por token no actualizaba last_login (Django solo lo hace
dentro de django.contrib.auth.login), por lo que todos los usuarios aparecían con «Nunca».
Se toma la fecha del último evento 'inició_sesión' de cada usuario en tb_log_actividad.
Solo se llenan los usuarios que no tienen last_login, para no pisar valores reales.
"""
from django.db import migrations
from django.db.models import Max


def recuperar(apps, schema_editor):
    Usuario = apps.get_model("core", "Usuario")
    LogActividad = apps.get_model("core", "LogActividad")
    ultimos = (LogActividad.objects.filter(accion="inició_sesión")
               .values("usuario").annotate(ultimo=Max("fecha")))
    por_usuario = {fila["usuario"]: fila["ultimo"] for fila in ultimos}
    for u in Usuario.objects.filter(last_login__isnull=True):
        fecha = por_usuario.get(str(u.id))
        if fecha:
            Usuario.objects.filter(pk=u.pk).update(last_login=fecha)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0009_rutas_relativas"),
    ]

    operations = [
        migrations.RunPython(recuperar, migrations.RunPython.noop),
    ]
