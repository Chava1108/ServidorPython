from django.contrib import admin
from django.urls import path
from core import views
from core import views_admin
from core import clases
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', views.welcome),

    # Subida de Archivos
    path('api/upload', views.upload_file),

    # --- CLASES ---
    path('api/clasesProyectId/<int:id>', views.get_clases_proyecto),
    path('api/proyecto/<int:id>/uml', views.uml_proyecto),  # GET: clases leídas del código para la vista UML
    path('api/clasesId', views.get_clase_id),
    path('api/clases', views.crear_clase), # POST (flujo anterior, clase vacía)
    path('api/clases/completa', clases.crear_clase_completa),  # POST: editor UML (vista previa y creación)
    path('api/clase/<int:id>', views.gestionar_clase_individual), # DELETE

    # --- ATRIBUTOS ---
    # POST: agregar (inyecta en archivo)
    path('api/atributos', views.gestionar_atributos),

    # --- FUNCIONES ---
    # POST: agregar (inyecta en archivo)
    path('api/funciones', views.gestionar_funciones),

    # --- HERENCIA ---
    # POST: agregar extends/herencia al archivo fuente
    path('api/herencia', views.agregar_herencia),

    # --- INFO COMPLETA DE CLASE (propios + heredados, desde archivos) ---
    path('api/clase-info/<int:id_clase>', views.obtener_info_completa_clase),
    path('api/clase-info/<int:id_clase>/codigo-funcion', views.obtener_codigo_funcion),

    # --- USUARIOS Y PROYECTOS ---
    # GET: lista, POST: crear
    path('api/usuario', views.gestionar_usuarios),  # GET, solo administradores
    path('api/usuario-disponible', views.usuario_disponible),
    
    path('api/proyecto/<int:id>', views.get_proyectos_usuario),
    path('api/proyectoIndividual', views.get_proyecto_individual),
    path('api/proyecto', views.crear_proyecto),

    path('api/clases/<int:id>/codigo', views.obtener_codigo_clase),
    path('api/archivos-proyecto/<int:proyecto_id>', views.listar_archivos_proyecto),
    path('api/leer-archivo', views.leer_archivo_fisico),
    path('api/compilar-proyecto', views.compilar_y_ejecutar_proyecto),
    path('api/guardar-archivo', views.guardar_archivo_cambios),
    
    # Estos ya lo tenían, se quedan igual
    path('api/login/', views.login_view, name='login'),
    path('api/cambiar-password', views.cambiar_password),  # POST con token: {password_actual, password_nueva}
    path('api/logout/', views.logout_view, name='logout'),
    path('api/register/', views.register_view, name='register'),
    path('api/tooltip-log', views.registrar_tooltip),
    path('api/dashboard-analytics/', views.dashboard_analytics),

    # --- EXÁMENES ---
    path('api/examenes/crear', views.crear_examen),
    path('api/examenes', views.listar_examenes),
    path('api/examenes/disponibles/<int:id_estudiante>', views.listar_examenes_disponibles),
    path('api/examenes/<int:id_examen>/estudiante', views.obtener_examen_estudiante),
    path('api/examenes/iniciar', views.iniciar_intento_examen),
    path('api/examenes/enviar', views.enviar_respuestas_examen),
    path('api/examenes/respuesta', views.guardar_respuesta_examen),  # POST: guarda cada respuesta al elegirla
    path('api/examenes/copia', views.registrar_copia_examen),  # POST: registro silencioso de copiado
    path('api/examenes/resultados/<int:id_intento>', views.resultados_examen_estudiante),

    # --- PANEL DE ADMINISTRACIÓN (token de administrador) ---
    path('api/admin/estudiantes', views_admin.estudiantes),
    path('api/admin/estudiantes/grupo', views_admin.asignar_grupo),
    path('api/admin/estudiantes/grupo-escolar', views_admin.asignar_grupo_escolar),
    path('api/admin/estudiantes/password-temporal', views_admin.password_temporal),  # POST {id}
    path('api/admin/grupos-escolares', views_admin.grupos_escolares),
    path('api/admin/examenes', views_admin.examenes),
    path('api/admin/examenes/<int:id_examen>', views_admin.examen_detalle),
    path('api/admin/examenes/<int:id_examen>/resultados', views_admin.resultados_examen),
    path('api/admin/intentos/<int:id_intento>', views_admin.intento_detalle),
    path('api/admin/ganancia', views_admin.ganancia_aprendizaje),
]

# Servir archivos media (imágenes) - funciona en desarrollo y producción
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)