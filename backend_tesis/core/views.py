from django.conf import settings
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework import status
from django.core.files.storage import FileSystemStorage
from .models import *
import os
from .serializers import *
from .utils import *
from rest_framework.exceptions import ValidationError
from django.contrib.auth import authenticate
from django.contrib.auth.models import update_last_login
from rest_framework.permissions import IsAuthenticated
from rest_framework.authtoken.models import Token
from .compile import compilar_cpp, compilar_java
from . import uml
from . import analitica
from django.utils import timezone
from django.db import transaction
from datetime import timedelta
import re
from django.views.decorators.csrf import csrf_exempt
from .grupos_escolares import (examenes_pendientes, guardar_destinatarios, leer_destinatarios, leer_fecha,
                               normalizar_grupo, normalizar_semestre, validar_fechas)

def _es_grupo_control(id_usuario):
    """El grupo de control del estudio no usa el entorno de programación, solo los exámenes."""
    return str(id_usuario or '').isdigit() and Usuario.objects.filter(pk=int(id_usuario), grupo='control').exists()


# --- REGISTRO DE USUARIO ---
@api_view(['POST'])
def register_view(request):
    data = request.data
    username = data.get('username', '').strip()
    email = data.get('email', '').strip()
    password = data.get('password', '')
    name = data.get('name', '').strip()
    genero = data.get('genero', '')
    edad = data.get('edad')
    nivel_socioeconomico = data.get('nivel_socioeconomico', '')
    semestre = data.get('semestre')
    grupo_escolar = data.get('grupo_escolar', '')

    # Validaciones
    if not username or not email or not password or not name:
        return Response({'error': 'Todos los campos obligatorios son requeridos.'}, status=status.HTTP_400_BAD_REQUEST)

    # Semestre y grupo escolar: definen qué exámenes le aparecen al alumno
    try:
        semestre = normalizar_semestre(semestre)
        grupo_escolar = normalizar_grupo(grupo_escolar)
    except ValueError as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    # Validar formato de correo institucional: al + 6 dígitos + @edu.uaa.mx
    if not re.match(r'^al\d{6}@edu\.uaa\.mx$', email, re.IGNORECASE):
        return Response({'error': 'El correo debe tener el formato al000000@edu.uaa.mx'}, status=status.HTTP_400_BAD_REQUEST)

    # Validar unicidad de correo
    if Usuario.objects.filter(email=email).exists():
        return Response({'error': 'Este correo ya está registrado.'}, status=status.HTTP_409_CONFLICT)

    # Validar unicidad de username
    if Usuario.objects.filter(username=username).exists():
        return Response({'error': 'Este nombre de usuario ya existe.'}, status=status.HTTP_409_CONFLICT)

    try:
        extra = {}
        if name:
            extra['name'] = name
        if genero:
            extra['genero'] = genero
        if edad:
            extra['edad'] = int(edad)
        if nivel_socioeconomico:
            extra['nivel_socioeconomico'] = nivel_socioeconomico
        extra['semestre'] = semestre
        extra['grupo_escolar'] = grupo_escolar

        user = Usuario.objects.create_user(
            username=username,
            email=email,
            password=password,
            **extra
        )
        return Response({'id': user.id, 'mensaje': 'Usuario registrado correctamente.'}, status=status.HTTP_201_CREATED)
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

# --- UTILIDAD: SUBIDA DE ARCHIVOS ---
@api_view(['POST'])
def upload_file(request):
    if 'myFile' not in request.FILES:
        return Response({"error": "No se envió archivo"}, status=400)
    
    archivo = request.FILES['myFile']
    fs = FileSystemStorage(location='archivos/') 
    filename = fs.save(archivo.name, archivo)
    return Response({'data': 'OK', 'filename': filename})

@api_view(['GET'])
def welcome(request):
    return Response("Welcome")

# --- VISTAS UNIFICADAS (ATRIBUTOS) ---
# Ahora los atributos se leen directamente del archivo fuente.
# POST solo inyecta en el archivo. No hay tabla en BD.
@api_view(['POST'])
def gestionar_atributos(request):
    datos = request.data
    id_clase = datos.get('id_clase')
    nombre = datos.get('nombre', '')
    tipo = datos.get('tipo', '')
    nivel = datos.get('nivel', 'private')
    try:
        clase_obj = Clase.objects.get(pk=id_clase)
        proyecto = clase_obj.id_proyecto
        registrar_xapi(
            proyecto.id_usr.id,
            "agregó_atributo",
            f"Atributo '{nombre}' ({tipo}, {nivel}) a la clase '{clase_obj.nombre}'"
        )
        # En C++ el snippet NO lleva modificador de acceso (va bajo la sección public:/private:)
        # En Java SÍ lleva el modificador por línea
        if proyecto.lenguaje == 'cpp':
            nuevo_snippet = f"{tipo} {nombre};"
        else:
            nuevo_snippet = f"{nivel} {tipo} {nombre};"
        inyectar_elemento_en_codigo(
            ruta_archivo=clase_obj.path_archivo,
            nuevo_contenido=nuevo_snippet,
            lenguaje=proyecto.lenguaje,
            es_metodo=False,
            nivel=nivel
        )
        return Response({"msg": "Atributo agregado", "nombre": nombre, "tipo": tipo}, status=201)
    except Clase.DoesNotExist:
        return Response({"error": "Clase no encontrada"}, status=404)
    except Exception as e:
        return Response({"error": str(e)}, status=500)


# --- VISTAS UNIFICADAS (FUNCIONES) ---
# POST solo inyecta en el archivo. No hay tabla en BD.
@api_view(['POST'])
def gestionar_funciones(request):
    datos = request.data.copy()
    nombre_nuevo = datos.get('nombre', '')
    tipo = datos.get('tipo', '')
    id_clase = datos.get('id_clase')
    es_metodo = datos.get('es_metodo', True)
    nivel = datos.get('nivel', 'public')

    try:
        if nombre_nuevo:
            nombre_nuevo = procesar_nombre_metodo_java(nombre_nuevo)
    except ValidationError as e:
        return Response({"error": str(e)}, status=400)

    try:
        clase_obj = Clase.objects.get(pk=id_clase)
        proyecto = clase_obj.id_proyecto

        registrar_xapi(
            proyecto.id_usr.id,
            "agregó_función",
            f"Funcion '{nombre_nuevo}' ({tipo}, {nivel}) a la clase '{clase_obj.nombre}'"
        )

        ruta_archivo = clase_obj.path_archivo
        if es_metodo:
            if proyecto.lenguaje == 'cpp':
                nuevo_snippet = f"virtual {tipo} {nombre_nuevo} {{\n    }}"
            else:
                nuevo_snippet = f"{nivel} {tipo} {nombre_nuevo} {{\n    }}"
        else:
            if proyecto.lenguaje == 'cpp':
                nuevo_snippet = f"{tipo} {nombre_nuevo};"
            else:
                nuevo_snippet = f"{nivel} {tipo} {nombre_nuevo};"

        inyectar_elemento_en_codigo(
            ruta_archivo=ruta_archivo,
            nuevo_contenido=nuevo_snippet,
            lenguaje=proyecto.lenguaje,
            es_metodo=es_metodo,
            nivel=nivel
        )

        return Response({"msg": "Función agregada", "nombre": nombre_nuevo, "tipo": tipo}, status=201)
    except Clase.DoesNotExist:
        return Response({"error": "Clase no encontrada"}, status=404)
    except Exception as e:
        return Response({"error": str(e)}, status=500)


