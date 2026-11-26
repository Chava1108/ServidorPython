"""
Creación de clases completas desde el editor UML del área de trabajo.

POST /api/clases/completa
  {
    "id_proyecto": 12, "id_usuario": 34, "nombre": "Auto", "padre": "Vehiculo" | "",
    "imagen": "Auto_alumno_12.png" | "",
    "atributos": [{"nombre": "marca", "tipo": "String", "nivel": "private"}, ...],
    "metodos":   [{"nombre": "acelerar", "tipo": "void", "nivel": "public", "parametros": "int cantidad"}, ...],
    "vista_previa": true | false
  }
- vista_previa=true: valida y devuelve el código que se generaría, sin crear nada.
- vista_previa=false: crea la clase, su archivo, el vínculo en Main y los eventos de analítica.
Los errores se devuelven por campo: {"nombre": "...", "atributos.0.nombre": "...", ...}.
"""
import os
import re
from types import SimpleNamespace

from django.conf import settings
from django.db import transaction
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import Clase, Proyecto, Usuario
from .utils import (actualizar_codigo_main, generar_plantilla_cpp, generar_plantilla_java,
                    guardar_archivo_fisico, registrar_xapi)

IDENTIFICADOR = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
NIVELES = ('private', 'protected', 'public')
MAX_MIEMBROS = 40

RESERVADAS_JAVA = set("""abstract assert boolean break byte case catch char class const continue default do double else
enum extends final finally float for goto if implements import instanceof int interface long native new package private
protected public return short static strictfp super switch synchronized this throw throws transient try void volatile
while true false null var record yield String Object System Math""".split())
RESERVADAS_CPP = set("""alignas alignof and asm auto bitand bitor bool break case catch char class compl const constexpr
const_cast continue decltype default delete do double dynamic_cast else enum explicit export extern false float for friend
goto if inline int long mutable namespace new noexcept not nullptr operator or private protected public register
reinterpret_cast return short signed sizeof static static_assert static_cast struct switch template this throw true try
typedef typeid typename union unsigned using virtual void volatile wchar_t while string std cout cin endl main""".split())

TIPOS = {
    'java': ['int', 'long', 'short', 'byte', 'double', 'float', 'char', 'boolean', 'String'],
    'cpp': ['int', 'long', 'short', 'double', 'float', 'char', 'bool', 'string', 'unsigned int', 'long long',
            'String', 'boolean'],  # String y boolean se convierten a string y bool
}


def _texto(valor):
    return str(valor or '').strip()


