"""
Testes automatizados (unitários/integração) da API de Tarefas.
Executados automaticamente pelo pipeline de CI a cada push/PR.
Sem DATABASE_URL, a API usa armazenamento em memória (não precisa de banco no CI).
"""
import json
import logging

import pytest
from prometheus_client import REGISTRY

import app as app_module
from app import JsonFormatter, app, storage


@pytest.fixture(autouse=True)
def reset_state():
    """Garante que cada teste começa com o estado limpo."""
    storage.clear()
    yield
    storage.clear()


@pytest.fixture
def client():
    app.testing = True
    with app.test_client() as client:
        yield client


def _requests_total(method, endpoint, status):
    value = REGISTRY.get_sample_value(
        "http_requests_total", {"method": method, "endpoint": endpoint, "status": status}
    )
    return value or 0.0


def test_health_check(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_health_check_returns_503_when_storage_is_down(client, monkeypatch):
    monkeypatch.setattr(storage, "ping", lambda: False)
    response = client.get("/health")
    assert response.status_code == 503
    assert response.get_json() == {"status": "unavailable"}


def test_version_endpoint(client, monkeypatch):
    monkeypatch.setattr(app_module, "APP_VERSION", "1.2.3")
    response = client.get("/version")
    assert response.status_code == 200
    data = response.get_json()
    assert data["version"] == "1.2.3"
    assert data["storage"] == "memory"


def test_list_tasks_empty(client):
    response = client.get("/tasks")
    assert response.status_code == 200
    assert response.get_json() == []


def test_create_task(client):
    response = client.post("/tasks", json={"title": "Estudar CI/CD"})
    assert response.status_code == 201
    data = response.get_json()
    assert data["title"] == "Estudar CI/CD"
    assert data["done"] is False
    assert data["id"] == 1


def test_create_task_without_title_fails(client):
    response = client.post("/tasks", json={})
    assert response.status_code == 400
    assert "error" in response.get_json()


def test_get_task_by_id(client):
    created = client.post("/tasks", json={"title": "Ler artigo"}).get_json()
    response = client.get(f"/tasks/{created['id']}")
    assert response.status_code == 200
    assert response.get_json()["title"] == "Ler artigo"


def test_get_nonexistent_task_returns_404(client):
    response = client.get("/tasks/999")
    assert response.status_code == 404


def test_update_task(client):
    created = client.post("/tasks", json={"title": "Tarefa original"}).get_json()
    response = client.put(
        f"/tasks/{created['id']}", json={"title": "Tarefa atualizada", "done": True}
    )
    assert response.status_code == 200
    data = response.get_json()
    assert data["title"] == "Tarefa atualizada"
    assert data["done"] is True


def test_update_nonexistent_task_returns_404(client):
    response = client.put("/tasks/999", json={"done": True})
    assert response.status_code == 404


def test_delete_task(client):
    created = client.post("/tasks", json={"title": "Tarefa temporária"}).get_json()
    response = client.delete(f"/tasks/{created['id']}")
    assert response.status_code == 204

    response = client.get(f"/tasks/{created['id']}")
    assert response.status_code == 404


def test_delete_nonexistent_task_returns_404(client):
    response = client.delete("/tasks/999")
    assert response.status_code == 404


def test_list_tasks_after_creation(client):
    client.post("/tasks", json={"title": "Tarefa 1"})
    client.post("/tasks", json={"title": "Tarefa 2"})
    response = client.get("/tasks")
    assert response.status_code == 200
    assert len(response.get_json()) == 2


# ---------------------------------------------------------------------------
# Observabilidade (Fase 3)
# ---------------------------------------------------------------------------
def test_metrics_endpoint_exposes_prometheus_format(client):
    client.get("/tasks")
    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.content_type.startswith("text/plain")
    body = response.get_data(as_text=True)
    assert "http_requests_total" in body
    assert "http_request_duration_seconds_bucket" in body
    assert "app_info" in body


def test_requests_are_counted_by_route_template_and_status(client):
    before_ok = _requests_total("GET", "/tasks", "200")
    before_404 = _requests_total("GET", "/tasks/<int:task_id>", "404")

    client.get("/tasks")
    client.get("/tasks/12345")

    assert _requests_total("GET", "/tasks", "200") == before_ok + 1
    # A rota "modelo" evita uma série nova para cada ID consultado
    assert _requests_total("GET", "/tasks/<int:task_id>", "404") == before_404 + 1


def test_unknown_route_uses_fixed_label(client):
    before = _requests_total("GET", "nao_mapeada", "404")
    client.get("/rota-que-nao-existe")
    assert _requests_total("GET", "nao_mapeada", "404") == before + 1


def test_latency_is_recorded(client):
    labels = {"method": "GET", "endpoint": "/version"}
    before = REGISTRY.get_sample_value("http_request_duration_seconds_count", labels) or 0.0
    client.get("/version")
    after = REGISTRY.get_sample_value("http_request_duration_seconds_count", labels)
    assert after == before + 1


def test_metrics_endpoint_is_not_counted(client):
    client.get("/metrics")
    assert _requests_total("GET", "/metrics", "200") == 0.0


def test_app_info_exposes_version():
    value = REGISTRY.get_sample_value("app_info", {"version": app_module.APP_VERSION})
    assert value == 1.0


def test_unexpected_error_returns_json_500_and_is_counted(client, monkeypatch):
    def broken_list():
        raise RuntimeError("banco indisponível")

    monkeypatch.setattr(storage, "list", broken_list)
    # Em modo de teste o Flask repassa exceções; desligamos para exercitar o handler de produção
    monkeypatch.setitem(app.config, "PROPAGATE_EXCEPTIONS", False)
    before = _requests_total("GET", "/tasks", "500")

    response = client.get("/tasks")

    assert response.status_code == 500
    assert response.get_json() == {"error": "Erro interno do servidor"}
    assert _requests_total("GET", "/tasks", "500") == before + 1


def test_request_log_is_structured(client, caplog):
    caplog.set_level(logging.INFO, logger="todo-api")
    client.get("/tasks/777")

    record = next(r for r in caplog.records if r.getMessage() == "requisicao")
    assert record.levelno == logging.WARNING  # 4xx vira WARNING
    assert record.fields["status"] == 404
    assert record.fields["endpoint"] == "/tasks/<int:task_id>"
    assert record.fields["duration_ms"] >= 0


def test_json_formatter_outputs_valid_json():
    record = logging.LogRecord("todo-api", logging.INFO, __file__, 1, "requisicao", None, None)
    record.fields = {"status": 200, "path": "/tasks"}

    payload = json.loads(JsonFormatter().format(record))

    assert payload["level"] == "INFO"
    assert payload["message"] == "requisicao"
    assert payload["status"] == 200
    assert payload["version"] == app_module.APP_VERSION
