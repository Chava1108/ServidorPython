"""
Genera docs/modelo_er_poograph.png: diagrama entidad-relación de la base de datos de POOGRAPH
con el estándar de nombres de octubre de 2026 (tc_ catálogos, tr_ relaciones, tb_ bitácoras).

Uso: python docs/diagrama_er.py   (requiere matplotlib)
"""
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

plt.rcParams["font.family"] = "Arial"
COLOR = {  # (relleno del encabezado, borde)
    "tc": ("#DCE8F0", "#0F4761"),
    "tr": ("#E3F0E1", "#2E6B30"),
    "tb": ("#FBEBD9", "#9A5B13"),
}
FILA = 0.27
GRIS = "#595959"
AZUL_FK = "#0F4761"

TABLAS = {
    # nombre: (x, y_superior, ancho, [columnas])  PK = llave primaria, FK = llave foránea, UQ = única
    "tc_usuarios": (0.3, 10.6, 3.0, [
        "PK id_usuario  bigint", "UQ username  varchar(100)", "UQ email  varchar(255)", "name  varchar(255)",
        "password  varchar(128)  (hash)", "grupo  varchar(15)", "genero  varchar(1)", "edad  int",
        "nivel_socioeconomico  varchar(20)", "semestre  int", "grupo_escolar  varchar(10)",
        "is_active · is_admin  bool", "debe_cambiar_password  bool", "last_login  datetime"]),
    "tc_proyectos": (4.2, 10.6, 2.9, [
        "PK id_proyecto  int", "FK id_usuario  bigint", "nombre  varchar(60)", "lenguaje  varchar(10)"]),
    "tc_clases": (7.8, 10.6, 3.0, [
        "PK id_clase  int", "FK id_proyecto  int", "nombre  varchar(128)", "nivel  varchar(20)",
        "imagen  varchar(50)", "path_archivo  varchar(255)", "UQ (nombre, id_proyecto)"]),
    "tc_atributos": (11.7, 10.6, 3.0, [
        "PK id_atributo  int", "FK id_clase  int", "nivel  varchar(25)", "nombre  varchar(128)", "tipo  varchar(128)"]),
    "tc_funciones": (11.7, 8.75, 3.0, [
        "PK id_funcion  int", "FK id_clase  int", "nivel  varchar(25)", "nombre  varchar(128)", "tipo  varchar(128)"]),
    "tr_herencias": (11.7, 6.75, 3.0, [
        "PK id_herencia  int", "FK id_clase_padre  int", "FK id_clase_hija  int"]),
    "tb_log_actividad": (0.3, 5.6, 3.0, [
        "PK id_log  bigint", "id_usuario  varchar(100)", "accion  varchar(50)", "detalle  longtext", "fecha  datetime"]),
    "tr_intentos_examen": (4.2, 5.6, 3.0, [
        "PK id_intento  bigint", "FK id_examen  int", "FK id_usuario  bigint", "fecha_inicio  datetime",
        "fecha_fin  datetime", "calificacion  decimal(5,2)", "completado  bool", "UQ (id_examen, id_usuario)"]),
    "tc_examenes": (7.8, 5.0, 3.0, [
        "PK id_examen  int", "FK id_usuario  int  (creador)", "titulo  varchar(255)", "tipo  varchar(10)",
        "instrucciones  text", "fecha_disponible  datetime", "fecha_limite  datetime",
        "duracion_minutos  int", "activo  bool", "fecha_creacion  datetime"]),
    "tr_examenes_grupos": (7.8, 1.6, 3.0, [
        "PK id_examen_grupo  bigint", "FK id_examen  int", "semestre  int", "grupo_escolar  varchar(10)",
        "UQ (id_examen, semestre, grupo_escolar)"]),
    "tc_preguntas": (11.7, 4.75, 3.0, [
        "PK id_pregunta  int", "FK id_examen  int", "texto  text", "orden  int", "codigo  text",
        "lenguaje_codigo  varchar(10)"]),
    "tc_opciones": (11.7, 2.5, 3.0, [
        "PK id_opcion  int", "FK id_pregunta  int", "letra  char(1)", "texto  varchar(500)", "es_correcta  bool"]),
    "tr_respuestas": (4.2, 2.75, 3.0, [
        "PK id_respuesta  bigint", "FK id_intento  bigint", "FK id_pregunta  int", "FK id_opcion  int",
        "es_correcta  bool", "UQ (id_intento, id_pregunta)"]),
}


def tabla(ax, nombre, x, y, w, columnas):
    fc, ec = COLOR[nombre[:2]]
    h = FILA * (len(columnas) + 1) + 0.08
    ax.add_patch(FancyBboxPatch((x, y - h), w, h, boxstyle="round,pad=0.01,rounding_size=0.06", fc="white", ec=ec, lw=1.4))
    ax.add_patch(FancyBboxPatch((x, y - FILA - 0.04), w, FILA + 0.04, boxstyle="round,pad=0.01,rounding_size=0.06",
                                fc=fc, ec=ec, lw=1.4))
    ax.text(x + w / 2, y - FILA / 2 - 0.02, nombre, ha="center", va="center", fontsize=9.5, fontweight="bold")
    for i, c in enumerate(columnas):
        es_pk, es_fk = c.startswith("PK "), c.startswith("FK ")
        ax.text(x + 0.08, y - FILA * (i + 1.5) - 0.06, c, ha="left", va="center", fontsize=7.4,
                fontweight="bold" if es_pk else "normal",
                color=AZUL_FK if es_fk else (GRIS if c.startswith("UQ (") else "#1A1A1A"),
                style="italic" if c.startswith("UQ (") else "normal")


