"""
Instrucciones del examen (visibles todo el tiempo para el alumno) y código opcional en cada pregunta.
Los exámenes existentes quedan sin instrucciones y sus preguntas sin código.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0011_grupo_escolar_destinatarios"),
    ]

    operations = [
        migrations.AddField(
            model_name="examen",
            name="instrucciones",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="pregunta",
            name="codigo",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="pregunta",
            name="lenguaje_codigo",
            field=models.CharField(blank=True, default="", max_length=10),
        ),
    ]
