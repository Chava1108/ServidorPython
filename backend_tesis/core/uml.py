"""
Lectura de una clase Java o C++ para dibujarla como diagrama de clases UML.

A diferencia de utils.analizar_archivo_clase (que usa el diálogo «Ver clase»), aquí se extrae
lo que pide la notación UML: estereotipo («interface», «abstract»), parámetros, tipo de retorno,
métodos abstractos y estáticos, y las relaciones de generalización (extends) y realización
(implements). Siempre devuelve algo dibujable aunque el código del alumno no compile.
"""
import re

import javalang

NIVELES = ('public', 'protected', 'private')


def _miembros_vacios(nombre):
    return {'nombre': nombre, 'estereotipo': None, 'generaliza': [], 'realiza': [],
            'atributos': [], 'metodos': [], 'errores': []}


# ---------------------------------------------------------------------------
# Java
# ---------------------------------------------------------------------------
def _tipo_java(t):
    if t is None:
        return 'void'
    texto = t.name
    args = getattr(t, 'arguments', None)
    if args:
        partes = []
        for a in args:
            partes.append(_tipo_java(a.type) if getattr(a, 'type', None) else '?')
        texto += '<' + ', '.join(partes) + '>'
    sub = getattr(t, 'sub_type', None)
    if sub:
        texto += '.' + _tipo_java(sub)
    return texto + '[]' * len(getattr(t, 'dimensions', None) or [])


def _nivel_java(modificadores, por_defecto='package'):
    for n in NIVELES:
        if n in modificadores:
            return n
    return por_defecto


def leer_java(nombre, codigo):
    datos = _miembros_vacios(nombre)
    try:
        arbol = javalang.parse.parse(codigo)
    except Exception as e:   # código a medio escribir: rescatar lo posible con regex
        datos['errores'].append(f'El archivo no compila; el diagrama puede estar incompleto ({type(e).__name__}).')
        return _leer_java_regex(datos, codigo)

    tipos = list(arbol.types or [])
    tipo = next((t for t in tipos if t.name == nombre), tipos[0] if tipos else None)
    if tipo is None:
        return datos

    es_interfaz = isinstance(tipo, javalang.tree.InterfaceDeclaration)
    mods = set(tipo.modifiers or [])
    if es_interfaz:
        datos['estereotipo'] = 'interface'
        datos['generaliza'] = [e.name for e in (tipo.extends or [])]
    else:
        if isinstance(tipo, javalang.tree.EnumDeclaration):
            datos['estereotipo'] = 'enum'
        elif 'abstract' in mods:
            datos['estereotipo'] = 'abstract'
        if getattr(tipo, 'extends', None):
            datos['generaliza'] = [tipo.extends.name]
        datos['realiza'] = [i.name for i in (getattr(tipo, 'implements', None) or [])]

    for campo in tipo.fields:
        m = set(campo.modifiers or [])
        for d in campo.declarators:
            datos['atributos'].append({
                'nombre': d.name,
                'tipo': _tipo_java(campo.type) + '[]' * len(getattr(d, 'dimensions', None) or []),
                'nivel': 'public' if es_interfaz else _nivel_java(m),
                'estatico': 'static' in m or es_interfaz,
            })

    for metodo in tipo.methods:
        m = set(metodo.modifiers or [])
        sin_cuerpo = metodo.body is None
        datos['metodos'].append({
            'nombre': metodo.name,
            'parametros': ', '.join(f'{_tipo_java(p.type)}{"..." if p.varargs else ""} {p.name}'
                                    for p in metodo.parameters),
            'tipo': _tipo_java(metodo.return_type),
            'nivel': 'public' if es_interfaz and 'private' not in m else _nivel_java(m),
            'abstracto': 'abstract' in m or (es_interfaz and sin_cuerpo and 'static' not in m and 'default' not in m),
            'estatico': 'static' in m,
        })
    return datos


