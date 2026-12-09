#!/usr/bin/env bash
# Sobe a aplicação com a stack de observabilidade, gera tráfego (incluindo um incidente
# simulado) e confere, ponta a ponta, se métricas, logs e dashboard estão funcionando.
#
# Uso: bash scripts/verificar_observabilidade.sh
set -uo pipefail
cd "$(dirname "$0")/.."

COMPOSE="docker compose -f docker-compose.yml -f docker-compose.observability.yml"
FALHAS=0
ok()   { echo "  ✅ $*"; }
fail() { echo "  ❌ $*"; FALHAS=$((FALHAS + 1)); }
maior_que_zero() { python3 -c "import sys; sys.exit(0 if float(sys.argv[1] or 0) > 0 else 1)" "${1:-0}"; }

# --- .env com senhas aleatórias (só se ainda não existir) ---
if [ ! -f .env ]; then
  echo ">> Criando .env com senhas aleatórias"
  gen() { python3 -c 'import secrets, string; a = string.ascii_letters + string.digits; print("".join(secrets.choice(a) for _ in range(20)))'; }
  sed -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(gen)/" \
      -e "s/^GRAFANA_ADMIN_PASSWORD=.*/GRAFANA_ADMIN_PASSWORD=$(gen)/" \
      -e "s/^APP_PORT=.*/APP_PORT=8000/" .env.example > .env
fi
set -a; . ./.env; set +a
API="http://localhost:${APP_PORT:-5000}"
GRAFANA="http://localhost:3000"
GAUTH="${GRAFANA_ADMIN_USER:-admin}:${GRAFANA_ADMIN_PASSWORD}"

# --- Subida do ambiente ---
echo ">> Subindo os contêineres (na primeira vez baixa as imagens: alguns minutos)"
if ! $COMPOSE up -d --build; then
  echo "❌ Falha ao subir o ambiente"; exit 1
fi

echo ">> Aguardando a API e o Grafana"
if curl -fsS -o /dev/null --retry 40 --retry-delay 3 --retry-all-errors "$API/health"; then
  ok "API respondendo em $API"
else
  fail "API não respondeu em $API"
fi
if curl -fsS -o /dev/null --retry 40 --retry-delay 3 --retry-all-errors "$GRAFANA/api/health"; then
  ok "Grafana no ar"
else
  fail "Grafana não respondeu"
fi

# --- Tráfego e incidente simulado ---
echo ">> Gerando tráfego por 60s (sucessos e erros 4xx)"
APP_PORT="${APP_PORT:-5000}" bash scripts/gerar_trafego.sh 60 >/dev/null

echo ">> Incidente simulado: banco fora do ar por 20s (erros 5xx)"
$COMPOSE stop db >/dev/null 2>&1
fim=$((SECONDS + 20))
while [ "$SECONDS" -lt "$fim" ]; do curl -s -o /dev/null "$API/tasks"; sleep 0.5; done
$COMPOSE start db >/dev/null 2>&1

echo ">> Recuperação: mais 30s de tráfego normal"
APP_PORT="${APP_PORT:-5000}" bash scripts/gerar_trafego.sh 30 >/dev/null
sleep 10   # espera mais uma coleta do Prometheus

# --- Verificações ---
echo ">> Verificando métricas (Prometheus)"
prom() {
  curl -s -G "http://localhost:9090/api/v1/query" --data-urlencode "query=$1" |
    python3 -c 'import sys, json; r = json.load(sys.stdin)["data"]["result"]; print(r[0]["value"][1] if r else "")' 2>/dev/null
}
up=$(prom 'up{job="todo-api"}')
total=$(prom 'sum(http_requests_total{job="todo-api"})')
erros=$(prom 'sum(http_requests_total{job="todo-api",status=~"5.."})')
p95=$(prom 'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{job="todo-api"}[5m])))')
mem=$(prom 'process_resident_memory_bytes{job="todo-api"}')
versao=$(curl -s -G "http://localhost:9090/api/v1/query" --data-urlencode 'query=app_info{job="todo-api"}' |
  python3 -c 'import sys, json; r = json.load(sys.stdin)["data"]["result"]; print(r[0]["metric"]["version"] if r else "")' 2>/dev/null)

