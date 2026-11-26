<#
.SYNOPSIS
  Despliega el backend de POOGRAPH (Django) al servidor de producción.

.DESCRIPTION
  1. Empaqueta solo el código (core/, settings, urls, wsgi, manage.py, requirements.txt).
     Nunca envía codigos_fuente/, archivos/, venv/ ni .env.
  2. En el servidor: prueba el paquete en una copia temporal con "manage.py check".
     Si falla, se cancela sin tocar producción.
  3. Respalda el código actual y la base de datos en /var/www/respaldos/backend_<fecha>/.
  4. Aplica el código, reinicia poograph-backend y verifica que la API responda.
     Si la verificación falla, restaura automáticamente el respaldo.

.EXAMPLE
  .\deploy\desplegar_backend.ps1
  .\deploy\desplegar_backend.ps1 -InstalarDependencias -Migrar
#>
param(
    [string]$Servidor = "root@169.58.110.211",
    [string]$Llave = "$env:USERPROFILE\.ssh\poograph_vps",
    [switch]$InstalarDependencias,  # pip install -r requirements.txt
    [switch]$Migrar                 # python manage.py migrate
)

$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Repo "backend_tesis"
$Fecha = Get-Date -Format "yyyyMMdd_HHmmss"
$Paquete = Join-Path $env:TEMP "poograph_backend_$Fecha.tgz"
$ScriptRemoto = Join-Path $env:TEMP "poograph_backend_$Fecha.sh"
$SshOpts = @("-i", $Llave, "-o", "BatchMode=yes", "-o", "ConnectTimeout=15")

# Archivos que se despliegan (rutas relativas a backend_tesis/, iguales en el servidor)
$Archivos = @(
    "core", "manage.py", "requirements.txt",
    "backend_tesis/__init__.py", "backend_tesis/asgi.py", "backend_tesis/settings.py",
    "backend_tesis/urls.py", "backend_tesis/wsgi.py",
    "modelo/caracteristicas.py", "modelo/exportar_logs.py",
    "modelo/modelo_random_forest.py", "modelo/seleccion_caracteristicas.py"
)

# 0. Avisar si hay cambios sin commit (lo desplegado debe estar en git)
$pendientes = git -C $Repo status --porcelain -- backend_tesis
if ($pendientes) {
    Write-Warning "Hay cambios sin commit en backend_tesis:"
    $pendientes | ForEach-Object { Write-Host "   $_" }
    $r = Read-Host "¿Desplegar de todos modos? (s/n)"
    if ($r -ne "s") { exit 1 }
}

# 1. Empaquetar
Write-Host "> Empaquetando backend..." -ForegroundColor Cyan
& tar.exe -czf $Paquete -C $Backend --exclude=__pycache__ --exclude=*.pyc @Archivos
if ($LASTEXITCODE -ne 0) { throw "No se pudo crear el paquete." }

# 2. Script que se ejecuta en el servidor (se escribe con saltos de línea LF)
$bash = @'
#!/bin/bash
set -uo pipefail
PAQ="$1"; FECHA="$2"; DEPS="$3"; MIGRAR="$4"
REMOTO=/var/www/backend
PY=$REMOTO/venv/bin/python
RESP=/var/www/respaldos/backend_$FECHA
ARCHIVOS="core manage.py requirements.txt backend_tesis/__init__.py backend_tesis/asgi.py backend_tesis/settings.py backend_tesis/urls.py backend_tesis/wsgi.py modelo"
STAGE=/tmp/poograph_stage_$FECHA

falla() { echo "ERROR: $1"; rm -rf "$STAGE"; exit 1; }