# --- HERENCIA ---
def _asegurar_include_cpp(contenido, nombre_padre):
    """
    Agrega '#include "Padre.cpp"' al archivo de la clase hija si no lo tiene.
    Sin él, la compilación depende del orden en que Main incluye las clases:
    si el hijo se incluye antes que el padre, el compilador no conoce al padre.
    """
    linea = f'#include "{nombre_padre}.cpp"'
    if re.search(r'^[ \t]*' + re.escape(linea), contenido, re.MULTILINE):
        return contenido
    # Antes de 'using namespace std;'; si no existe, después del último #include
    ancla = re.search(r'^[ \t]*using\s+namespace\s+std\s*;', contenido, re.MULTILINE)
    if ancla:
        return contenido[:ancla.start()] + linea + '\n' + contenido[ancla.start():]
    includes = list(re.finditer(r'^[ \t]*#include.*$', contenido, re.MULTILINE))
    if includes:
        fin = includes[-1].end()
        return contenido[:fin] + '\n' + linea + contenido[fin:]
    return linea + '\n' + contenido


@api_view(['POST'])
def agregar_herencia(request):
    """
    Modifica el archivo fuente de la clase hija para agregar 'extends ClasePadre' (Java)
    o ': public ClasePadre' (C++).
    Payload: { "id_clase_hija": int, "nombre_padre": str }
    """
    id_clase_hija = request.data.get('id_clase_hija')
    nombre_padre = request.data.get('nombre_padre', '').strip()

    if not id_clase_hija or not nombre_padre:
        return Response({"error": "Faltan datos (id_clase_hija, nombre_padre)"}, status=400)

    try:
        clase_hija = Clase.objects.get(pk=id_clase_hija)
        proyecto = clase_hija.id_proyecto
        if nombre_padre == clase_hija.nombre:
            return Response({"error": "Una clase no puede heredar de sí misma"}, status=400)
        if not Clase.objects.filter(nombre=nombre_padre, id_proyecto=proyecto).exists():
            return Response({"error": f"La clase padre '{nombre_padre}' no existe en el proyecto"}, status=404)
        ruta_completa = os.path.join(settings.BASE_DIR, clase_hija.path_archivo) if clase_hija.path_archivo else None

        if not ruta_completa or not os.path.exists(ruta_completa):
            return Response({"error": "Archivo fuente no encontrado"}, status=404)

        with open(ruta_completa, 'r', encoding='utf-8') as f:
            contenido = f.read()

        if proyecto.lenguaje == 'cpp':
            # C++: class Hijo { → class Hijo : public Padre {
            patron = re.compile(r'(class\s+' + re.escape(clase_hija.nombre) + r')\s*(\{)')
            ya_hereda = re.search(r'class\s+' + re.escape(clase_hija.nombre) + r'\s*:\s*public\s+(\w+)', contenido)
            if ya_hereda:
                # Ya hereda, reemplazar el padre (y su #include)
                padre_anterior = ya_hereda.group(1)
                patron_existente = re.compile(
                    r'(class\s+' + re.escape(clase_hija.nombre) + r'\s*:\s*public\s+)\w+'
                )
                contenido = patron_existente.sub(r'\g<1>' + nombre_padre, contenido)
                if padre_anterior != nombre_padre:
                    contenido = re.sub(r'^[ \t]*#include\s+"' + re.escape(padre_anterior) + r'\.cpp"[ \t]*\r?\n?',
                                       '', contenido, flags=re.MULTILINE)
            else:
                contenido = patron.sub(r'\1 : public ' + nombre_padre + r' \2', contenido)
            contenido = _asegurar_include_cpp(contenido, nombre_padre)
        else:
            # Java: public class Hijo { → public class Hijo extends Padre {
            patron = re.compile(r'((?:public\s+)?class\s+' + re.escape(clase_hija.nombre) + r')\s*(\{)')
            ya_hereda = re.search(r'class\s+' + re.escape(clase_hija.nombre) + r'\s+extends\s+', contenido)
            if ya_hereda:
                # Ya hereda, reemplazar el padre
                patron_existente = re.compile(
                    r'((?:public\s+)?class\s+' + re.escape(clase_hija.nombre) + r'\s+extends\s+)\w+'
                )
                contenido = patron_existente.sub(r'\g<1>' + nombre_padre, contenido)
            else:
                contenido = patron.sub(r'\1 extends ' + nombre_padre + r' \2', contenido)

        with open(ruta_completa, 'w', encoding='utf-8') as f:
            f.write(contenido)

        registrar_xapi(
            proyecto.id_usr.id,
            "agregó_herencia",
            f"Clase '{clase_hija.nombre}' ahora hereda de '{nombre_padre}'"
        )

        return Response({"msg": f"Herencia agregada: {clase_hija.nombre} extends {nombre_padre}"}, status=200)

    except Clase.DoesNotExist:
        return Response({"error": "Clase no encontrada"}, status=404)
    except Exception as e:
        return Response({"error": str(e)}, status=500)


# --- INFORMACIÓN COMPLETA DE CLASE (propios + heredados, desde archivos) ---
@api_view(['GET'])
def obtener_info_completa_clase(request, id_clase):
    """
    Devuelve atributos/funciones propios y heredados de una clase,
    analizando directamente los archivos fuente y recorriendo la cadena de herencia.
    """
    try:
        clase = Clase.objects.get(pk=id_clase)
    except Clase.DoesNotExist:
        return Response({'error': 'Clase no encontrada'}, status=404)

    user_id = request.query_params.get('user_id', 0)
    registrar_xapi(user_id, "consultó_info_clase", f"Clase: {clase.nombre} (ID: {id_clase})")

    # Analizar archivo de la clase actual → atributos y funciones propios
    info_propia = analizar_archivo_clase(clase)
    atributos_propios = info_propia['atributos']
    funciones_propias = info_propia['funciones']

    # Recorrer cadena de herencia hacia arriba usando los archivos
    atributos_heredados = []
    funciones_heredadas = []
    atributos_no_accesibles = []
    funciones_no_accesibles = []
    clases_padre = []

    nombre_padre = info_propia['padre']
    visitados = {clase.nombre}
    proyecto_id = clase.id_proyecto_id

    while nombre_padre and nombre_padre not in visitados:
        visitados.add(nombre_padre)
        try:
            padre = Clase.objects.get(nombre=nombre_padre, id_proyecto=proyecto_id)
        except Clase.DoesNotExist:
            break

        clases_padre.append({'id': padre.id, 'nombre': padre.nombre})

        info_padre = analizar_archivo_clase(padre)

        for a in info_padre['atributos']:
            a['clase_origen'] = padre.nombre
            if a.get('nivel', '').lower() == 'private':
                atributos_no_accesibles.append(a)
            else:
                atributos_heredados.append(a)

        ruta_padre = os.path.join(settings.BASE_DIR, padre.path_archivo) if padre.path_archivo else None
        for f in info_padre['funciones']:
            f['clase_origen'] = padre.nombre
            f['id_clase_padre'] = padre.id
            f['codigo'] = extraer_codigo_funcion_desde_archivo(
                ruta_padre, f['nombre'], f['tipo']
            )
            if f.get('nivel', '').lower() == 'private':
                funciones_no_accesibles.append(f)
            else:
                funciones_heredadas.append(f)

        nombre_padre = info_padre['padre']

    return Response({
        'clase': {'id': clase.id, 'nombre': clase.nombre},
        'atributos_propios': atributos_propios,
        'funciones_propias': funciones_propias,
        'atributos_heredados': atributos_heredados,
        'funciones_heredadas': funciones_heredadas,
        'atributos_no_accesibles': atributos_no_accesibles,
        'funciones_no_accesibles': funciones_no_accesibles,
        'clases_padre': clases_padre,
    })