[ "$up" = "1" ] && ok "Prometheus coletando /metrics da API" || fail "Prometheus não coleta a API (up=${up:-vazio})"
maior_que_zero "$total" && ok "Tráfego: ${total%.*} requisições registradas" || fail "Nenhuma requisição registrada"
maior_que_zero "$erros" && ok "Taxa de erros: ${erros%.*} respostas 5xx do incidente simulado" || fail "Erros 5xx do incidente não apareceram"
[ -n "$p95" ] && [ "$p95" != "NaN" ] && ok "Latência p95: ${p95}s" || fail "Latência p95 sem dados"
maior_que_zero "$mem" && ok "Memória da API: $((${mem%.*} / 1024 / 1024)) MB" || fail "Métricas de recursos (memória) ausentes"
[ -n "$versao" ] && ok "Versão exposta em app_info: $versao" || fail "Métrica app_info ausente"

echo ">> Verificando logs (Alloy -> Loki, consultado pelo Grafana)"
loki() {
  curl -s -u "$GAUTH" -G "$GRAFANA/api/datasources/proxy/uid/loki/loki/api/v1/query_range" \
    --data-urlencode "query=$1" --data-urlencode "limit=1000" \
    --data-urlencode "start=$(( $(date +%s) - 1800 ))000000000" |
    python3 -c 'import sys, json; d = json.load(sys.stdin); print(sum(len(s["values"]) for s in d["data"]["result"]))' 2>/dev/null
}
linhas=$(loki '{service="app"}')
linhas_erro=$(loki '{service="app"} | json | level="ERROR"')
maior_que_zero "$linhas" && ok "Loki recebeu ${linhas} linhas de log da API" || fail "Nenhum log da API no Loki"
maior_que_zero "$linhas_erro" && ok "Logs de erro (JSON, level=ERROR): ${linhas_erro}" || fail "Logs de erro não encontrados no Loki"

echo ">> Verificando o Grafana"
titulo=$(curl -s -u "$GAUTH" "$GRAFANA/api/dashboards/uid/todo-api" |
  python3 -c 'import sys, json; print(json.load(sys.stdin)["dashboard"]["title"])' 2>/dev/null)
[ -n "$titulo" ] && ok "Dashboard provisionado: $titulo" || fail "Dashboard não encontrado no Grafana"
via_grafana=$(curl -s -u "$GAUTH" -G "$GRAFANA/api/datasources/proxy/uid/prometheus/api/v1/query" \
  --data-urlencode 'query=up{job="todo-api"}' |
  python3 -c 'import sys, json; r = json.load(sys.stdin)["data"]["result"]; print(r[0]["value"][1] if r else "")' 2>/dev/null)
[ "$via_grafana" = "1" ] && ok "Grafana consulta o Prometheus" || fail "Grafana não consegue consultar o Prometheus"

# --- Tráfego contínuo para os gráficos continuarem se mexendo ---
nohup env APP_PORT="${APP_PORT:-5000}" bash scripts/gerar_trafego.sh 1800 >/dev/null 2>&1 &

echo
if [ "$FALHAS" -eq 0 ]; then
  echo "🎉 Tudo funcionando. Tráfego continua sendo gerado por 30 minutos."
else
  echo "⚠️  ${FALHAS} verificação(ões) falharam. Últimos logs:"
  $COMPOSE ps
  $COMPOSE logs --tail=15 alloy loki grafana app
fi
echo
echo "Grafana: aba PORTS -> porta 3000 -> ícone de globo. Usuário: ${GRAFANA_ADMIN_USER:-admin} (senha no arquivo .env)"
exit "$FALHAS"
