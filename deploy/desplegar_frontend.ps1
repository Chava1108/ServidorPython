<#
.SYNOPSIS
  Compila y despliega el frontend de POOGRAPH (Angular) al servidor de producción.

.DESCRIPTION
  1. Compila con "npm run build -- --configuration production" (se puede omitir con -OmitirBuild).
  2. Respalda /var/www/html en /var/www/respaldos/frontend_<fecha>.tgz.
  3. Copia la compilación nueva y verifica que Nginx sirva el index.html nuevo.
     Si la verificación falla, restaura automáticamente el respaldo.

.EXAMPLE
  .\deploy\desplegar_frontend.ps1
  .\deploy\desplegar_frontend.ps1 -OmitirBuild   # usa el dist/tesis ya compilado
#>
param(
    [string]$Servidor = "root@169.58.110.211",
    [string]$Llave = "$env:USERPROFILE\.ssh\poograph_vps",
    [switch]$OmitirBuild
)

$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
$Frontend = Join-Path $Repo "frontend"
$Dist = Join-Path $Frontend "dist\tesis"
$Fecha = Get-Date -Format "yyyyMMdd_HHmmss"
$Paquete = Join-Path $env:TEMP "poograph_frontend_$Fecha.tgz"
$ScriptRemoto = Join-Path $env:TEMP "poograph_frontend_$Fecha.sh"
$SshOpts = @("-i", $Llave, "-o", "BatchMode=yes", "-o", "ConnectTimeout=15")

# 0. Avisar si hay cambios sin commit en el repositorio del frontend
$pendientes = git -C $Frontend status --porcelain -- src
if ($pendientes) {
    Write-Warning "Hay cambios sin commit en frontend/src:"
    $pendientes | ForEach-Object { Write-Host "   $_" }
    $r = Read-Host "¿Desplegar de todos modos? (s/n)"
    if ($r -ne "s") { exit 1 }
}

# 1. Compilar
if (-not $OmitirBuild) {
    Write-Host "> Compilando Angular (producción)..." -ForegroundColor Cyan
    Push-Location $Frontend
    try {
        # Mismo comando que se usa manualmente; '--' entre comillas para que PowerShell 5.1 lo pase a npm
        & npm run build '--' --configuration production
        if ($LASTEXITCODE -ne 0) { throw "La compilación falló; no se desplegó nada." }
    } finally { Pop-Location }
}
$Index = Join-Path $Dist "index.html"
if (-not (Test-Path $Index)) { throw "No existe $Index. Compila primero el frontend." }
$Bundle = [regex]::Match((Get-Content $Index -Raw), 'main\.[a-f0-9]+\.js').Value
if (-not $Bundle) { throw "index.html no hace referencia a un bundle main.*.js." }

# 2. Empaquetar
Write-Host "> Empaquetando $Dist ..." -ForegroundColor Cyan
& tar.exe -czf $Paquete -C $Dist .
if ($LASTEXITCODE -ne 0) { throw "No se pudo crear el paquete." }

$bash = @'
#!/bin/bash
set -uo pipefail
PAQ="$1"; FECHA="$2"; BUNDLE="$3"
HTML=/var/www/html
RESP=/var/www/respaldos/frontend_$FECHA.tgz

echo "> [1/3] Respaldando $HTML en $RESP ..."
mkdir -p /var/www/respaldos
tar -czf "$RESP" -C "$HTML" . || { echo "ERROR: no se pudo respaldar"; exit 1; }

restaurar() {
  echo "!! Restaurando la versión anterior..."
  rm -rf "$HTML"/* && tar -xzf "$RESP" -C "$HTML" && echo "  Versión anterior restaurada."
  exit 1
}

echo "> [2/3] Copiando la nueva compilación..."
tar -xzf "$PAQ" -C "$HTML" || restaurar

echo "> [3/3] Verificando..."
CODIGO=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1/)
SIRVE=$(curl -s http://127.0.0.1/ | grep -c "$BUNDLE")
JS=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1/$BUNDLE")
if [ "$CODIGO" != "200" ] || [ "$SIRVE" = "0" ] || [ "$JS" != "200" ]; then
  echo "  Nginx no sirve la versión nueva (index=$CODIGO, referencia=$SIRVE, bundle=$JS)."
  restaurar
fi
echo "  Nginx sirve $BUNDLE correctamente."

# Conservar solo los 10 respaldos más recientes
ls -t /var/www/respaldos/frontend_*.tgz 2>/dev/null | tail -n +11 | xargs -r rm -f
rm -f "$PAQ" "$0"
echo "DESPLIEGUE EXITOSO. Respaldo: $RESP"
'@
[IO.File]::WriteAllText($ScriptRemoto, ($bash -replace "`r`n", "`n"))

# 3. Enviar y ejecutar
Write-Host "> Enviando al servidor..." -ForegroundColor Cyan
& scp.exe -q @SshOpts $Paquete $ScriptRemoto "${Servidor}:/tmp/"
if ($LASTEXITCODE -ne 0) { throw "No se pudo copiar al servidor." }

& ssh.exe @SshOpts $Servidor "bash /tmp/$(Split-Path -Leaf $ScriptRemoto) /tmp/$(Split-Path -Leaf $Paquete) $Fecha $Bundle"
$codigo = $LASTEXITCODE

Remove-Item $Paquete, $ScriptRemoto -ErrorAction SilentlyContinue
if ($codigo -ne 0) {
    Write-Host "El despliegue NO se completó (ver mensajes anteriores)." -ForegroundColor Red
    exit $codigo
}
Write-Host "Frontend desplegado. Pide a los usuarios recargar la página (Ctrl+F5)." -ForegroundColor Green