@api_view(['GET'])
def obtener_codigo_funcion(request, id_clase):
    """
    Endpoint para obtener el código de una función desde el archivo fuente.
    Recibe nombre_funcion y tipo_retorno como query params.
    """
    try:
        clase = Clase.objects.get(pk=id_clase)
    except Clase.DoesNotExist:
        return Response({'error': 'Clase no encontrada'}, status=404)

    nombre_funcion = request.query_params.get('nombre', '')
    tipo_retorno = request.query_params.get('tipo', '')

    user_id = request.query_params.get('user_id', 0)
    registrar_xapi(
        user_id,
        "consultó_código_función_heredada",
        f"Función: {nombre_funcion} de Clase: {clase.nombre}"
    )

    ruta = os.path.join(settings.BASE_DIR, clase.path_archivo) if clase.path_archivo else None
    codigo = extraer_codigo_funcion_desde_archivo(ruta, nombre_funcion, tipo_retorno)

    if not codigo and clase.path_archivo:
        ruta_full = os.path.join(settings.BASE_DIR, clase.path_archivo)
        if os.path.exists(ruta_full):
            with open(ruta_full, 'r', encoding='utf-8') as f:
                codigo = f.read()

    return Response({
        'codigo': codigo,
        'funcion': nombre_funcion,
        'clase': clase.nombre,
    })

# --- CLASES Y PROYECTOS (CONSULTAS SIMPLES) ---
@api_view(['GET'])
def get_clases_proyecto(request, id):
    clases = Clase.objects.filter(id_proyecto=id)
    serializer = ClaseSerializer(clases, many=True)
    return Response(serializer.data)


@api_view(['GET'])
def uml_proyecto(request, id):
    """
    Clases del proyecto leídas desde su código fuente para dibujarlas como diagrama UML:
    estereotipo, atributos, métodos con parámetros y relaciones (generaliza / realiza).
    """
    try:
        proyecto = Proyecto.objects.get(pk=id)
    except Proyecto.DoesNotExist:
        return Response({"error": "Proyecto no encontrado"}, status=404)
    lenguaje = proyecto.lenguaje or 'java'
    resultado = []
    for clase in Clase.objects.filter(id_proyecto=id).order_by('id'):
        ruta = _ruta_codigo_segura(clase.path_archivo, proyecto)
        if not ruta or not os.path.exists(ruta):
            datos = uml.leer_clase(clase.nombre, '', lenguaje)
            datos['errores'] = ['No se encontró el archivo de la clase.']
        else:
            with open(ruta, 'r', encoding='utf-8', errors='replace') as f:
                datos = uml.leer_clase(clase.nombre, f.read(), lenguaje)
        if clase.nombre == 'Main':          # Main solo tiene el punto de entrada
            datos['errores'] = []
        datos['id'] = clase.id
        resultado.append(datos)
    return Response({"lenguaje": lenguaje, "clases": uml.relacionar(resultado)})

@api_view(['GET'])
def get_clase_id(request):
    n1 = request.query_params.get('n1') # id_proyecto
    n2 = request.query_params.get('n2') # nombre
    clases = Clase.objects.filter(nombre=n2, id_proyecto=n1).values('id')
    return Response(list(clases))

@api_view(['POST'])
def crear_clase(request):
    datos = request.data
    try:
        

        proyecto_instancia = Proyecto.objects.get(pk=datos['id_proyecto'])
        nueva_clase = Clase.objects.create(
            nombre=datos['nombre'],
            id_proyecto=proyecto_instancia,
            nivel=datos['nivel'],
            imagen=datos['imagen'],

        )
        nombre_ext = "cpp" if proyecto_instancia.lenguaje  == 'cpp' else "java"
        codigo = generar_plantilla_java(nueva_clase.nombre, [], []) if proyecto_instancia.lenguaje == 'java' else generar_plantilla_cpp(nueva_clase.nombre, [], [])
        ruta = guardar_archivo_fisico(datos['id_usuario'], datos['id_proyecto'], nueva_clase.nombre, codigo, proyecto_instancia.lenguaje)
        nueva_clase.path_archivo = ruta
        nueva_clase.save()
        actualizar_codigo_main(datos['id_usuario'],datos['id_proyecto'], datos['nombre'], proyecto_instancia.lenguaje)
        registrar_xapi(
            datos['id_usuario'], 
            "creó_clase", 
            f"Clase {nueva_clase.nombre}"
        )
        return Response({"msg": "Clase creada", "id": nueva_clase.pk, "path": ruta})
        
    except Exception as e:
        print(str(e))
        return Response({"error": str(e)}, status=500)

# --- USUARIOS Y PROYECTOS ---
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def gestionar_usuarios(request):
    """
    Lista mínima de usuarios, solo para administradores (A-12): nunca expone el hash de la
    contraseña ni los datos sociodemográficos. Los usuarios se crean con /api/register/.
    """
    if not getattr(request.user, 'is_admin', False):
        return Response({"error": "Acceso solo para administradores"}, status=403)
    usuarios = Usuario.objects.filter(is_admin=False).order_by('username').values('id', 'username', 'name', 'grupo')
    return Response(list(usuarios))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def cambiar_password(request):
    """
    El usuario con sesión cambia su contraseña (obligatorio después de una contraseña temporal).
    Payload: { password_actual, password_nueva }
    """
    user = request.user
    actual = request.data.get('password_actual') or ''
    nueva = request.data.get('password_nueva') or ''
    if not user.check_password(actual):
        return Response({'error': 'La contraseña actual no es correcta.'}, status=status.HTTP_400_BAD_REQUEST)
    if not 8 <= len(nueva) <= 64:
        return Response({'error': 'La nueva contraseña debe tener entre 8 y 64 caracteres.'},
                        status=status.HTTP_400_BAD_REQUEST)
    if nueva == actual:
        return Response({'error': 'La nueva contraseña debe ser distinta de la temporal.'},
                        status=status.HTTP_400_BAD_REQUEST)
    user.set_password(nueva)
    user.debe_cambiar_password = False
    user.save(update_fields=['password', 'debe_cambiar_password'])
    registrar_xapi(user.id, "cambió_contraseña", "Cambio de contraseña desde la plataforma")
    return Response({'mensaje': 'Contraseña actualizada.'})


@api_view(['GET'])
def usuario_disponible(request):
    """El registro comprueba si un nombre de usuario está libre sin descargar la lista de cuentas."""
    username = (request.query_params.get('username') or '').strip()
    if not username:
        return Response({"error": "Falta el nombre de usuario"}, status=400)
    return Response({"disponible": not Usuario.objects.filter(username__iexact=username).exists()})

@api_view(['GET'])
def get_proyectos_usuario(request, id):
    proyectos = Proyecto.objects.filter(id_usr=id)
    serializer = ProyectoSerializer(proyectos, many=True)
    return Response(serializer.data)