def validar(datos, proyecto):
    """Devuelve (clase_normalizada, errores, clases_del_proyecto)."""
    lenguaje = proyecto.lenguaje
    reservadas = RESERVADAS_JAVA | RESERVADAS_CPP if lenguaje == 'cpp' else RESERVADAS_JAVA
    existentes = list(Clase.objects.filter(id_proyecto=proyecto).values_list('nombre', flat=True))
    tipos_validos = set(TIPOS[lenguaje]) | set(existentes)
    errores = {}

    def identificador(campo, valor, que):
        if not valor:
            errores[campo] = f"Escribe el nombre {que}."
        elif ' ' in valor:
            errores[campo] = "Sin espacios. Usa camelCase, por ejemplo: velocidadMaxima."
        elif not IDENTIFICADOR.match(valor):
            errores[campo] = "Solo letras sin acentos, números y guion bajo; no puede empezar con número."
        elif valor in reservadas:
            errores[campo] = f"«{valor}» es una palabra reservada del lenguaje."

    # --- Clase ---
    nombre = _texto(datos.get('nombre'))
    identificador('nombre', nombre, 'de la clase')
    if 'nombre' not in errores:
        if nombre.lower() == 'main':
            errores['nombre'] = "Main ya existe: es la clase principal del proyecto."
        elif any(nombre.lower() == e.lower() for e in existentes):
            errores['nombre'] = f"Ya existe una clase llamada {nombre} en este proyecto."
        elif len(nombre) > 60:
            errores['nombre'] = "Usa un nombre de máximo 60 caracteres."

    padre = _texto(datos.get('padre'))
    if padre:
        if padre not in existentes or padre == 'Main':
            errores['padre'] = "Elige una clase padre del proyecto (no puede ser Main)."
        elif padre == nombre:
            errores['padre'] = "Una clase no puede heredar de sí misma."

    # --- Atributos ---
    atributos, vistos = [], set()
    for i, a in enumerate((datos.get('atributos') or [])[:MAX_MIEMBROS]):
        a = a if isinstance(a, dict) else {}
        n, t, v = _texto(a.get('nombre')), _texto(a.get('tipo')), _texto(a.get('nivel')) or 'private'
        identificador(f'atributos.{i}.nombre', n, 'del atributo')
        if n and n in vistos:
            errores[f'atributos.{i}.nombre'] = f"El atributo {n} está repetido."
        if t not in tipos_validos:
            errores[f'atributos.{i}.tipo'] = "Elige un tipo de la lista."
        if v not in NIVELES:
            errores[f'atributos.{i}.nivel'] = "Visibilidad no válida."
        vistos.add(n)
        atributos.append({'nombre': n, 'tipo': t, 'nivel': v})

    # --- Métodos ---
    metodos, firmas = [], set()
    for i, m in enumerate((datos.get('metodos') or [])[:MAX_MIEMBROS]):
        m = m if isinstance(m, dict) else {}
        n, t, v = _texto(m.get('nombre')), _texto(m.get('tipo')) or 'void', _texto(m.get('nivel')) or 'public'
        params = _texto(m.get('parametros'))
        identificador(f'metodos.{i}.nombre', n, 'del método')
        if n and n == nombre:
            errores[f'metodos.{i}.nombre'] = "Un método no puede llamarse igual que la clase (eso es un constructor)."
        if t != 'void' and t not in tipos_validos:
            errores[f'metodos.{i}.tipo'] = "Elige un tipo de retorno de la lista."
        if v not in NIVELES:
            errores[f'metodos.{i}.nivel'] = "Visibilidad no válida."
        tipos_params, nombres_params = [], set()
        if params:
            for parte in params.split(','):
                trozos = parte.split()
                tipo_p, nom_p = ' '.join(trozos[:-1]), trozos[-1] if trozos else ''
                if not tipo_p or tipo_p not in tipos_validos or not IDENTIFICADOR.match(nom_p) or nom_p in reservadas:
                    errores[f'metodos.{i}.parametros'] = "Escribe los parámetros como «tipo nombre», separados por comas: int a, double b"
                    break
                if nom_p in nombres_params:
                    errores[f'metodos.{i}.parametros'] = f"El parámetro {nom_p} está repetido."
                    break
                nombres_params.add(nom_p)
                tipos_params.append(tipo_p)
            params = ', '.join(' '.join(p.split()) for p in params.split(','))
        firma = (n, tuple(tipos_params))
        if n and firma in firmas:
            errores[f'metodos.{i}.nombre'] = f"Ya hay un método {n} con los mismos parámetros."
        firmas.add(firma)
        metodos.append({'nombre': n, 'tipo': t, 'nivel': v, 'parametros': params})

    clase = {'nombre': nombre, 'padre': padre, 'atributos': atributos, 'metodos': metodos,
             'imagen': _texto(datos.get('imagen'))[:50]}
    return clase, errores, existentes


def generar_codigo(clase, lenguaje, existentes):
    atributos = [SimpleNamespace(**a) for a in clase['atributos']]
    metodos = [SimpleNamespace(nombre=f"{m['nombre']}({m['parametros']})", tipo=m['tipo'], nivel=m['nivel'])
               for m in clase['metodos']]
    nombre = clase['nombre'] or 'MiClase'
    padre = clase['padre'] or None
    if lenguaje == 'cpp':
        # Otras clases del proyecto usadas como tipo necesitan su #include
        usados = {a['tipo'] for a in clase['atributos']} | {m['tipo'] for m in clase['metodos']}
        for m in clase['metodos']:
            usados |= {' '.join(p.split()[:-1]) for p in m['parametros'].split(',') if p.strip()}
        incluir = sorted(c for c in existentes if c in usados and c not in (nombre, padre, 'Main'))
        return generar_plantilla_cpp(nombre, atributos, metodos, nombre_padre=padre, incluir_clases=incluir)
    return generar_plantilla_java(nombre, atributos, metodos, nombre_padre=padre)


