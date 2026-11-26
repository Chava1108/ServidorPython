"""
Endpoints del panel de administración: grupos de estudiantes, exámenes y resultados.
Todos requieren token de un usuario administrador.
"""
import secrets
from functools import wraps
from statistics import mean

from django.db.models import Count, Q
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.authtoken.models import Token
from rest_framework.response import Response

import re

from .analitica import COPIA_EXAMEN
from .models import Examen, IntentoExamen, Opcion, Pregunta, RespuestaEstudiante, Usuario, Proyecto, LogActividad
from .utils import registrar_xapi
from .grupos_escolares import (destinatarios_de, guardar_destinatarios, grupos_existentes, leer_destinatarios,
                               leer_fecha, normalizar_grupo, normalizar_semestre, validar_fechas)

GRUPOS = [g for g, _ in Usuario.GRUPO_CHOICES]
TIPOS_EXAMEN = [t for t, _ in Examen.TIPO_CHOICES]


def solo_admin(*metodos):
    """api_view + token obligatorio + rol de administrador."""
    def decorador(vista):
        @api_view(list(metodos))
        @permission_classes([IsAuthenticated])
        @wraps(vista)
        def envoltura(request, *args, **kwargs):
            if not getattr(request.user, 'is_admin', False):
                return Response({"error": "Acceso solo para administradores"}, status=403)
            return vista(request, *args, **kwargs)
        return envoltura
    return decorador


def _filtrar_grupo(qs, grupo, campo='grupo'):
    """grupo: un valor de GRUPOS, 'estudio' (experimental + control) o vacío/'todos'."""
    if grupo == 'estudio':
        return qs.filter(**{f'{campo}__in': Usuario.GRUPOS_ESTUDIO})
    if grupo in GRUPOS:
        return qs.filter(**{campo: grupo})
    return qs


def _estudiante(u):
    return {"id": u.id, "username": u.username, "name": u.name, "email": u.email, "grupo": u.grupo,
            "semestre": u.semestre, "grupo_escolar": u.grupo_escolar,
            "debe_cambiar_password": u.debe_cambiar_password}


# ---------------------------------------------------------------------------
# Estudiantes y grupos
# ---------------------------------------------------------------------------
@solo_admin('GET')
def estudiantes(request):
    """Lista de estudiantes con su grupo y su actividad. ?grupo=<grupo|estudio>"""
    qs = _filtrar_grupo(Usuario.objects.filter(is_admin=False), request.query_params.get('grupo'))
    proyectos = dict(Proyecto.objects.values('id_usr').annotate(n=Count('id')).values_list('id_usr', 'n'))
    eventos = dict(LogActividad.objects.values('usuario').annotate(n=Count('id')).values_list('usuario', 'n'))
    examenes = dict(IntentoExamen.objects.filter(completado=True).values('estudiante')
                    .annotate(n=Count('id')).values_list('estudiante', 'n'))
    datos = []
    for u in qs.order_by('grupo', 'username'):
        fila = _estudiante(u)
        fila.update({
            "ultimo_acceso": u.last_login,
            "proyectos": proyectos.get(u.id, 0),
            "eventos": eventos.get(str(u.id), 0),
            "examenes_completados": examenes.get(u.id, 0),
        })
        datos.append(fila)
    conteo = dict(Usuario.objects.filter(is_admin=False).values('grupo').annotate(n=Count('id'))
                  .values_list('grupo', 'n'))
    return Response({"estudiantes": datos, "conteo_por_grupo": conteo, "grupos": Usuario.GRUPO_CHOICES,
                     "grupos_escolares": grupos_existentes()})


@solo_admin('POST')
def asignar_grupo(request):
    """Asigna un grupo a uno o varios estudiantes. Cuerpo: {ids: [..], grupo}"""
    ids = request.data.get('ids') or []
    grupo = request.data.get('grupo')
    if grupo not in GRUPOS:
        return Response({"error": f"Grupo no válido. Opciones: {', '.join(GRUPOS)}"}, status=400)
    if not isinstance(ids, list) or not ids:
        return Response({"error": "Selecciona al menos un estudiante"}, status=400)
    actualizados = Usuario.objects.filter(id__in=ids, is_admin=False).update(grupo=grupo)
    return Response({"msg": f"{actualizados} estudiante(s) asignados a '{grupo}'", "actualizados": actualizados})


