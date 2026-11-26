"""Marca de contraseña temporal: al iniciar sesión se pide cambiarla."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0013_fecha_limite_examen"),
    ]

    operations = [
        migrations.AddField(
            model_name="usuario",
            name="debe_cambiar_password",
            field=models.BooleanField(default=False),
        ),
    ]
