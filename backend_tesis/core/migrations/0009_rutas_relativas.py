"""
Normaliza tc_clases.path_archivo a rutas relativas a BASE_DIR ("codigos_fuente/usuario_X/proyecto_Y/Main.cpp").

Hasta octubre de 2026 había rutas absolutas que solo funcionaban en un equipo:
- crear_proyecto guardaba el Main como "/var/www/backend/codigos_fuente/..." (28 clases);
- una clase conservaba la ruta de Windows del desarrollo local "D:/Respaldo/.../codigos_fuente/...".
Primero se cambian las diagonales invertidas por normales y después se elimina todo lo que
está antes de "codigos_fuente".
"""
from django.db import migrations

DIAGONAL_INVERTIDA = "CHAR(92)"
SQL = [
    f"UPDATE tc_clases SET path_archivo = REPLACE(path_archivo, {DIAGONAL_INVERTIDA}, '/') "
    f"WHERE LOCATE({DIAGONAL_INVERTIDA}, path_archivo) > 0",
    "UPDATE tc_clases SET path_archivo = SUBSTRING(path_archivo, LOCATE('codigos_fuente/', path_archivo)) "
    "WHERE LOCATE('codigos_fuente/', path_archivo) > 1",
]


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_nombres_estandar'),
    ]

    operations = [
        migrations.RunSQL(sql=SQL, reverse_sql=migrations.RunSQL.noop),
    ]