@api_view(['GET'])
def get_proyecto_individual(request):
    n1 = request.query_params.get('n1') # id_usr
    n2 = request.query_params.get('n2') # nombre
    print(f"n1 = {n1} n2  = {n2}")
    proyectos = Proyecto.objects.filter(id_usr=n1, nombre=n2)
    serializer = ProyectoSerializer(proyectos, many=True)
    return Response(serializer.data)

@api_view(['POST'])
def crear_proyecto(request):
    if _es_grupo_control(request.data.get('id_usr')):
        return Response({"error": "El grupo de control solo presenta exámenes"}, status=403)
    # Antes de usar la herramienta, el alumno debe contestar los exámenes que tenga pendientes
    alumno = Usuario.objects.filter(pk=request.data.get('id_usr'), is_admin=False).first()         if str(request.data.get('id_usr') or '').isdigit() else None
    if alumno:
        pendientes = list(examenes_pendientes(alumno).values('id', 'titulo', 'fecha_limite'))
        if pendientes:
            return Response({"error": f"Antes de crear proyectos contesta el examen «{pendientes[0]['titulo']}».",
                             "examenes_pendientes": pendientes}, status=403)
    serializer = ProyectoSerializer(data=request.data)
    if serializer.is_valid():
        proyecto_nuevo=serializer.save()
        registrar_xapi(
            proyecto_nuevo.id_usr.pk, 
            "creó_proyecto", 
            f"Proyecto '{proyecto_nuevo.nombre}'"
        )
        try:
            # 1. Generar código
            actualizar_codigo_main(proyecto_nuevo.id_usr.pk,proyecto_nuevo.id, "", proyecto_nuevo.lenguaje)
            ruta_relativa_carpeta = os.path.join('codigos_fuente', f'usuario_{proyecto_nuevo.id_usr.pk}', f'proyecto_{proyecto_nuevo.id}')
            ruta_absoluta_carpeta = os.path.join(settings.BASE_DIR, ruta_relativa_carpeta)
            
            extension = '.cpp' if proyecto_nuevo.lenguaje == 'cpp' else '.java'
            nombre_archivo = f"Main{extension}"
            ruta_absoluta_archivo = os.path.join(ruta_absoluta_carpeta, nombre_archivo)

            Clase.objects.create(
                nombre="Main",
                id_proyecto=proyecto_nuevo, # Pasamos la instancia del proyecto recién creado
                # Ruta relativa a BASE_DIR, igual que las demás clases (portable entre servidores)
                path_archivo=os.path.join(ruta_relativa_carpeta, nombre_archivo).replace('\\', '/'),

            )
            
        except Exception as e:
            print(f"Error creando Main automático: {e}")


        return Response(serializer.data, status=201)
    return Response(serializer.errors, status=400)


@api_view(['GET', 'DELETE'])
def gestionar_clase_individual(request, id):
    try:
        clase = Clase.objects.get(pk=id)
    except Clase.DoesNotExist:
        return Response(status=404)

    if request.method == 'GET':
        serializer = ClaseSerializer(clase)
        return Response(serializer.data)
        
    elif request.method == 'DELETE':
        try:
            proyecto_instancia = Proyecto.objects.get(pk=clase.id_proyecto_id)
            eliminar_vinculo_main(clase.id, clase.id_proyecto_id, clase.nombre, proyecto_instancia.lenguaje)

            Atributos.objects.filter(id_clase=clase.id).delete()
            Funciones.objects.filter(id_clase=clase.id).delete()

            print(f"Elementos dependientes de la clase {clase} eliminados.")
            # 3. --- BORRAR ARCHIVO FÍSICO ---
            if clase.path_archivo:
                full_path = os.path.join(settings.BASE_DIR, clase.path_archivo)
                if os.path.exists(full_path):
                    try:
                        os.remove(full_path)
                    except Exception as e:
                        print(f"No se pudo borrar el archivo físico: {e}")
            clase.delete()
            
            return Response({"msg": "Clase y sus elementos dependientes eliminados correctamente"})
            
        except Exception as e:
            return Response({"error": str(e)}, status=500)

@api_view(['GET'])
def obtener_codigo_clase(request, id):
    """
    Recibe el ID de la clase.
    Busca su 'path_archivo', lee el contenido del disco y lo devuelve.
    """
    try:
        # 1. Buscamos la clase en la BD
        clase = Clase.objects.get(pk=id)
        
        # 2. Verificamos si tiene ruta asignada
        if not clase.path_archivo:
            return Response({"error": "Esta clase no tiene un archivo asociado."}, status=404)
            
        # 3. Construimos la ruta absoluta
        ruta_absoluta = os.path.join(settings.BASE_DIR, clase.path_archivo)
        print(f"Ruta absoluta del archivo: {ruta_absoluta}")
        # 4. Verificamos que el archivo exista físicamente
        if not os.path.exists(ruta_absoluta):
            return Response({"error": f"El archivo físico no se encuentra en el servidor: {ruta_absoluta}"}, status=404)
            
        # 5. Leemos el contenido
        with open(ruta_absoluta, 'r', encoding='utf-8') as archivo:
            contenido = archivo.read()
            
        return Response({"codigo": contenido})

    except Clase.DoesNotExist:
        return Response({"error": "Clase no encontrada"}, status=404)
    except Exception as e:
        return Response({"error": str(e)}, status=500)
    

@api_view(['GET'])
def listar_archivos_proyecto(request, proyecto_id):
    """
    Lista los archivos .java O .cpp físicos en la carpeta, según el lenguaje del proyecto.
    """
    try:
        proyecto = Proyecto.objects.get(pk=proyecto_id)
        
        id_usuario = proyecto.id_usr.id if hasattr(proyecto.id_usr, 'id') else proyecto.id_usr
        
        ruta_relativa = os.path.join('codigos_fuente', f'usuario_{id_usuario}', f'proyecto_{proyecto.id}')
        ruta_absoluta = os.path.join(settings.BASE_DIR, ruta_relativa)

        archivos = []
        
        es_cpp = proyecto.lenguaje == 'cpp'
        
        extension_buscada = ".cpp" if es_cpp else ".java"
        archivo_main_esperado = "Main.cpp" if es_cpp else "Main.java"

        if os.path.exists(ruta_absoluta):
            for nombre_archivo in os.listdir(ruta_absoluta):
                if nombre_archivo.endswith(extension_buscada):
                    archivos.append({
                        "nombre": nombre_archivo,
                        "ruta_relativa": os.path.join(ruta_relativa, nombre_archivo),
                        "es_main": nombre_archivo == archivo_main_esperado, 
                        "lenguaje": proyecto.lenguaje 
                    })
        
        return Response(archivos)

    except Proyecto.DoesNotExist:
        return Response({"error": "Proyecto no encontrado"}, status=404)
    except Exception as e:
        return Response({"error": str(e)}, status=500)
    
CARPETA_CODIGOS = os.path.realpath(os.path.join(settings.BASE_DIR, 'codigos_fuente'))
EXTENSIONES_CODIGO = ('.java', '.cpp')


