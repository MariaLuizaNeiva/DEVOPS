#!/usr/bin/env bash
# Gera tráfego contínuo na API para alimentar o dashboard do Grafana.
# Mistura requisições de sucesso (2xx) com erros de cliente propositais (404 e 400).
#
# Uso: scripts/gerar_trafego.sh [segundos]       (padrão: 600 = 10 minutos)
#      APP_PORT=8000 scripts/gerar_trafego.sh     (se a API estiver em outra porta)
set -uo pipefail

BASE_URL="${BASE_URL:-http://localhost:${APP_PORT:-5000}}"
DURATION="${1:-600}"
END=$((SECONDS + DURATION))
JSON='Content-Type: application/json'

echo ">> Gerando tráfego em ${BASE_URL} por ${DURATION}s (Ctrl+C para parar)"
while [ "${SECONDS}" -lt "${END}" ]; do
  # Ciclo completo de uma tarefa: cria, lê, atualiza e apaga
  ID="$(curl -s -X POST -H "${JSON}" -d '{"title":"tarefa da demo"}' "${BASE_URL}/tasks" \
        | sed -E 's/.*"id": ?([0-9]+).*/\1/')"
  curl -s -o /dev/null "${BASE_URL}/tasks"
  if [[ "${ID}" =~ ^[0-9]+$ ]]; then
    curl -s -o /dev/null "${BASE_URL}/tasks/${ID}"
    curl -s -o /dev/null -X PUT -H "${JSON}" -d '{"done":true}' "${BASE_URL}/tasks/${ID}"
    curl -s -o /dev/null -X DELETE "${BASE_URL}/tasks/${ID}"
  fi
  # Erros de cliente propositais (aparecem como 4xx no dashboard)
  curl -s -o /dev/null "${BASE_URL}/tasks/999999"
  curl -s -o /dev/null -X POST -H "${JSON}" -d '{}' "${BASE_URL}/tasks"
  printf '.'
  sleep 0.3
done
echo
echo ">> Fim da geração de tráfego"
