#!/bin/bash
# Respaldo diario de POOGRAPH: base de datos + código de los alumnos + imágenes de clases.
# Instalado en el servidor como /usr/local/bin/poograph-respaldo.sh y ejecutado por
# /etc/cron.d/poograph-respaldo todos los días a las 03:00 de México (10:00 en la hora del servidor, Europe/Berlin). Conserva los últimos 30 días.
#
# Restaurar la base de datos:  gunzip -c clases.sql.gz | mysql clases
# Restaurar los archivos:      tar -xzf archivos.tgz -C /var/www/backend
set -uo pipefail

DESTINO=/var/www/respaldos/diario
DIAS=30
FECHA=$(date +%Y%m%d_%H%M)
DIR="$DESTINO/$FECHA"
mkdir -p "$DIR"

if mysqldump --single-transaction --routines clases | gzip > "$DIR/clases.sql.gz"; then
  echo "$(date '+%F %T') base de datos OK ($(du -h "$DIR/clases.sql.gz" | cut -f1))"
else
  echo "$(date '+%F %T') ERROR al respaldar la base de datos" >&2
fi

if tar -czf "$DIR/archivos.tgz" -C /var/www/backend codigos_fuente archivos; then
  echo "$(date '+%F %T') archivos OK ($(du -h "$DIR/archivos.tgz" | cut -f1))"
else
  echo "$(date '+%F %T') ERROR al respaldar los archivos" >&2
fi

find "$DESTINO" -mindepth 1 -maxdepth 1 -type d -mtime +$DIAS -exec rm -rf {} +