def _ruta_codigo_segura(ruta_relativa, proyecto=None):
    """
    Resuelve una ruta enviada por el cliente y la acepta solo si queda dentro de
    codigos_fuente/ (o, si se indica el proyecto, dentro de la carpeta de ese proyecto)
    y es un archivo .java o .cpp. Devuelve la ruta absoluta o None (A-10).
    """
    if not ruta_relativa or not isinstance(ruta_relativa, str):
        return None
    ruta = os.path.realpath(os.path.join(settings.BASE_DIR, ruta_relativa.replace('\\', '/')))
    base = CARPETA_CODIGOS
    if proyecto is not None:
        dueno = proyecto.id_usr_id
        base = os.path.realpath(os.path.join(CARPETA_CODIGOS, f'usuario_{dueno}', f'proyecto_{proyecto.id}'))
    if os.path.commonpath([ruta, base]) != base or not ruta.lower().endswith(EXTENSIONES_CODIGO):
        return None
    return ruta


@api_view(['POST'])
def leer_archivo_fisico(request):
    ruta = request.data.get('ruta') # "codigos_fuente/usuario_1/..."
    ruta_abs = _ruta_codigo_segura(ruta)
    if ruta_abs is None:
        return Response({"error": "Ruta de archivo no permitida"}, status=400)
    try:
        with open(ruta_abs, 'r', encoding='utf-8') as f:
            return Response({"codigo": f.read()})
    except Exception as e:
        return Response({"error": "No se pudo leer"}, status=404)


@api_view(['POST'])
def compilar_y_ejecutar_proyecto(request):
    id_proyecto = request.data.get('id_proyecto')
    id_usuario_actual = request.data.get('id_usuario_actual')
    entradas_usuario = request.data.get('entradas', "")
    
    if entradas_usuario and not entradas_usuario.endswith('\n'):
        entradas_usuario += '\n'

    if _es_grupo_control(id_usuario_actual):
        return Response({"exito": False, "mensaje": "El grupo de control solo presenta exámenes."}, status=403)

    try:
        # 1. Obtener datos
        proyecto = Proyecto.objects.get(pk=id_proyecto)
        # ID del dueño del proyecto (para la ruta de archivos)
        id_dueno = proyecto.id_usr.id if hasattr(proyecto.id_usr, 'id') else proyecto.id_usr
        # ID del usuario logueado (para logs de actividad)
        uid = int(id_usuario_actual) if id_usuario_actual else id_dueno
        
        ruta_relativa = os.path.join('codigos_fuente', f'usuario_{id_dueno}', f'proyecto_{proyecto.id}')
        ruta_absoluta = os.path.join(settings.BASE_DIR, ruta_relativa)

        if not os.path.exists(ruta_absoluta):
            return Response({"exito": False, "mensaje": "Error: Carpeta no encontrada."}, status=404)

        # 2. DECISIÓN BASADA EN BD (Mucho más robusto)
        resultado = {}
        
        # Usamos el campo nuevo 'lenguaje'
        if proyecto.lenguaje == 'cpp':
            # Solo buscamos archivos cpp
            archivos_cpp = [f for f in os.listdir(ruta_absoluta) if f.endswith('.cpp')]
            if not archivos_cpp:
                return Response({"exito": False, "mensaje": "El proyecto es C++ pero no hay archivos .cpp"})
                
            resultado = compilar_cpp(ruta_absoluta, archivos_cpp, entradas_usuario)

        elif proyecto.lenguaje == 'java':
            # Solo buscamos archivos java
            archivos_java = [f for f in os.listdir(ruta_absoluta) if f.endswith('.java')]
            if not archivos_java:
                return Response({"exito": False, "mensaje": "El proyecto es Java pero no hay archivos .java"})
                
            resultado = compilar_java(ruta_absoluta, archivos_java, entradas_usuario)
            
        else:
            return Response({"exito": False, "mensaje": f"Lenguaje '{proyecto.lenguaje}' no soportado aún."})

        # 3. LOGS (Igual que antes)
        if resultado['exito']:
            registrar_xapi(uid, f"compiló_{proyecto.lenguaje}", f"Éxito en proyecto {proyecto.id}")
        else:
            tipo = resultado.get('tipo_error', 'general')
            registrar_xapi(uid, f"error_{tipo}_{proyecto.lenguaje}", f"Fallo en proyecto {proyecto.id}")

        return Response(resultado)

    except Proyecto.DoesNotExist:
        return Response({"error": "Proyecto no encontrado"}, status=404)
    except Exception as e:
        return Response({"error": "Error interno: " + str(e)}, status=500)

@api_view(['POST'])
def guardar_archivo_cambios(request):
    """
    Recibe: { "ruta_relativa": "codigos_fuente/...", "codigo": "public class..." }
    Acción: Sobrescribe el archivo en el disco.
    """
    ruta_relativa = request.data.get('ruta_relativa')
    nuevo_codigo = request.data.get('codigo')
    id_proyecto = request.data.get('id_proyecto')
    # manual | ejecutar | cambio_archivo | inactividad (el frontend anterior no lo envía)
    origen = request.data.get('origen', 'manual')
    if origen not in ('manual', 'ejecutar', 'cambio_archivo', 'inactividad'):
        origen = 'manual'
    if not ruta_relativa or nuevo_codigo is None:
        return Response({"error": "Faltan datos"}, status=400)

    try:
        proyecto = Proyecto.objects.get(pk=id_proyecto)
        # Solo archivos .java/.cpp dentro de la carpeta de ESTE proyecto
        ruta_absoluta = _ruta_codigo_segura(ruta_relativa, proyecto)
        if ruta_absoluta is None:
            return Response({"error": "Ruta de archivo no permitida para este proyecto"}, status=400)
        registrar_xapi(
            proyecto.id_usr.id if hasattr(proyecto.id_usr, 'id') else proyecto.id_usr,
            "guardó_código",
            f"Archivo: {ruta_relativa} (Proyecto: {proyecto.nombre}) | origen: {origen}"
        )
        # Escribimos el archivo (modo 'w' sobrescribe todo)
        with open(ruta_absoluta, 'w', encoding='utf-8') as f:
            f.write(nuevo_codigo)
            
        return Response({"msg": "Guardado exitoso"})
        
    except Exception as e:
        return Response({"error": str(e)}, status=500)
    
# El login no debe exigir token CSRF (se ajustó así en el servidor de producción)
@csrf_exempt
@api_view(['POST'])
def login_view(request):
    # 1. Obtener datos del JSON que envía Angular
    username = request.data.get('username')
    password = request.data.get('password')

    # 2. Validar que vengan los datos
    if not username or not password:
        return Response(
            {'error': 'Faltan credenciales'}, 
            status=status.HTTP_400_BAD_REQUEST
        )

    # 3. Autenticación Mágica de Django
    # Esto revisa el hash de la contraseña de forma segura.
    user = authenticate(request, username=username, password=password)

    if user is not None:
        if user.is_active:
            # --- ZONA DE LOGS PARA TU TESIS ---
            # Registramos que el alumno entró exitosamente
            token, created = Token.objects.get_or_create(user=user)
            # El login es por token (no llama a django.contrib.auth.login), así que Django no
            # actualiza last_login por sí solo. No se usa login(): duplicaría el evento
            # inició_sesión mediante la señal user_logged_in de signals.py.
            update_last_login(None, user)
            registrar_xapi(user.id, "inició_sesión", "Acceso desde Login Web")
            
            # 4. Respuesta Exitosa
            # Devolvemos solo lo necesario para el frontend
            return Response({
                'id': user.id,
                'username': user.username,
                'token': token.key,
                'is_admin': 1 if user.is_admin else 0,
                'grupo': user.grupo,  # 'control' solo ve los exámenes
                # Contraseña temporal asignada por el administrador: el frontend pide cambiarla
                'debe_cambiar_password': user.debe_cambiar_password,
                'mensaje': 'Login exitoso'
            }, status=status.HTTP_200_OK)
        else:
            return Response(
                {'error': 'Usuario desactivado'}, 
                status=status.HTTP_401_UNAUTHORIZED
            )
    else:
        # 5. Fallo de autenticación
        # Registramos el intento fallido (Opcional, pero bueno para seguridad)
        print(f"Intento fallido de login para: {username}")
        return Response(
            {'error': 'Credenciales incorrectas'}, 
            status=status.HTTP_401_UNAUTHORIZED
        )

