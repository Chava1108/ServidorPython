"""
Grupo escolar del alumno y destinatarios de cada examen.

- tc_usuarios.grupo_escolar: letra del grupo (A, B, C…); con el semestre identifica el salón (3°A).
- tr_examenes_grupos: semestre-grupo a los que va dirigido un examen. Un examen sin filas
  sigue visible para todos, así que los exámenes existentes no cambian de comportamiento.

En la base de producción tc_examenes.id_examen es INT (viene de la base original), aunque el
modelo lo declara BigAutoField. MySQL exige que la llave foránea tenga el mismo tipo, así que la
tabla se crea con SQL usando el tipo real de la columna referenciada.
"""
import django.db.models.deletion
from django.db import migrations, models


def crear_tabla(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "SELECT COLUMN_TYPE FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tc_examenes' AND COLUMN_NAME = 'id_examen'")
        tipo = cursor.fetchone()[0]          # p. ej. 'int' o 'bigint'
    schema_editor.execute(f"""
        CREATE TABLE tr_examenes_grupos (
            id_examen_grupo BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
            id_examen {tipo} NOT NULL,
            semestre INT UNSIGNED NOT NULL,
            grupo_escolar VARCHAR(10) NOT NULL,
            UNIQUE KEY uq_examenes_grupos (id_examen, semestre, grupo_escolar),
            CONSTRAINT fk_examenes_grupos_examen FOREIGN KEY (id_examen)
                REFERENCES tc_examenes (id_examen) ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def borrar_tabla(apps, schema_editor):
    schema_editor.execute("DROP TABLE IF EXISTS tr_examenes_grupos")


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0010_recuperar_last_login"),
    ]

    operations = [
        migrations.AddField(
            model_name="usuario",
            name="grupo_escolar",
            field=models.CharField(blank=True, default="", max_length=10),
        ),
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunPython(crear_tabla, borrar_tabla)],
            state_operations=[
                migrations.CreateModel(
                    name="ExamenGrupo",
                    fields=[
                        ("id", models.BigAutoField(db_column="id_examen_grupo", primary_key=True, serialize=False)),
                        ("semestre", models.PositiveIntegerField()),
                        ("grupo_escolar", models.CharField(max_length=10)),
                        ("examen", models.ForeignKey(db_column="id_examen",
                                                     on_delete=django.db.models.deletion.CASCADE,
                                                     related_name="destinatarios", to="core.examen")),
                    ],
                    options={
                        "db_table": "tr_examenes_grupos",
                        "managed": True,
                        "unique_together": {("examen", "semestre", "grupo_escolar")},
                    },
                ),
            ],
        ),
    ]
