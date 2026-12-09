# Roteiro da apresentação final (A3) — Live Demo

Fluxo exigido: **Commit → Testes/SAST → Build/Deploy → Visualização dos dados no Dashboard**.

> O caminho completo (PR + merge + tag + CD) leva de 10 a 15 minutos. Dispare o pipeline **no começo** da apresentação e explique a arquitetura e a segurança enquanto ele roda.

## 1. Preparação (antes da aula)

Na máquina que vai apresentar (com Docker Desktop aberto):

1. Runner self-hosted rodando (`./run.sh` na pasta `actions-runner`) e aparecendo como **Idle** em *Settings → Actions → Runners*.
2. Stack no ar, a partir de um clone atualizado da `main`:
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.observability.yml up -d --build
   ```
3. A versão atual (ex.: `v1.2.0`) já implantada pelo pipeline: o painel **Versão em execução** mostra `1.2.0`.
4. Gerador de tráfego rodando num terminal separado (deixe ligado durante toda a apresentação):
   ```bash
   bash scripts/gerar_trafego.sh 3600      # 1 hora; use APP_PORT=8000 antes se estiver no macOS
   ```
5. Abas abertas no navegador:
   - Grafana → dashboard **To-Do API - Observabilidade** (`http://localhost:3000`)
   - GitHub → aba **Actions**
   - GitHub → **Security → Code scanning**
   - README (diagramas de arquitetura e pipeline)

## 2. Demonstração (passo a passo)

### Passo 1 — A alteração no código (1 min)

```bash
git switch main && git pull
git switch -c feat/estatisticas-tarefas
```

Em `app.py`, logo depois da rota `list_tasks`:

```python
@app.route("/tasks/stats", methods=["GET"])
def task_stats():
    tasks = storage.list()
    done = sum(1 for t in tasks if t["done"])
    return jsonify({"total": len(tasks), "concluidas": done, "pendentes": len(tasks) - done}), 200
```

No fim de `tests/test_app.py`:

```python
def test_task_stats(client):
    client.post("/tasks", json={"title": "A"})
    client.post("/tasks", json={"title": "B", "done": True})
    response = client.get("/tasks/stats")
    assert response.status_code == 200
    assert response.get_json() == {"total": 2, "concluidas": 1, "pendentes": 1}
```

### Passo 2 — Commit e Pull Request (1 min)

```bash
git add app.py tests/test_app.py
git commit -m "feat: adiciona endpoint de estatísticas das tarefas"
git push -u origin feat/estatisticas-tarefas
```

Abrir o PR no GitHub. Mostrar os **3 jobs em paralelo**: *Build & Test*, *SAST (Bandit)* e *Trivy*.

### Passo 3 — Enquanto o CI roda (3–4 min)

- Diagrama do pipeline no README e as etapas de segurança (o que cada gate bloqueia).
- **Security → Code scanning**: relatórios do Bandit e do Trivy.
- Achados corrigidos (Flask, pytest, pip/setuptools da imagem) e o risco aceito B104.
- Grafana: tráfego, latência, erros 4xx gerados pelo script, CPU, memória e logs.

### Passo 4 — Merge e release (1 min)

A outra integrante aprova o PR (proteção da `main`), depois *Merge*:

```bash
git switch main && git pull
git tag v1.3.0
git push origin v1.3.0
```

### Passo 5 — CD (5–7 min)

Aba **Actions → CD**: CI → *Publicar imagem (GHCR)* → *Deploy em homologação* → *Deploy em produção (self-hosted)*.
Mostrar a imagem `1.3.0` em *Packages* e a *Release* `v1.3.0` criada.

### Passo 6 — Dashboard (2 min)

- **Versão em execução** muda de `1.2.0` para `1.3.0` sozinha.
- Gerar uso do endpoint novo:
  ```bash
  for i in $(seq 30); do curl -s localhost:5000/tasks/stats; echo; done   # troque a porta se usar APP_PORT
  ```
- O painel **Tráfego por endpoint** passa a mostrar `GET /tasks/stats`; os logs mostram `"version": "1.3.0"`.

### Passo 7 (bônus) — Incidente ao vivo (1 min)

```bash
docker compose stop db      # Taxa de erros (5xx) sobe, API no ar continua UP, logs ERROR aparecem
docker compose start db     # recupera em segundos
```

Liga com a análise de riscos (R6) e com os post-mortems do README.

## 3. Plano B

| Problema | O que fazer |
|----------|-------------|
| Runner self-hosted offline | Deploy manual da imagem publicada: `APP_IMAGE=ghcr.io/<usuario>/<repo> APP_VERSION=1.3.0 POSTGRES_PASSWORD=<a do .env> bash scripts/deploy.sh 1.3.0` (imagem pública no GHCR, ou `docker login ghcr.io` antes) |
| Pipeline demorando demais | Mostrar uma execução completa anterior (prints e a aba Actions) e seguir para o dashboard |
| Grafana sem dados | Conferir `http://localhost:9090/targets` (`todo-api` precisa estar UP) e se o gerador de tráfego usa a porta certa |
| Trivy bloqueou por CVE nova | Mostrar como evidência do gate funcionando; corrigir a versão ou registrar o risco aceito em `.trivyignore` |

## 4. Evidências (prints para a entrega)

- [ ] PR com os 3 checks verdes e checks obrigatórios na proteção da `main`
- [ ] Execução do CD completa (os 4 jobs) e o resumo *Produção atualizada*
- [ ] Security → Code scanning com as categorias `bandit`, `trivy-repositorio` e `trivy-imagem`
- [ ] Log do quality gate do Trivy e do Bandit
- [ ] Dashboard do Grafana com tráfego, erros, latência, CPU/memória e logs
- [ ] Painel *Versão em execução* antes e depois do deploy
- [ ] Prometheus → Targets com `todo-api` UP
- [ ] Incidente simulado (banco parado) aparecendo no painel de erros e nos logs
