#!/usr/bin/env bash
# Construye el PDF de un informe: bash scripts/construir_informe.sh [avance2|final]   (requiere pandoc y wkhtmltopdf)
set -euo pipefail
export LANG=C.UTF-8 LC_ALL=C.UTF-8
DIR="${1:-final}"
cd "$(dirname "$0")/../docs/$DIR"
if grep -n "PENDIENTE" informe.md; then echo "AVISO: quedan marcas PENDIENTE (arriba)"; fi
pandoc informe.md -o informe.pdf --from markdown+pipe_tables --standalone --css estilo.css \
  --pdf-engine=wkhtmltopdf --pdf-engine-opt=--enable-local-file-access \
  --pdf-engine-opt=--margin-top --pdf-engine-opt=18mm --pdf-engine-opt=--margin-bottom --pdf-engine-opt=18mm \
  --pdf-engine-opt=--margin-left --pdf-engine-opt=20mm --pdf-engine-opt=--margin-right --pdf-engine-opt=20mm \
  --pdf-engine-opt=--footer-center --pdf-engine-opt="[page]" --pdf-engine-opt=--footer-font-size --pdf-engine-opt=8
echo "OK: docs/$DIR/informe.pdf"