@solo_admin('POST')
def asignar_grupo_escolar(request):
    """Corrige semestre y grupo escolar de uno o varios estudiantes. Cuerpo: {ids: [..], semestre, grupo_escolar}"""
    ids = request.data.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return Response({"error": "Selecciona al menos un estudiante"}, status=400)
    try:
        semestre = normalizar_semestre(request.data.get('semestre'))
        grupo = normalizar_grupo(request.data.get('grupo_escolar'))
    except ValueError as e:
        return Response({"error": str(e)}, status=400)
    actualizados = Usuario.objects.filter(id__in=ids, is_admin=False).update(semestre=semestre, grupo_escolar=grupo)
    return Response({"msg": f"{actualizados} estudiante(s) asignados a {semestre}°{grupo}", "actualizados": actualizados})


# Sin letras ni números que se confunden al dictarlos o copiarlos (0/O, 1/l/I)
_CARACTERES_TEMPORAL = 'abcdefghjkmnpqrstuvwxyz23456789'


def generar_password_temporal():
    return 'Poo-' + ''.join(secrets.choice(_CARACTERES_TEMPORAL) for _ in range(6))


@solo_admin('POST')
def password_temporal(request):
    """
    Asigna una contraseña temporal a un estudiante que olvidó la suya. Cierra sus sesiones abiertas y
    al entrar la plataforma le pide cambiarla. Cuerpo: {id}. Responde la contraseña para dársela al alumno.
    """
    try:
        alumno = Usuario.objects.get(pk=request.data.get('id'), is_admin=False)
    except (Usuario.DoesNotExist, ValueError, TypeError):
        return Response({"error": "Estudiante no encontrado"}, status=404)
    temporal = generar_password_temporal()
    alumno.set_password(temporal)
    alumno.debe_cambiar_password = True
    alumno.save(update_fields=['password', 'debe_cambiar_password'])
    Token.objects.filter(user=alumno).delete()   # cierra las sesiones abiertas con la contraseña anterior
    registrar_xapi(alumno.id, "contraseña_temporal", f"Asignada por el administrador {request.user.username}")
    return Response({"msg": f"Contraseña temporal asignada a {alumno.username}", "username": alumno.username,
                     "email": alumno.email, "password_temporal": temporal})


@solo_admin('GET')
def grupos_escolares(request):
    """Semestre-grupo con alumnos registrados (para elegir a quién va dirigido un examen)."""
    return Response(grupos_existentes())


# ---------------------------------------------------------------------------
# Exámenes
# ---------------------------------------------------------------------------
def _resumen_examen(e):
    completados = [float(c) for c in e.intentos.filter(completado=True).values_list('calificacion', flat=True)
                   if c is not None]
    return {
        "id": e.id, "titulo": e.titulo, "tipo": e.tipo, "activo": e.activo, "instrucciones": e.instrucciones,
        "fecha_disponible": e.fecha_disponible, "fecha_limite": e.fecha_limite, "duracion_minutos": e.duracion_minutos,
        "fecha_creacion": e.fecha_creacion, "total_preguntas": e.preguntas.count(),
        "intentos_completados": len(completados),
        "intentos_en_curso": e.intentos.filter(completado=False).count(),
        "promedio": round(mean(completados), 2) if completados else None,
        "destinatarios": destinatarios_de(e),
    }


@solo_admin('GET')
def examenes(request):
    """Todos los exámenes (activos e inactivos) con sus estadísticas."""
    return Response([_resumen_examen(e) for e in Examen.objects.order_by('-fecha_creacion')])