def linea(ax, puntos, texto=None, pos=None, punteada=False):
    xs, ys = zip(*puntos)
    ax.plot(xs, ys, color=GRIS, lw=1.2, ls=(0, (4, 3)) if punteada else "-", zorder=0)
    # extremo "muchos" (N) marcado con un punto en la tabla hija
    ax.plot(*puntos[-1], marker="o", ms=4, color=GRIS, zorder=1)
    if texto:
        px, py = pos or ((xs[0] + xs[-1]) / 2, (ys[0] + ys[-1]) / 2)
        ax.text(px, py, texto, fontsize=7.6, color=GRIS, ha="center", va="center",
                bbox=dict(fc="white", ec="none", pad=0.8))


fig, ax = plt.subplots(figsize=(15.2, 11.6), dpi=200)
ax.set_xlim(0, 15)
ax.set_ylim(-1.3, 11.4)
ax.axis("off")
ax.text(0.3, 11.15, "POOGRAPH · Modelo entidad-relación (base de datos clases)", fontsize=14, fontweight="bold")
ax.text(0.3, 10.85, "Estándar de nombres: tc_ catálogos · tr_ relaciones · tb_ bitácoras · "
        "PK id_<entidad> · cada FK se llama igual que la PK a la que apunta", fontsize=9, color=GRIS)

for nombre, (x, y, w, cols) in TABLAS.items():
    tabla(ax, nombre, x, y, w, cols)

# --- Relaciones (el punto marca el lado N) ---
linea(ax, [(3.3, 10.0), (4.2, 10.0)], "1 : N", (3.75, 10.15))                                   # usuarios -> proyectos
linea(ax, [(7.1, 10.0), (7.8, 10.0)], "1 : N", (7.45, 10.15))                                   # proyectos -> clases
linea(ax, [(10.8, 10.0), (11.7, 10.0)], "1 : N", (11.25, 10.15))                                # clases -> atributos
linea(ax, [(10.8, 9.3), (11.25, 9.3), (11.25, 8.2), (11.7, 8.2)], "1 : N", (11.25, 8.75))        # clases -> funciones
linea(ax, [(10.8, 8.8), (11.05, 8.8), (11.05, 6.2), (11.7, 6.2)], "padre", (11.05, 7.2))         # clases -> herencias (padre)
linea(ax, [(10.6, 8.8), (10.6, 5.7), (11.7, 5.7)], "hija", (10.6, 6.6))                          # clases -> herencias (hija)
linea(ax, [(1.8, 6.47), (1.8, 5.6)], "id_usuario (lógica, sin FK)", (1.8, 6.03), punteada=True)  # usuarios -> log
linea(ax, [(3.3, 7.3), (4.6, 7.3), (4.6, 5.6)], "1 : N", (4.6, 6.6))                             # usuarios -> intentos
linea(ax, [(3.3, 7.7), (9.3, 7.7), (9.3, 5.0)], "1 : N  (creador)", (6.6, 7.7))                  # usuarios -> examenes
linea(ax, [(7.8, 4.2), (7.2, 4.2)], "1 : N", (7.5, 4.35))                                       # examenes -> intentos
linea(ax, [(10.8, 4.2), (11.7, 4.2)], "1 : N", (11.25, 4.35))                                   # examenes -> preguntas
linea(ax, [(9.3, 1.95), (9.3, 1.6)], "1 : N", (9.75, 1.78))                                    # examenes -> grupos
linea(ax, [(13.2, 2.78), (13.2, 2.5)], "1 : N", (13.65, 2.64))                                  # preguntas -> opciones
linea(ax, [(5.7, 3.09), (5.7, 2.75)], "1 : N", (6.15, 2.92))                                    # intentos -> respuestas
linea(ax, [(11.7, 3.0), (11.3, 3.0), (11.3, -0.35), (5.7, -0.35), (5.7, 0.78)], "1 : N", (11.3, 2.4))  # preguntas -> respuestas
linea(ax, [(11.7, 1.0), (11.5, 1.0), (11.5, -0.6), (5.2, -0.6), (5.2, 0.78)], "1 : N", (11.5, 0.3))     # opciones -> respuestas

# --- Leyenda ---
y0 = -1.0
for i, (pre, texto) in enumerate([("tc", "tc_ catálogo"), ("tr", "tr_ relación"), ("tb", "tb_ bitácora")]):
    fc, ec = COLOR[pre]
    ax.add_patch(FancyBboxPatch((0.3 + i * 1.9, y0 - 0.1), 0.3, 0.22, boxstyle="round,pad=0.01", fc=fc, ec=ec))
    ax.text(0.7 + i * 1.9, y0, texto, fontsize=8.5, va="center")
ax.text(6.1, y0, "PK llave primaria (negritas) · FK llave foránea (azul) · UQ única · el punto marca el lado «muchos» (N)",
        fontsize=8.5, va="center", color=GRIS)

salida = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modelo_er_poograph.png")
fig.savefig(salida, bbox_inches="tight", pad_inches=0.15, facecolor="white")
print("Diagrama generado:", salida)
