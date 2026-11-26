"""Fecha límite del examen: después de ella ya no se puede iniciar. Los exámenes existentes quedan sin límite."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0012_instrucciones_codigo_preguntas"),
    ]

    operations = [
        migrations.AddField(
            model_name="examen",
            name="fecha_limite",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