@solo_admin('GET', 'PATCH', 'DELETE')
def examen_detalle(request, id_examen):
    """GET: examen con preguntas y respuesta correcta · PATCH: datos generales y destinatarios · DELETE: solo sin intentos."""
    try:
        examen = Examen.objects.get(pk=id_examen)
    except Examen.DoesNotExist:
        return Response({"error": "Examen no encontrado"}, status=404)

    if request.method == 'GET':
        datos = _resumen_examen(examen)
        datos["preguntas"] = [{
            "id": p.id, "orden": p.orden, "texto": p.texto,
            "codigo": p.codigo, "lenguaje_codigo": p.lenguaje_codigo,
            "opciones": [{"id": o.id, "letra": o.letra, "texto": o.texto, "es_correcta": o.es_correcta}
                         for o in p.opciones.order_by('letra')],
        } for p in examen.preguntas.order_by('orden')]
        return Response(datos)

    if request.method == 'PATCH':
        campos = {}
        for campo in ('titulo', 'fecha_disponible', 'fecha_limite', 'duracion_minutos', 'activo', 'tipo', 'instrucciones'):
            if campo in request.data:
                campos[campo] = request.data[campo]
        try:
            for campo in ('fecha_disponible', 'fecha_limite'):
                if campo in campos:
                    campos[campo] = leer_fecha(campos[campo])
            if 'fecha_disponible' in campos and campos['fecha_disponible'] is None:
                raise ValueError("Indica la fecha en que se abre el examen.")
            validar_fechas(campos.get('fecha_disponible', examen.fecha_disponible),
                           campos.get('fecha_limite', examen.fecha_limite))
        except ValueError as e:
            return Response({"error": str(e)}, status=400)
        if 'instrucciones' in campos:
            campos['instrucciones'] = str(campos['instrucciones'] or '').strip()
        if 'tipo' in campos and campos['tipo'] not in TIPOS_EXAMEN:
            return Response({"error": f"Tipo no válido. Opciones: {', '.join(TIPOS_EXAMEN)}"}, status=400)
        if 'duracion_minutos' in campos:
            try:
                campos['duracion_minutos'] = max(1, int(campos['duracion_minutos']))
            except (TypeError, ValueError):
                return Response({"error": "La duración debe ser un número de minutos"}, status=400)
        destinatarios = None
        if 'destinatarios' in request.data:
            try:
                destinatarios = leer_destinatarios(request.data['destinatarios'])
            except ValueError as e:
                return Response({"error": str(e)}, status=400)
        for campo, valor in campos.items():
            setattr(examen, campo, valor)
        examen.save()
        if destinatarios is not None:
            guardar_destinatarios(examen, destinatarios)
        examen.refresh_from_db()
        return Response(_resumen_examen(examen))

    # DELETE: borrar un examen con respuestas destruiría datos del estudio
    if examen.intentos.exists():
        return Response({"error": "El examen ya tiene intentos de estudiantes. Desactívalo en lugar de eliminarlo."},
                        status=409)
    examen.delete()
    return Response({"msg": "Examen eliminado"})


# ---------------------------------------------------------------------------
# Resultados
# ---------------------------------------------------------------------------
PATRON_COPIA = re.compile(r'intento=(\d+) pregunta=(\d+) id_pregunta=(\d+)')


def _copias(intentos):
    """{id_intento: {id_pregunta: veces}} a partir de los registros silenciosos de copiado."""
    ids = {i.id for i in intentos}
    alumnos = {str(i.estudiante_id) for i in intentos}
    copias = {}
    for detalle in LogActividad.objects.filter(accion=COPIA_EXAMEN, usuario__in=alumnos).values_list('detalle', flat=True):
        m = PATRON_COPIA.search(detalle or '')
        if m and int(m.group(1)) in ids:
            por_pregunta = copias.setdefault(int(m.group(1)), {})
            por_pregunta[int(m.group(3))] = por_pregunta.get(int(m.group(3)), 0) + 1
    return copias

@solo_admin('GET')
def resultados_examen(request, id_examen):
    """Intentos de un examen, estadísticas por grupo y aciertos por pregunta. ?grupo=<grupo|estudio>"""
    try:
        examen = Examen.objects.get(pk=id_examen)
    except Examen.DoesNotExist:
        return Response({"error": "Examen no encontrado"}, status=404)

    intentos = _filtrar_grupo(examen.intentos.select_related('estudiante'),
                              request.query_params.get('grupo'), 'estudiante__grupo')
    filas = []
    por_grupo = {}
    copias = _copias(list(intentos))
    for i in intentos.order_by('estudiante__grupo', 'estudiante__username'):
        duracion = None
        if i.fecha_fin and i.fecha_inicio:
            duracion = round((i.fecha_fin - i.fecha_inicio).total_seconds() / 60, 1)
        filas.append({
            "id_intento": i.id, "estudiante": _estudiante(i.estudiante),
            "calificacion": float(i.calificacion) if i.calificacion is not None else None,
            "completado": i.completado, "fecha_inicio": i.fecha_inicio, "fecha_fin": i.fecha_fin,
            "duracion_min": duracion,
            "intentos_copia": sum(copias.get(i.id, {}).values()),
            "preguntas_copiadas": sorted(copias.get(i.id, {})),
        })
        if i.completado and i.calificacion is not None:
            por_grupo.setdefault(i.estudiante.grupo, []).append(float(i.calificacion))

    estadisticas = {g: {"n": len(c), "promedio": round(mean(c), 2), "minimo": min(c), "maximo": max(c)}
                    for g, c in por_grupo.items()}

    ids_intentos = [f["id_intento"] for f in filas if f["completado"]]
    aciertos = (RespuestaEstudiante.objects.filter(intento_id__in=ids_intentos)
                .values('pregunta_id').annotate(total=Count('id'), correctas=Count('id', filter=Q(es_correcta=True))))
    aciertos = {a['pregunta_id']: a for a in aciertos}
    preguntas = [{
        "id": p.id, "orden": p.orden, "texto": p.texto,
        "respondidas": aciertos.get(p.id, {}).get('total', 0),
        "intentos_copia": sum(c.get(p.id, 0) for c in copias.values()),
        "porcentaje_aciertos": round(100 * aciertos[p.id]['correctas'] / aciertos[p.id]['total'], 1)
        if aciertos.get(p.id, {}).get('total') else None,
    } for p in examen.preguntas.order_by('orden')]

    return Response({"examen": _resumen_examen(examen), "intentos": filas,
                     "estadisticas_por_grupo": estadisticas, "preguntas": preguntas})


