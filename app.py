"""
API de Gerenciamento de Tarefas (To-Do List)
Flask + armazenamento em PostgreSQL (ou memória quando DATABASE_URL não está definida).

Observabilidade (Fase 3):
- /metrics expõe métricas no formato Prometheus (tráfego, erros, latência, CPU e memória).
- Cada requisição gera um log estruturado em JSON no stdout, coletado pelo Alloy e enviado ao Loki.
"""
import json
import logging
import os
import time

from flask import Flask, Response, abort, g, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, Info, generate_latest

from storage import create_storage

app = Flask(__name__)

# Versão da aplicação: injetada na imagem Docker no build (ARG APP_VERSION)
APP_VERSION = os.environ.get("APP_VERSION", "dev")


# ---------------------------------------------------------------------------
# Logs estruturados (JSON): um evento por linha, fácil de filtrar no Loki
# ---------------------------------------------------------------------------
class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "version": APP_VERSION,
        }
        payload.update(getattr(record, "fields", {}))
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


logger = logging.getLogger("todo-api")
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(JsonFormatter())
    logger.addHandler(_handler)


# ---------------------------------------------------------------------------
# Métricas Prometheus (os "4 sinais de ouro": tráfego, erros, latência, saturação)
# ---------------------------------------------------------------------------
REQUEST_COUNT = Counter(
    "http_requests_total",
    "Total de requisições HTTP recebidas",
    ["method", "endpoint", "status"],
)
REQUEST_LATENCY = Histogram(
    "http_request_duration_seconds",
    "Latência das requisições HTTP em segundos",
    ["method", "endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
APP_INFO = Info("app", "Informações da aplicação em execução")
APP_INFO.info({"version": APP_VERSION})
# CPU e memória do processo (process_cpu_seconds_total, process_resident_memory_bytes)
# já são exportadas automaticamente pelo prometheus_client.

storage = create_storage()


def _endpoint_label():
    """Usa a rota "modelo" (ex.: /tasks/<int:task_id>) para não criar uma série por ID."""
    return request.url_rule.rule if request.url_rule else "nao_mapeada"


@app.before_request
def start_timer():
    g.start_time = time.perf_counter()


@app.after_request
def record_request(response):
    if request.path == "/metrics":
        return response

    elapsed = time.perf_counter() - g.get("start_time", time.perf_counter())
    endpoint = _endpoint_label()
    REQUEST_LATENCY.labels(request.method, endpoint).observe(elapsed)
    REQUEST_COUNT.labels(request.method, endpoint, str(response.status_code)).inc()

    # /health é chamado pelo healthcheck do Docker a cada 10s: vira métrica, mas não polui os logs
    if request.path != "/health":
        if response.status_code >= 500:
            level = logging.ERROR
        elif response.status_code >= 400:
            level = logging.WARNING
        else:
            level = logging.INFO
        logger.log(
            level,
            "requisicao",
            extra={
                "fields": {
                    "method": request.method,
                    "path": request.path,
                    "endpoint": endpoint,
                    "status": response.status_code,
                    "duration_ms": round(elapsed * 1000, 2),
                }
            },
        )
    return response


@app.route("/metrics", methods=["GET"])
def metrics():
    """Endpoint lido pelo Prometheus a cada 5s."""
    return Response(generate_latest(), content_type=CONTENT_TYPE_LATEST)


@app.route("/health", methods=["GET"])
def health():
    """Health check: confirma que a aplicação e o armazenamento respondem."""
    if not storage.ping():
        return jsonify({"status": "unavailable"}), 503
    return jsonify({"status": "ok"}), 200


@app.route("/version", methods=["GET"])
def version():
    """Retorna a versão em execução (usada para evidenciar deploy e rollback)."""
    return jsonify({"version": APP_VERSION, "storage": storage.name}), 200


@app.route("/tasks", methods=["GET"])
def list_tasks():
    return jsonify(storage.list()), 200


@app.route("/tasks/<int:task_id>", methods=["GET"])
def get_task(task_id):
    task = storage.get(task_id)
    if task is None:
        abort(404, description="Tarefa não encontrada")
    return jsonify(task), 200


@app.route("/tasks", methods=["POST"])
def create_task():
    data = request.get_json(silent=True)

    if not data or "title" not in data or not str(data["title"]).strip():
        abort(400, description="O campo 'title' é obrigatório")

    task = storage.create(data["title"], data.get("done", False))
    return jsonify(task), 201


@app.route("/tasks/<int:task_id>", methods=["PUT"])
def update_task(task_id):
    data = request.get_json(silent=True) or {}
    task = storage.update(task_id, data.get("title"), data.get("done"))
    if task is None:
        abort(404, description="Tarefa não encontrada")
    return jsonify(task), 200


@app.route("/tasks/<int:task_id>", methods=["DELETE"])
def delete_task(task_id):
    if not storage.delete(task_id):
        abort(404, description="Tarefa não encontrada")
    return "", 204


@app.errorhandler(404)
def not_found(e):
    return jsonify({"error": str(e.description)}), 404


@app.errorhandler(400)
def bad_request(e):
    return jsonify({"error": str(e.description)}), 400


@app.errorhandler(500)
def internal_error(e):
    """Erro inesperado (ex.: banco fora do ar): resposta JSON e log com o stack trace."""
    original = getattr(e, "original_exception", None)
    logger.error("erro_interno", exc_info=original)
    return jsonify({"error": "Erro interno do servidor"}), 500


if __name__ == "__main__":
    # Escutar em todas as interfaces é necessário dentro do contêiner (achado B104 do Bandit, avaliado)
    app.run(host="0.0.0.0", port=5000)  # nosec B104