@api_view(['POST'])
@permission_classes([IsAuthenticated]) # Solo usuarios logueados pueden llamar a esto
def logout_view(request):
    # Obtenemos la razón del logout (Manual o Inactividad)
    motivo = request.data.get('motivo', 'manual')
    
    # 1. LOG PARA TU TESIS
    verbo = "cerró_sesión_inactividad" if motivo == 'timeout' else "cerró_sesión_manual"
    detalle = "El sistema cerró la sesión por 10 min sin actividad" if motivo == 'timeout' else "El usuario dio click en salir"
    
    registrar_xapi(request.user.id, verbo, detalle)

    # 2. Respuesta
    return Response({'mensaje': 'Sesión cerrada y registrada'}, status=200)


@api_view(['POST'])
def registrar_tooltip(request):
    """
    Registra cuando un estudiante consulta un tooltip o intenta pegar código.
    Payload: { id_usuario, palabra, lenguaje }
    """
    id_usuario = request.data.get('id_usuario')
    palabra = request.data.get('palabra', '')
    lenguaje = request.data.get('lenguaje', '')

    if not id_usuario or not palabra:
        return Response({"error": "Faltan datos"}, status=400)

    contexto = request.data.get('contexto', 'botón')

    if palabra == 'INTENTO_PEGAR':
        verbo = "intentó_pegar_código"
        detalle = f"Intento de pegar código en editor (Lenguaje: {lenguaje})"
    elif palabra in ('MOSTRAR_DIAGRAMA', 'OCULTAR_DIAGRAMA'):
        # Antes se guardaba como consultó_tooltip; ver analitica.normalizar para los registros viejos
        verbo = "mostró_diagrama" if palabra == 'MOSTRAR_DIAGRAMA' else "ocultó_diagrama"
        detalle = f"Diagrama {'visible' if palabra == 'MOSTRAR_DIAGRAMA' else 'oculto'} (Contexto: {contexto}, Lenguaje: {lenguaje})"
    else:
        verbo = "consultó_tooltip"
        detalle = f"Palabra: '{palabra}' (Lenguaje: {lenguaje})"

    registrar_xapi(id_usuario, verbo, detalle)
    return Response({"msg": "Evento registrado"}, status=200)


# ============================================================
# --- VISTAS DE EXÁMENES ---
# ============================================================

@api_view(['POST'])
def registrar_copia_examen(request):
    """
    Registro silencioso: el alumno copió (o cortó) texto de una pregunta durante el examen.
    Payload: { id_intento, id_pregunta, caracteres }. No se le avisa ni se le impide copiar.
    """
    try:
        intento = IntentoExamen.objects.select_related('examen').get(pk=request.data.get('id_intento'))
        pregunta = Pregunta.objects.get(pk=request.data.get('id_pregunta'), examen_id=intento.examen_id)
    except (IntentoExamen.DoesNotExist, Pregunta.DoesNotExist, ValueError, TypeError):
        return Response({"error": "Intento o pregunta no encontrados"}, status=404)
    try:
        caracteres = max(0, int(request.data.get('caracteres') or 0))
    except (TypeError, ValueError):
        caracteres = 0
    registrar_xapi(intento.estudiante_id, analitica.COPIA_EXAMEN,
                   f"examen={intento.examen_id} intento={intento.id} pregunta={pregunta.orden} "
                   f"id_pregunta={pregunta.id} caracteres={caracteres} | Examen '{intento.examen.titulo}'")
    return Response({"msg": "ok"})


@api_view(['POST'])
def crear_examen(request):
    """
    Crea un examen completo con preguntas y opciones en una sola petición.
    Payload: { titulo, fecha_disponible, duracion_minutos, creado_por,
               preguntas: [ { texto, orden, opciones: [ { texto, letra, es_correcta } ] } ] }
    """
    datos = request.data
    try:
        destinatarios = leer_destinatarios(datos.get('destinatarios'))
        fecha_disponible = leer_fecha(datos.get('fecha_disponible'))
        fecha_limite = leer_fecha(datos.get('fecha_limite'))
        if fecha_disponible is None:
            raise ValueError("Indica la fecha en que se abre el examen.")
        validar_fechas(fecha_disponible, fecha_limite)
    except ValueError as e:
        return Response({"error": str(e)}, status=400)
    try:
        with transaction.atomic():
            creador = Usuario.objects.get(pk=datos['creado_por'])
            examen = Examen.objects.create(
                titulo=datos['titulo'],
                creado_por=creador,
                fecha_disponible=fecha_disponible,
                fecha_limite=fecha_limite,
                duracion_minutos=datos.get('duracion_minutos', 30),
                tipo=datos.get('tipo', 'practica') if datos.get('tipo') in ('pre', 'post', 'practica') else 'practica',
                instrucciones=str(datos.get('instrucciones') or '').strip(),
            )
            guardar_destinatarios(examen, destinatarios)

            for p_data in datos.get('preguntas', []):
                codigo = str(p_data.get('codigo') or '').rstrip()
                pregunta = Pregunta.objects.create(
                    examen=examen,
                    texto=p_data['texto'],
                    orden=p_data.get('orden', 0),
                    codigo=codigo,
                    lenguaje_codigo=(p_data.get('lenguaje_codigo') if codigo and
                                     p_data.get('lenguaje_codigo') in Pregunta.LENGUAJES_CODIGO else ''),
                )
                for op_data in p_data.get('opciones', []):
                    Opcion.objects.create(
                        pregunta=pregunta,
                        texto=op_data['texto'],
                        letra=op_data['letra'],
                        es_correcta=op_data.get('es_correcta', False),
                    )

            registrar_xapi(
                creador.id,
                "creó_examen",
                f"Examen '{examen.titulo}' con {len(datos.get('preguntas', []))} preguntas. Disponible: {examen.fecha_disponible}"
            )

        serializer = ExamenSerializer(examen)
        return Response(serializer.data, status=201)

    except Usuario.DoesNotExist:
        return Response({"error": "Usuario no encontrado"}, status=404)
    except Exception as e:
        return Response({"error": str(e)}, status=500)


@api_view(['GET'])
def listar_examenes(request):
    """Lista todos los exámenes activos."""
    examenes = Examen.objects.filter(activo=True).order_by('-fecha_creacion')
    serializer = ExamenListSerializer(examenes, many=True)
    return Response(serializer.data)


@api_view(['GET'])
def listar_examenes_disponibles(request, id_estudiante):
    """
    Exámenes que el estudiante debe contestar ahora (ver grupos_escolares.examenes_pendientes):
    abiertos, antes de su fecha límite, dirigidos a su grupo y sin completar.
    """
    try:
        estudiante = Usuario.objects.get(pk=id_estudiante)
    except Usuario.DoesNotExist:
        return Response({"error": "Estudiante no encontrado"}, status=404)
    serializer = ExamenListSerializer(examenes_pendientes(estudiante), many=True)
    return Response(serializer.data)