@api_view(['POST'])
def crear_clase_completa(request):
    datos = request.data
    try:
        proyecto = Proyecto.objects.get(pk=datos.get('id_proyecto'))
    except (Proyecto.DoesNotExist, ValueError, TypeError):
        return Response({"error": "Proyecto no encontrado"}, status=404)

    id_usuario = str(datos.get('id_usuario') or '')
    if id_usuario.isdigit() and Usuario.objects.filter(pk=int(id_usuario), grupo='control').exists():
        return Response({"error": "El grupo de control solo presenta exámenes"}, status=403)

    clase, errores, existentes = validar(datos, proyecto)

    if datos.get('vista_previa'):
        # Mientras el alumno escribe: nombre provisional y sin las filas que aún no tienen nombre
        borrador = {**clase,
                    'nombre': clase['nombre'] if 'nombre' not in errores else 'MiClase',
                    'padre': clase['padre'] if 'padre' not in errores else '',
                    'atributos': [a for a in clase['atributos'] if a['nombre']],
                    'metodos': [m for m in clase['metodos'] if m['nombre']]}
        codigo = generar_codigo(borrador, proyecto.lenguaje, existentes)
        return Response({"valido": not errores, "errores": errores, "codigo": codigo, "lenguaje": proyecto.lenguaje})

    codigo = generar_codigo(clase, proyecto.lenguaje, existentes)
    if errores:
        return Response({"valido": False, "errores": errores, "error": "Revisa los campos marcados."}, status=400)

    dueno = proyecto.id_usr_id
    ruta_absoluta = None
    try:
        with transaction.atomic():
            nueva = Clase.objects.create(nombre=clase['nombre'], id_proyecto=proyecto, nivel='public',
                                         imagen=clase['imagen'])
            ruta = guardar_archivo_fisico(dueno, proyecto.id, nueva.nombre, codigo, proyecto.lenguaje)
            ruta_absoluta = os.path.join(settings.BASE_DIR, ruta)
            nueva.path_archivo = ruta.replace('\\', '/')
            nueva.save()
            actualizar_codigo_main(dueno, proyecto.id, nueva.nombre, proyecto.lenguaje)
    except Exception as e:
        if ruta_absoluta and os.path.exists(ruta_absoluta):
            os.remove(ruta_absoluta)
        return Response({"error": f"No se pudo crear la clase: {e}"}, status=500)

    # Analítica: los mismos eventos que el flujo anterior, uno por elemento
    actor = int(id_usuario) if id_usuario.isdigit() else dueno
    registrar_xapi(actor, "creó_clase", f"Clase {nueva.nombre} (editor UML: {len(clase['atributos'])} atributos, "
                                        f"{len(clase['metodos'])} métodos)")
    if clase['padre']:
        registrar_xapi(actor, "agregó_herencia", f"Clase '{nueva.nombre}' ahora hereda de '{clase['padre']}'")
    for a in clase['atributos']:
        registrar_xapi(actor, "agregó_atributo", f"Atributo '{a['nombre']}' ({a['tipo']}, {a['nivel']}) a la clase '{nueva.nombre}'")
    for m in clase['metodos']:
        registrar_xapi(actor, "agregó_función", f"Funcion '{m['nombre']}({m['parametros']})' ({m['tipo']}, {m['nivel']}) "
                                                f"a la clase '{nueva.nombre}'")

    return Response({"id": nueva.id, "nombre": nueva.nombre, "path": nueva.path_archivo, "codigo": codigo}, status=201)