def _leer_java_regex(datos, codigo):
    codigo = _sin_comentarios(codigo)
    cab = re.search(r'\b(abstract\s+)?(class|interface)\s+(\w+)(?:\s*<[^>]*>)?'
                    r'(?:\s+extends\s+([\w\s,<>.]+?))?(?:\s+implements\s+([\w\s,<>.]+?))?\s*\{', codigo)
    if cab:
        es_interfaz = cab.group(2) == 'interface'
        datos['estereotipo'] = 'interface' if es_interfaz else ('abstract' if cab.group(1) else None)
        datos['generaliza'] = _nombres(cab.group(4))
        datos['realiza'] = _nombres(cab.group(5))
    for m in re.finditer(r'^\s*((?:(?:public|private|protected|static|final|abstract)\s+)*)'
                         r'([\w<>\[\],.? ]+?)\s+(\w+)\s*\(([^)]*)\)', codigo, re.MULTILINE):
        mods, tipo, nombre = m.group(1).split(), m.group(2).strip(), m.group(3)
        if tipo in ('new', 'return', 'else') or nombre in ('if', 'for', 'while', 'switch', 'catch'):
            continue
        datos['metodos'].append({'nombre': nombre, 'parametros': ' '.join(m.group(4).split()), 'tipo': tipo,
                                 'nivel': _nivel_java(mods), 'abstracto': 'abstract' in mods,
                                 'estatico': 'static' in mods})
    for m in re.finditer(r'^\s*((?:(?:public|private|protected|static|final)\s+)+)([\w<>\[\],.]+)\s+(\w+)\s*[;=]',
                         codigo, re.MULTILINE):
        mods = m.group(1).split()
        datos['atributos'].append({'nombre': m.group(3), 'tipo': m.group(2), 'nivel': _nivel_java(mods),
                                   'estatico': 'static' in mods})
    return datos


def _nombres(texto):
    if not texto:
        return []
    return [re.sub(r'<.*', '', n).strip() for n in _dividir(texto) if n.strip()]


# ---------------------------------------------------------------------------
# C++
# ---------------------------------------------------------------------------
def _sin_comentarios(codigo):
    codigo = re.sub(r'/\*.*?\*/', ' ', codigo, flags=re.DOTALL)
    return re.sub(r'//[^\n]*', '', codigo)


def _dividir(texto, sep=','):
    """Divide por comas que no estén dentro de <>, () o {}."""
    partes, actual, nivel = [], '', 0
    for ch in texto:
        if ch in '<({':
            nivel += 1
        elif ch in '>)}':
            nivel -= 1
        if ch == sep and nivel == 0:
            partes.append(actual)
            actual = ''
        else:
            actual += ch
    partes.append(actual)
    return partes


def _cierre(texto, inicio, abre='{', cierra='}'):
    """Índice del carácter que cierra el bloque abierto en texto[inicio]."""
    nivel = 0
    for i in range(inicio, len(texto)):
        if texto[i] == abre:
            nivel += 1
        elif texto[i] == cierra:
            nivel -= 1
            if nivel == 0:
                return i
    return len(texto) - 1


def _sentencias_cpp(cuerpo):
    """Recorre el cuerpo de la clase a nivel 0: (sección, texto de la declaración)."""
    seccion = None
    actual, i = '', 0
    while i < len(cuerpo):
        ch = cuerpo[i]
        if ch == '{':
            fin = _cierre(cuerpo, i)
            if '(' in actual:                      # cuerpo de un método: la declaración termina aquí
                yield seccion, actual
                actual = ''
                i = fin + 1
                continue
            actual += cuerpo[i:fin + 1]            # inicialización con llaves o tipo anidado
            i = fin + 1
            continue
        if ch == ';':
            yield seccion, actual
            actual = ''
        elif ch == ':' and re.fullmatch(r'\s*(public|private|protected)\s*', actual) \
                and cuerpo[i + 1:i + 2] != ':':
            seccion = actual.strip()
            yield seccion, None
            actual = ''
        else:
            actual += ch
        i += 1