@api_view(['GET'])
def obtener_examen_estudiante(request, id_examen):
    """
    Devuelve el examen con preguntas y opciones, SIN marcar cuál es correcta.
    Para uso del estudiante al responder.
    """
    try:
        examen = Examen.objects.get(pk=id_examen, activo=True)
    except Examen.DoesNotExist:
        return Response({"error": "Examen no encontrado"}, status=404)

    data = {
        "id": examen.id,
        "titulo": examen.titulo,
        "instrucciones": examen.instrucciones,
        "duracion_minutos": examen.duracion_minutos,
        "fecha_disponible": examen.fecha_disponible,
        "preguntas": []
    }

    for pregunta in examen.preguntas.all().order_by('orden'):
        p_data = {
            "id": pregunta.id,
            "texto": pregunta.texto,
            "orden": pregunta.orden,
            "codigo": pregunta.codigo,
            "lenguaje_codigo": pregunta.lenguaje_codigo,
            "opciones": []
        }
        for opcion in pregunta.opciones.all():
            p_data["opciones"].append({
                "id": opcion.id,
                "texto": opcion.texto,
                "letra": opcion.letra,
                # NO enviamos es_correcta al estudiante
            })
        data["preguntas"].append(p_data)

    return Response(data)


# El tiempo de cada intento lo lleva el servidor: salir y volver no lo reinicia.
GRACIA_SEGUNDOS = 60   # tolerancia por la red al guardar o enviar justo al terminar el tiempo


def _vence(intento):
    """Hora en que termina el intento: inicio + duración, sin pasar la fecha límite del examen."""
    fin = intento.fecha_inicio + timedelta(minutes=intento.examen.duracion_minutos)
    if intento.examen.fecha_limite:
        fin = min(fin, intento.examen.fecha_limite)
    return fin


def _en_tiempo(intento, con_gracia=True):
    limite = _vence(intento) + (timedelta(seconds=GRACIA_SEGUNDOS) if con_gracia else timedelta())
    return timezone.now() <= limite


def _guardar_respuesta(intento, id_pregunta, id_opcion):
    """Guarda (o cambia) la respuesta de una pregunta del examen. Ignora preguntas u opciones ajenas."""
    try:
        pregunta = Pregunta.objects.get(pk=id_pregunta, examen_id=intento.examen_id)
        opcion = Opcion.objects.get(pk=id_opcion, pregunta=pregunta) if id_opcion else None
    except (Pregunta.DoesNotExist, Opcion.DoesNotExist, ValueError, TypeError):
        return False
    RespuestaEstudiante.objects.update_or_create(
        intento=intento, pregunta=pregunta,
        defaults={'opcion_elegida': opcion, 'es_correcta': bool(opcion and opcion.es_correcta)})
    return True


def _calificar(intento, nota=''):
    """Califica con las respuestas guardadas y cierra el intento."""
    total = intento.examen.preguntas.count()
    correctas = intento.respuestas.filter(es_correcta=True, pregunta__examen_id=intento.examen_id).count()
    intento.calificacion = round(correctas / total * 100, 2) if total else 0
    intento.completado = True
    intento.fecha_fin = timezone.now()
    intento.save()
    registrar_xapi(intento.estudiante_id, "completó_examen",
                   f"Examen '{intento.examen.titulo}' | Calificación: {intento.calificacion}% | "
                   f"Correctas: {correctas}/{total}" + (f" | {nota}" if nota else ''))
    return {"msg": "Examen calificado", "calificacion": intento.calificacion, "correctas": correctas, "total": total}


def _datos_intento(intento):
    datos = IntentoExamenSerializer(intento).data
    restante = (_vence(intento) - timezone.now()).total_seconds()
    datos['tiempo_restante'] = max(0, int(restante))
    datos['respuestas'] = {str(r.pregunta_id): r.opcion_elegida_id
                           for r in intento.respuestas.all() if r.opcion_elegida_id}
    return datos


@api_view(['POST'])
def iniciar_intento_examen(request):
    """
    Inicia un examen o reanuda el intento en curso con el tiempo que le queda y sus respuestas guardadas.
    Si al volver el tiempo ya terminó, se califica con lo que alcanzó a guardar.
    Payload: { id_examen, id_estudiante }
    """
    try:
        examen = Examen.objects.get(pk=request.data.get('id_examen'), activo=True)
        estudiante = Usuario.objects.get(pk=request.data.get('id_estudiante'))
    except (Examen.DoesNotExist, Usuario.DoesNotExist, ValueError, TypeError):
        return Response({"error": "Examen o estudiante no encontrado"}, status=404)

    if not examen.disponible_para(estudiante):
        return Response({"error": "Este examen no está asignado a tu grupo."}, status=403)

    intento = IntentoExamen.objects.filter(examen=examen, estudiante=estudiante).first()
    if intento:
        if intento.completado:
            return Response({"error": "Ya completaste este examen"}, status=400)
        if not _en_tiempo(intento, con_gracia=False):
            resultado = _calificar(intento, 'tiempo agotado al volver a entrar')
            return Response({"error": "El tiempo de este examen ya terminó. Se calificó con las respuestas "
                                      f"que alcanzaste a guardar: {resultado['calificacion']}%.",
                             "resultado": resultado}, status=409)
        registrar_xapi(estudiante.id, "reanudó_examen",
                       f"Examen '{examen.titulo}' (ID: {examen.id}) · intento {intento.id} · "
                       f"{intento.respuestas.count()} respuestas guardadas · "
                       f"{int((_vence(intento) - timezone.now()).total_seconds())} s restantes")
        return Response(_datos_intento(intento))

    ahora = timezone.now()
    if examen.fecha_disponible > ahora:
        return Response({"error": "Este examen todavía no está abierto."}, status=403)
    if examen.fecha_limite and examen.fecha_limite < ahora:
        cierre = timezone.localtime(examen.fecha_limite).strftime('%d/%m/%Y %H:%M')
        return Response({"error": f"Este examen cerró el {cierre}."}, status=403)

    intento = IntentoExamen.objects.create(examen=examen, estudiante=estudiante)
    registrar_xapi(estudiante.id, "inició_examen", f"Examen '{examen.titulo}' (ID: {examen.id})")
    return Response(_datos_intento(intento), status=201)


@api_view(['POST'])
def guardar_respuesta_examen(request):
    """
    Guarda una respuesta en cuanto el alumno la elige, para que no se pierda si sale del examen.
    Payload: { id_intento, id_pregunta, id_opcion }
    """
    try:
        intento = IntentoExamen.objects.select_related('examen').get(pk=request.data.get('id_intento'))
    except (IntentoExamen.DoesNotExist, ValueError, TypeError):
        return Response({"error": "Intento no encontrado"}, status=404)
    if intento.completado:
        return Response({"error": "Este examen ya fue completado"}, status=400)
    if not _en_tiempo(intento):
        resultado = _calificar(intento, 'tiempo agotado')
        return Response({"error": "Se acabó el tiempo del examen.", "resultado": resultado}, status=409)
    if not _guardar_respuesta(intento, request.data.get('id_pregunta'), request.data.get('id_opcion')):
        return Response({"error": "La pregunta u opción no pertenece a este examen"}, status=400)
    return Response({"msg": "Respuesta guardada"})