@solo_admin('GET', 'DELETE')
def intento_detalle(request, id_intento):
    """GET: respuestas de un intento · DELETE: borra el intento para que el estudiante lo repita."""
    try:
        intento = IntentoExamen.objects.select_related('examen', 'estudiante').get(pk=id_intento)
    except IntentoExamen.DoesNotExist:
        return Response({"error": "Intento no encontrado"}, status=404)

    if request.method == 'DELETE':
        registrar_xapi(request.user.id, "reinició_intento_examen",
                       f"Intento {intento.id} de {intento.estudiante.username} en '{intento.examen.titulo}'")
        intento.delete()
        return Response({"msg": "Intento eliminado: el estudiante puede volver a presentar el examen"})

    respuestas = {r.pregunta_id: r for r in intento.respuestas.select_related('opcion_elegida')}
    copias = _copias([intento]).get(intento.id, {})
    detalle = []
    for p in intento.examen.preguntas.order_by('orden'):
        correcta = p.opciones.filter(es_correcta=True).first()
        r = respuestas.get(p.id)
        detalle.append({
            "orden": p.orden, "pregunta": p.texto,
            "elegida": f"{r.opcion_elegida.letra}. {r.opcion_elegida.texto}" if r and r.opcion_elegida else "Sin respuesta",
            "correcta": f"{correcta.letra}. {correcta.texto}" if correcta else "N/A",
            "es_correcta": bool(r and r.es_correcta),
            "intentos_copia": copias.get(p.id, 0),
        })
    return Response({
        "estudiante": _estudiante(intento.estudiante), "examen": intento.examen.titulo,
        "calificacion": float(intento.calificacion) if intento.calificacion is not None else None,
        "fecha_inicio": intento.fecha_inicio, "fecha_fin": intento.fecha_fin, "respuestas": detalle,
    })


@solo_admin('GET')
def ganancia_aprendizaje(request):
    """
    Pre-test, post-test y ganancia normalizada de Hake por estudiante. ?grupo=<grupo|estudio>
    Se usa el último intento completado de un examen tipo 'pre' y el de uno tipo 'post'.
    g individual = (post - pre) / (100 - pre); <g> del grupo = (prom_post - prom_pre) / (100 - prom_pre).
    """
    grupo = request.query_params.get('grupo') or 'estudio'
    alumnos = _filtrar_grupo(Usuario.objects.filter(is_admin=False), grupo)
    intentos = (IntentoExamen.objects.filter(completado=True, estudiante__in=alumnos,
                                             examen__tipo__in=('pre', 'post'), calificacion__isnull=False)
                .select_related('examen').order_by('fecha_fin'))
    notas = {}
    for i in intentos:   # en orden cronológico: queda el último de cada tipo
        notas.setdefault(i.estudiante_id, {})[i.examen.tipo] = float(i.calificacion)

    filas, por_grupo = [], {}
    for u in alumnos.order_by('grupo', 'username'):
        pre, post = notas.get(u.id, {}).get('pre'), notas.get(u.id, {}).get('post')
        g = round((post - pre) / (100 - pre), 3) if pre is not None and post is not None and pre < 100 else None
        filas.append({"estudiante": _estudiante(u), "pre": pre, "post": post, "ganancia": g})
        if pre is not None and post is not None:
            por_grupo.setdefault(u.grupo, []).append((pre, post, g))

    resumen = {}
    for grp, datos in por_grupo.items():
        pres, posts = [d[0] for d in datos], [d[1] for d in datos]
        gs = [d[2] for d in datos if d[2] is not None]
        prom_pre, prom_post = mean(pres), mean(posts)
        resumen[grp] = {
            "n_completos": len(datos),
            "promedio_pre": round(prom_pre, 2), "promedio_post": round(prom_post, 2),
            "ganancia_promedio_individual": round(mean(gs), 3) if gs else None,
            "ganancia_del_grupo": round((prom_post - prom_pre) / (100 - prom_pre), 3) if prom_pre < 100 else None,
        }
    return Response({"grupo": grupo, "estudiantes": filas, "resumen_por_grupo": resumen,
                     "sin_pre_o_post": sum(1 for f in filas if f["pre"] is None or f["post"] is None)})