echo "> [1/5] Probando el paquete en una copia temporal..."
mkdir -p "$STAGE/backend_tesis"
(cd $REMOTO && cp -r core manage.py requirements.txt modelo "$STAGE"/ && cp backend_tesis/*.py "$STAGE/backend_tesis/") || falla "no se pudo preparar la copia temporal"
tar -xzf "$PAQ" -C "$STAGE" || falla "paquete dañado"
(cd "$STAGE" && $PY manage.py check) || falla "manage.py check falló; producción NO se modificó"
rm -rf "$STAGE"

echo "> [2/5] Respaldando código y base de datos en $RESP ..."
mkdir -p "$RESP"
(cd $REMOTO && tar -czf "$RESP/codigo.tgz" $ARCHIVOS) || falla "no se pudo respaldar el código"
if mysqldump --single-transaction clases > "$RESP/clases.sql" 2>/dev/null; then
  gzip "$RESP/clases.sql"; echo "  Base de datos respaldada."
else
  rm -f "$RESP/clases.sql"; echo "  AVISO: no se pudo respaldar la base de datos (se continúa)."
fi

# Última migración aplicada antes del despliegue (para revertir la base si algo falla)
MIG_PREVIA=$(cd $REMOTO && $PY manage.py showmigrations core --plan 2>/dev/null | grep -F "[X]" | tail -1 | sed -E 's/.*core\.([^ ]+).*/\1/')
echo "  Migración actual de core: $MIG_PREVIA"

restaurar() {
  echo "!! Restaurando la versión anterior..."
  if [ "$MIGRAR" = "1" ] && [ -n "$MIG_PREVIA" ]; then
    # Con el código NUEVO aún en su lugar (conoce la reversa), regresar la base a la migración previa
    echo "  Revirtiendo migraciones hasta $MIG_PREVIA..."
    (cd $REMOTO && $PY manage.py migrate core "$MIG_PREVIA" --noinput) || echo "  AVISO: no se pudo revertir; restaura $RESP/clases.sql.gz"
  fi
  tar -xzf "$RESP/codigo.tgz" -C $REMOTO
  systemctl restart poograph-backend
  sleep 3
  systemctl is-active --quiet poograph-backend && echo "  Versión anterior restaurada y en ejecución."
  exit 1
}

echo "> [3/5] Aplicando el nuevo código..."
tar -xzf "$PAQ" -C $REMOTO || restaurar
find $REMOTO/core -name "__pycache__" -type d -prune -exec rm -rf {} + 2>/dev/null

if [ "$DEPS" = "1" ]; then
  echo "  Instalando dependencias..."
  $REMOTO/venv/bin/pip install -q -r $REMOTO/requirements.txt || restaurar
fi
if [ "$MIGRAR" = "1" ]; then
  echo "  Aplicando migraciones..."
  (cd $REMOTO && $PY manage.py migrate --noinput) || restaurar
else
  PEND=$(cd $REMOTO && $PY manage.py showmigrations --plan 2>/dev/null | grep -c "\[ \]")
  [ "$PEND" != "0" ] && echo "  AVISO: hay $PEND migraciones pendientes. Ejecuta de nuevo con -Migrar."
fi

echo "> [4/5] Reiniciando poograph-backend..."
systemctl restart poograph-backend
sleep 4

echo "> [5/5] Verificando..."
systemctl is-active --quiet poograph-backend || { echo "  El servicio no arrancó."; journalctl -u poograph-backend -n 20 --no-pager; restaurar; }
C1=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/)
C2=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1/api/examenes)
if [ "$C1" != "200" ] || [ "$C2" != "200" ]; then
  echo "  La API no respondió correctamente (gunicorn=$C1, nginx=$C2)."
  journalctl -u poograph-backend -n 20 --no-pager
  restaurar
fi
echo "  API OK (gunicorn=$C1, nginx=$C2)."

# Conservar solo los 10 respaldos más recientes
ls -dt /var/www/respaldos/backend_* 2>/dev/null | tail -n +11 | xargs -r rm -rf
rm -f "$PAQ" "$0"
echo "DESPLIEGUE EXITOSO. Respaldo: $RESP"
'@
[IO.File]::WriteAllText($ScriptRemoto, ($bash -replace "`r`n", "`n"))

# 3. Enviar y ejecutar
Write-Host "> Enviando al servidor..." -ForegroundColor Cyan
& scp.exe -q @SshOpts $Paquete $ScriptRemoto "${Servidor}:/tmp/"
if ($LASTEXITCODE -ne 0) { throw "No se pudo copiar al servidor." }

$deps = if ($InstalarDependencias) { "1" } else { "0" }
$mig = if ($Migrar) { "1" } else { "0" }
& ssh.exe @SshOpts $Servidor "bash /tmp/$(Split-Path -Leaf $ScriptRemoto) /tmp/$(Split-Path -Leaf $Paquete) $Fecha $deps $mig"
$codigo = $LASTEXITCODE

Remove-Item $Paquete, $ScriptRemoto -ErrorAction SilentlyContinue
if ($codigo -ne 0) {
    Write-Host "El despliegue NO se completó (ver mensajes anteriores)." -ForegroundColor Red
    exit $codigo
}
Write-Host "Backend desplegado correctamente." -ForegroundColor Green
