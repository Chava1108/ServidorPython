"""
Estándar de nombres en MySQL (octubre de 2026).

- Catálogos  tc_<plural>, relaciones tr_<plural>, bitácoras tb_<nombre>.
- Llave primaria id_<entidad>; cada llave foránea se llama igual que la primaria a la que apunta.
- Se eliminan las vistas getatributos, getfunciones, herencia1 y herenciaf: el código ya no las
  usa (los atributos, métodos y herencia se leen de los archivos fuente) y apuntaban a las tablas
  con sus nombres anteriores.

El renombrado se hace con SQL explícito (RENAME TABLE / RENAME COLUMN): conserva datos, índices
y llaves foráneas, y cubre también las tablas que Django no administra (managed=False).
Las operaciones de estado solo informan a Django de los nombres nuevos.
"""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

# (tabla anterior, tabla nueva, [(columna anterior, columna nueva), ...])
RENOMBRES = [
    ("usuario", "tc_usuarios", [("id", "id_usuario")]),
    ("proyecto", "tc_proyectos", [("id", "id_proyecto"), ("id_usr", "id_usuario")]),
    ("clase", "tc_clases", [("id", "id_clase")]),
    ("atributos", "tc_atributos", [("id", "id_atributo")]),
    ("funciones", "tc_funciones", [("id", "id_funcion")]),
    ("herencia", "tr_herencias", [("id", "id_herencia"), ("id_clasePadre", "id_clase_padre"),
                                  ("id_claseHijo", "id_clase_hija")]),
    ("examen", "tc_examenes", [("id", "id_examen"), ("creado_por", "id_usuario")]),
    ("pregunta", "tc_preguntas", [("id", "id_pregunta")]),
    ("opcion", "tc_opciones", [("id", "id_opcion")]),
    ("intento_examen", "tr_intentos_examen", [("id", "id_intento"), ("id_estudiante", "id_usuario")]),
    ("respuesta_estudiante", "tr_respuestas", [("id", "id_respuesta"), ("id_opcion_elegida", "id_opcion")]),
    ("log_actividad", "tb_log_actividad", [("id", "id_log"), ("usuario", "id_usuario")]),
]
VISTAS = ["herenciaf", "herencia1", "getatributos", "getfunciones"]


def _sql_adelante():
    sql = [f"DROP VIEW IF EXISTS `{v}`" for v in VISTAS]
    sql.append("RENAME TABLE " + ", ".join(f"`{a}` TO `{n}`" for a, n, _ in RENOMBRES))
    for _, tabla, columnas in RENOMBRES:
        sql.append(f"ALTER TABLE `{tabla}` " + ", ".join(f"RENAME COLUMN `{a}` TO `{n}`" for a, n in columnas))
    return sql


def _sql_atras():
    # Las vistas no se recrean: no las usa ninguna parte del sistema
    sql = []
    for _, tabla, columnas in RENOMBRES:
        sql.append(f"ALTER TABLE `{tabla}` " + ", ".join(f"RENAME COLUMN `{n}` TO `{a}`" for a, n in columnas))
    sql.append("RENAME TABLE " + ", ".join(f"`{n}` TO `{a}`" for a, n, _ in RENOMBRES))
    return sql


ESTADO = [
    migrations.DeleteModel(name='Getatributos'),
    migrations.DeleteModel(name='Getfunciones'),
    migrations.DeleteModel(name='Herenciaf'),
    migrations.AlterField(
        model_name='examen', name='creado_por',
        field=models.ForeignKey(db_column='id_usuario', on_delete=django.db.models.deletion.CASCADE,
                                related_name='examenes_creados', to=settings.AUTH_USER_MODEL)),
    migrations.AlterField(model_name='examen', name='id',
                          field=models.BigAutoField(db_column='id_examen', primary_key=True, serialize=False)),
    migrations.AlterField(
        model_name='intentoexamen', name='estudiante',
        field=models.ForeignKey(db_column='id_usuario', on_delete=django.db.models.deletion.CASCADE,
                                related_name='intentos_examen', to=settings.AUTH_USER_MODEL)),
    migrations.AlterField(model_name='intentoexamen', name='id',
                          field=models.BigAutoField(db_column='id_intento', primary_key=True, serialize=False)),
    migrations.AlterField(model_name='logactividad', name='id',
                          field=models.BigAutoField(db_column='id_log', primary_key=True, serialize=False)),
    migrations.AlterField(model_name='logactividad', name='usuario',
                          field=models.CharField(db_column='id_usuario', max_length=100)),
    migrations.AlterField(model_name='opcion', name='id',
                          field=models.BigAutoField(db_column='id_opcion', primary_key=True, serialize=False)),
    migrations.AlterField(model_name='pregunta', name='id',
                          field=models.BigAutoField(db_column='id_pregunta', primary_key=True, serialize=False)),
    migrations.AlterField(model_name='proyecto', name='id',
                          field=models.BigAutoField(db_column='id_proyecto', primary_key=True, serialize=False)),
    migrations.AlterField(
        model_name='proyecto', name='id_usr',
        field=models.ForeignKey(db_column='id_usuario', on_delete=django.db.models.deletion.DO_NOTHING,
                                to=settings.AUTH_USER_MODEL)),
    migrations.AlterField(model_name='respuestaestudiante', name='id',
                          field=models.BigAutoField(db_column='id_respuesta', primary_key=True, serialize=False)),
    migrations.AlterField(
        model_name='respuestaestudiante', name='opcion_elegida',
        field=models.ForeignKey(blank=True, db_column='id_opcion', null=True,
                                on_delete=django.db.models.deletion.CASCADE, to='core.opcion')),
    migrations.AlterField(model_name='usuario', name='id',
                          field=models.BigAutoField(db_column='id_usuario', primary_key=True, serialize=False)),
    migrations.AlterModelTable(name='atributos', table='tc_atributos'),
    migrations.AlterModelTable(name='clase', table='tc_clases'),
    migrations.AlterModelTable(name='examen', table='tc_examenes'),
    migrations.AlterModelTable(name='funciones', table='tc_funciones'),
    migrations.AlterModelTable(name='herencia', table='tr_herencias'),
    migrations.AlterModelTable(name='intentoexamen', table='tr_intentos_examen'),
    migrations.AlterModelTable(name='logactividad', table='tb_log_actividad'),
    migrations.AlterModelTable(name='opcion', table='tc_opciones'),
    migrations.AlterModelTable(name='pregunta', table='tc_preguntas'),
    migrations.AlterModelTable(name='proyecto', table='tc_proyectos'),
    migrations.AlterModelTable(name='respuestaestudiante', table='tr_respuestas'),
    migrations.AlterModelTable(name='usuario', table='tc_usuarios'),
]


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0007_clasificar_usuarios_existentes'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(sql=_sql_adelante(), reverse_sql=_sql_atras())],
            state_operations=ESTADO,
        ),
    ]