@api_view(['POST'])
def enviar_respuestas_examen(request):
    """
    Recibe las respuestas finales, las guarda y califica con todas las respuestas del intento.
    Si llegan después del tiempo (más la tolerancia), se califica solo con lo ya guardado.
    Payload: { id_intento, respuestas: [ { id_pregunta, id_opcion_elegida } ] }
    """
    try:
        intento = IntentoExamen.objects.select_related('examen').get(pk=request.data.get('id_intento'))
    except (IntentoExamen.DoesNotExist, ValueError, TypeError):
        return Response({"error": "Intento no encontrado"}, status=404)
    if intento.completado:
        return Response({"error": "Este examen ya fue completado"}, status=400)

    nota = ''
    with transaction.atomic():
        if _en_tiempo(intento):
            for resp in request.data.get('respuestas', []) or []:
                _guardar_respuesta(intento, resp.get('id_pregunta'), resp.get('id_opcion_elegida'))
        else:
            nota = 'enviado fuera de tiempo: se calificó solo con las respuestas guardadas'
        resultado = _calificar(intento, nota)
    return Response(resultado)


@api_view(['GET'])
def resultados_examen_estudiante(request, id_intento):
    """Devuelve el detalle de un intento: respuestas, qué eligió, qué era correcto."""
    try:
        intento = IntentoExamen.objects.get(pk=id_intento)
    except IntentoExamen.DoesNotExist:
        return Response({"error": "Intento no encontrado"}, status=404)

    data = {
        "examen": intento.examen.titulo,
        "calificacion": intento.calificacion,
        "fecha_inicio": intento.fecha_inicio,
        "fecha_fin": intento.fecha_fin,
        "respuestas": []
    }

    for resp in intento.respuestas.all().select_related('pregunta', 'opcion_elegida'):
        opcion_correcta = resp.pregunta.opciones.filter(es_correcta=True).first()
        data["respuestas"].append({
            "pregunta": resp.pregunta.texto,
            "opcion_elegida": resp.opcion_elegida.texto if resp.opcion_elegida else "Sin respuesta",
            "opcion_correcta": opcion_correcta.texto if opcion_correcta else "N/A",
            "es_correcta": resp.es_correcta,
        })

    return Response(data)


# ============================================================
# --- DASHBOARD DE MONITOREO (ADMIN) ---
# ============================================================

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dashboard_analytics(request):
    """
    Endpoint para el dashboard del admin.
    Devuelve métricas agregadas del log de actividad (cálculos en core/analitica.py).
    Query params opcionales: ?usuario_id=X&dias=14&grupo=<todos|estudio|experimental|control|pruebas|sinteticos|sin_asignar>
    - Las fechas se agrupan en hora local (America/Mexico_City), no en UTC.
    - Siempre se excluyen los administradores. 'todos' (por defecto) excluye además a los
      sintéticos; 'estudio' = experimental + control.
    """
    from collections import Counter, defaultdict
    from . import analitica

    # Verificar que sea admin
    if not request.user.is_admin:
        return Response({"error": "Acceso denegado"}, status=403)

    usuario_id = request.query_params.get('usuario_id')
    try:
        dias = max(1, min(int(request.query_params.get('dias', 14)), 365))
    except ValueError:
        dias = 14
    grupo = request.query_params.get('grupo') or 'todos'
    fecha_limite = timezone.now() - timedelta(days=dias)

    # Estudiantes del grupo elegido (los logs guardan el id del usuario como texto)
    estudiantes = Usuario.objects.filter(is_admin=False)
    if grupo == 'estudio':
        estudiantes = estudiantes.filter(grupo__in=Usuario.GRUPOS_ESTUDIO)
    elif grupo == 'todos':
        estudiantes = estudiantes.exclude(grupo='sinteticos')
    else:
        estudiantes = estudiantes.filter(grupo=grupo)
    ids_grupo = [str(i) for i in estudiantes.values_list('id', flat=True)]

    logs = LogActividad.objects.filter(fecha__gte=fecha_limite, usuario__in=ids_grupo)
    if usuario_id:
        logs = logs.filter(usuario=str(usuario_id))

    # Una sola consulta; verbos antiguos normalizados y fechas en hora local
    eventos = [
        (u, analitica.normalizar(a, d), d or '', timezone.localtime(f))
        for u, a, d, f in logs.order_by('fecha').values_list('usuario', 'accion', 'detalle', 'fecha')
    ]

    def por_dia(items, clave_fecha, valor):
        acumulado = defaultdict(float)
        for item in items:
            acumulado[clave_fecha(item).date().isoformat()] += valor(item)
        return sorted(acumulado.items())

    # --- 1. Tiempo en sesión por día ---
    sesiones = analitica.sesiones(eventos)
    tiempo_sesion = [{"fecha": k, "minutos": round(v, 1)}
                     for k, v in por_dia(sesiones, lambda s: s['inicio'], lambda s: s['minutos'])]

    # --- 2 y 3. Compilaciones exitosas y con error por día ---
    errores = [e for e in eventos if analitica.es_error(e[1])]
    exitos = [e for e in eventos if analitica.es_compilacion_ok(e[1])]
    errores_compilacion = [{"fecha": k, "cantidad": int(v)}
                           for k, v in por_dia(errores, lambda e: e[3], lambda e: 1)]
    exitos_compilacion = [{"fecha": k, "cantidad": int(v)}
                          for k, v in por_dia(exitos, lambda e: e[3], lambda e: 1)]

    # --- 4. Tiempo viendo diagramas por día ---
    intervalos = analitica.intervalos_diagrama(eventos)
    tiempo_diagramas = [{"fecha": k, "minutos": round(v, 1)}
                        for k, v in por_dia(intervalos, lambda i: i['inicio'], lambda i: i['minutos'])]

    # --- 5. Resumen general ---
    conteo = Counter(e[1] for e in eventos)
    resumen = {
        "total_tooltips": conteo[analitica.TOOLTIP],
        "total_pegados": conteo[analitica.PEGADO],
        "total_compilaciones": len(exitos) + len(errores),
        "total_errores": len(errores),
        "total_exitos": len(exitos),
        "total_sesiones": len(sesiones),
        "sesiones_sin_cierre": sum(1 for s in sesiones if not s['con_cierre']),
        "errores_por_tipo": dict(Counter(analitica.tipo_error(e[1]) for e in errores)),
        "guardados_por_origen": dict(Counter(
            analitica.origen_guardado(e[2]) for e in eventos if e[1] == analitica.GUARDADO)),
    }

    # --- 6. Acciones por tipo (para gráfica de pastel) ---
    acciones_resumen = [{"accion": a, "total": n} for a, n in conteo.most_common()]

    # --- 7. Lista de usuarios del grupo elegido para el filtro ---
    usuarios_list = list(estudiantes.values('id', 'name', 'username', 'grupo'))

    return Response({
        "tiempo_sesion_por_dia": tiempo_sesion,
        "errores_compilacion_por_dia": errores_compilacion,
        "exitos_compilacion_por_dia": exitos_compilacion,
        "tiempo_diagramas_por_dia": tiempo_diagramas,
        "resumen": resumen,
        "acciones_resumen": acciones_resumen,
        "usuarios": usuarios_list,
        "grupo": grupo,
        "sinteticos_excluidos": Usuario.objects.filter(grupo='sinteticos').count() if grupo == 'todos' else 0,
    })