def leer_cpp(nombre, codigo):
    datos = _miembros_vacios(nombre)
    codigo = _sin_comentarios(codigo)
    cab = (re.search(rf'\b(class|struct)\s+{re.escape(nombre)}\b([^{{;]*)\{{', codigo)
           or re.search(r'\b(class|struct)\s+(?:\w+)\b([^{;]*)\{', codigo))
    if not cab:
        datos['errores'].append('No se encontró la declaración de la clase.')
        return datos

    bases = cab.group(2).split(':', 1)[1] if ':' in cab.group(2) else ''
    for b in _dividir(bases):
        limpio = re.sub(r'\b(public|protected|private|virtual)\b', '', b)
        limpio = re.sub(r'<.*', '', limpio).strip()
        if limpio:
            datos['generaliza'].append(limpio)

    inicio = cab.end() - 1
    cuerpo = codigo[inicio + 1:_cierre(codigo, inicio)]
    nivel = 'public' if cab.group(1) == 'struct' else 'private'
    for seccion, texto in _sentencias_cpp(cuerpo):
        if seccion:
            nivel = seccion
        if not texto:
            continue
        texto = ' '.join(texto.split())
        if not texto or re.match(r'^(friend|using|typedef|template|class|struct|enum|union)\b', texto):
            continue
        if '(' in texto:
            _metodo_cpp(datos, nombre, texto, nivel)
        else:
            _atributos_cpp(datos, texto, nivel)

    # C++ no tiene interfaces: una clase con algún método virtual puro (= 0) es abstracta,
    # que es como se nombra en el curso (p. ej. la clase base Automovil)
    if any(m['abstracto'] for m in datos['metodos']):
        datos['estereotipo'] = 'abstract'
    return datos


def _metodo_cpp(datos, nombre, texto, nivel):
    m = re.search(r'(operator\s*[^\s(]+|~?\w+)\s*\(', texto)
    if not m:
        return
    nombre_metodo = m.group(1)
    if nombre_metodo in (nombre, f'~{nombre}'):            # constructores y destructor
        return
    abre = m.end() - 1
    cierra = _cierre(texto, abre, '(', ')')
    previo, despues = texto[:m.start()], texto[cierra + 1:]
    palabras = previo.split()
    tipo = ' '.join(p for p in palabras if p not in ('virtual', 'static', 'inline', 'explicit', 'constexpr', 'friend'))
    if not tipo:                                            # una llamada o macro, no un método
        return
    datos['metodos'].append({
        'nombre': nombre_metodo,
        'parametros': ' '.join(texto[abre + 1:cierra].split()),
        'tipo': tipo.replace(' *', '*').replace(' &', '&'),
        'nivel': nivel,
        'abstracto': bool(re.search(r'=\s*0\s*$', despues.strip())),
        'estatico': 'static' in palabras,
    })


def _atributos_cpp(datos, texto, nivel):
    texto = re.sub(r'\{.*\}$', '', texto)                  # int x{0}
    palabras = texto.split()
    estatico = 'static' in palabras
    texto = re.sub(r'\b(static|mutable|inline|constexpr)\b', '', texto).strip()
    declaradores = _dividir(texto)
    primero = re.match(r'^(?P<tipo>.*?[\s*&])(?P<nombre>\w+)\s*(?P<arr>(\[[^\]]*\]\s*)*)(=.*)?$',
                       declaradores[0].strip())
    if not primero:
        return
    tipo_base = primero.group('tipo').strip()
    tipo_sin_ptr = tipo_base.rstrip('*& ')
    for i, d in enumerate(declaradores):
        m = primero if i == 0 else re.match(
            r'^(?P<ptr>[*&]*)\s*(?P<nombre>\w+)\s*(?P<arr>(\[[^\]]*\]\s*)*)(=.*)?$', d.strip())
        if not m:
            continue
        tipo = tipo_base if i == 0 else tipo_sin_ptr + m.group('ptr')
        datos['atributos'].append({
            'nombre': m.group('nombre'),
            'tipo': (tipo + (m.group('arr') or '').replace(' ', '')).replace(' *', '*').replace(' &', '&'),
            'nivel': nivel,
            'estatico': estatico,
        })


# ---------------------------------------------------------------------------
# Proyecto completo
# ---------------------------------------------------------------------------
def leer_clase(nombre, codigo, lenguaje):
    return leer_java(nombre, codigo) if lenguaje == 'java' else leer_cpp(nombre, codigo)


def relacionar(clases):
    """
    Deja solo relaciones entre clases del proyecto. Heredar de una «interface» (Java) se dibuja
    como realización; en C++ toda herencia es generalización.
    """
    por_nombre = {c['nombre']: c for c in clases}
    for c in clases:
        generaliza, realiza = [], [n for n in c['realiza'] if n in por_nombre]
        for padre in c['generaliza']:
            if padre not in por_nombre:
                continue
            es_interfaz = por_nombre[padre]['estereotipo'] == 'interface'
            if es_interfaz and c['estereotipo'] != 'interface':
                realiza.append(padre)
            else:
                generaliza.append(padre)
        c['generaliza'], c['realiza'] = generaliza, realiza
    return clases
