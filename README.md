# To-Do API — CI/CD, DevSecOps e Observabilidade

API REST de gerenciamento de tarefas em **Python/Flask + PostgreSQL**, entregue por um pipeline completo no **GitHub Actions**: testes automatizados, análise de segurança (SAST, dependências e contêiner), publicação de imagens versionadas no **GHCR**, deploy automático com **rollback** e monitoramento com **Prometheus, Loki e Grafana**.

| Fase | Entrega | Onde está |
|------|---------|-----------|
| A1 — CI | Trunk-Based, proteção da `main`, testes, pipeline de CI | [`ci.yml`](.github/workflows/ci.yml), [`tests/`](tests/) |
| A2 — IaC e CD | Dockerfile, Compose, publicação no GHCR, deploy, segredos, rollback | [`cd.yml`](.github/workflows/cd.yml), [`docs/ROLLBACK.md`](docs/ROLLBACK.md) |
| A3 — DevSecOps e Observabilidade | SAST, scans de vulnerabilidade, métricas, logs, dashboard Grafana | [seção 5](#5-pipeline-devsecops), [seção 6](#6-observabilidade-e-telemetria) |

---

## 1. Equipe e papéis

| Integrante | Papel | Contribuições |
|------------|-------|---------------|
| Maria Luiza Neiva | Operações / Infraestrutura | Estrutura do repositório e primeira versão do README; pipeline de CI e proteção da `main` (A1); Dockerfile, Docker Compose, CD com publicação no GHCR, gestão de segredos e rollback (A2); revisão e aprovação dos PRs |
| Gabriela Costa Dias | Desenvolvimento + Qualidade | Instrumentação da API (métricas e logs) e testes; pipeline DevSecOps com Bandit e Trivy; stack de observabilidade e dashboard no Grafana; deploy monitorado (A3) |

A documentação foi construída pelas duas: o README nasceu na Fase 1 e foi ampliado a cada entrega. Todo código entra na `main` por Pull Request revisado pela outra integrante.

---

## 2. Arquitetura da solução

```mermaid
flowchart LR
    U["Cliente HTTP<br/>(curl, gerar_trafego.sh)"]

    subgraph local["Docker Compose — projeto todo-api"]
        APP["API Flask + gunicorn<br/>porta 5000"]
        DB[("PostgreSQL 16")]
        PROM["Prometheus<br/>porta 9090"]
        ALLOY["Grafana Alloy<br/>(coletor de logs)"]
        LOKI["Loki<br/>(logs)"]
        GRAF["Grafana<br/>porta 3000"]
    end

    U -->|"REST /tasks"| APP
    APP -->|SQL| DB
    PROM -->|"lê /metrics a cada 5s"| APP
    ALLOY -->|"lê o stdout (JSON) dos contêineres"| APP
    ALLOY -->|envia logs| LOKI
    GRAF -->|consulta| PROM
    GRAF -->|consulta| LOKI
```

| Componente | Tecnologia | Função |
|------------|-----------|--------|
| API | Flask 3.1 + gunicorn (1 processo, 4 threads) | CRUD de tarefas, `/health`, `/version`, `/metrics` |
| Banco de dados | PostgreSQL 16 | Persistência (volume `pgdata`) |
| Métricas | Prometheus 3 + `prometheus-client` | Tráfego, erros, latência, CPU e memória |
| Logs | Logs JSON → Grafana Alloy → Loki 3 | Um evento estruturado por requisição |
| Dashboard | Grafana 12 (provisionado por código) | Os 4 sinais de ouro + logs |
| Registry | GitHub Container Registry (GHCR) | Imagens versionadas (`1.2.0`, `1.2`, `latest`) |
| CI/CD | GitHub Actions (runners GitHub + 1 self-hosted) | Build, testes, segurança, publicação e deploy |

Tudo é **infraestrutura como código**: Compose, configuração do Prometheus, do Alloy, fontes de dados e o próprio dashboard do Grafana estão versionados em [`observability/`](observability/).

---

## 3. Como executar localmente

### 3.1 Só a API, sem Docker (armazenamento em memória)

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements-dev.txt
python app.py                     # http://localhost:5000
python -m pytest --cov=app --cov-report=term-missing tests/
```

### 3.2 Ambiente completo: API + banco + observabilidade

Pré-requisito: Docker Desktop (ou Docker Engine + Compose v2).

```bash
cp .env.example .env    # defina POSTGRES_PASSWORD e GRAFANA_ADMIN_PASSWORD
                        # no macOS use APP_PORT=8000 (a 5000 é do AirPlay)
docker compose -f docker-compose.yml -f docker-compose.observability.yml up -d --build
```

| Serviço | Endereço |
|---------|----------|
| API | `http://localhost:5000` (ou a porta de `APP_PORT`) |
| Grafana | `http://localhost:3000` (usuário e senha do `.env`) → dashboard **To-Do API - Observabilidade** |
| Prometheus | `http://localhost:9090` (Status → Targets mostra `todo-api` como UP) |

Gerar tráfego para alimentar o dashboard (10 minutos; `Ctrl+C` para parar):

```bash
bash scripts/gerar_trafego.sh            # ou: APP_PORT=8000 bash scripts/gerar_trafego.sh
```

Simular uma falha (o painel de erros 5xx sobe) e a recuperação:

```bash
docker compose stop db     # API passa a responder 500/503
docker compose start db    # tudo volta ao normal
```

Encerrar: `docker compose -f docker-compose.yml -f docker-compose.observability.yml down` (com `-v` apaga também os dados).

### 3.3 Endpoints

| Método | Rota | Descrição |
|--------|------|-----------|
| GET | `/health` | Health check (inclui o banco) |
| GET | `/version` | Versão em execução |
| GET | `/metrics` | Métricas no formato Prometheus |
| GET | `/tasks` | Lista as tarefas |
| GET | `/tasks/<id>` | Busca uma tarefa |
| POST | `/tasks` | Cria uma tarefa (`{"title": "..."}`) |
| PUT | `/tasks/<id>` | Atualiza (`title`, `done`) |
| DELETE | `/tasks/<id>` | Remove |

---

## 4. Diagrama do pipeline

```mermaid
flowchart LR
    DEV["Commit em branch curta"] --> PRQ["Pull Request para main"]

    subgraph CI["CI — ci.yml (a cada PR e push na main)"]
        direction TB
        T["Build & Test<br/>pytest + cobertura<br/>build e smoke test da imagem"]
        S["SAST<br/>Bandit"]
        V["Trivy<br/>dependências, Dockerfile,<br/>segredos e imagem"]
    end

    PRQ --> CI
    CI -->|"todos verdes + revisão"| M["Merge na main"]
    M --> TAG["git tag vX.Y.Z"]

    subgraph CD["CD — cd.yml (a cada tag semântica)"]
        direction TB
        C["CI completo de novo"] --> P["Publica imagem no GHCR<br/>+ GitHub Release"]
        P --> H["Deploy em homologação<br/>smoke test + rollback automático"]
        H --> PRD["Deploy em produção<br/>runner self-hosted + rollback"]
    end

    TAG --> CD
    PRD --> G["Grafana<br/>versão nova no dashboard"]
```

| Etapa | Ferramenta | Bloqueia o pipeline quando… |
|-------|-----------|------------------------------|
| Testes unitários/integração | pytest + pytest-cov | qualquer teste falha |
| Validação de IaC | `docker compose config` | algum Compose está inválido |
| Smoke test da imagem | Docker + curl | `/health` ou `/metrics` não respondem |
| SAST | Bandit | achado de severidade **média ou alta** |
| Dependências (SCA) | Trivy `fs` | CVE **HIGH/CRITICAL** com correção disponível |
| Configuração (Dockerfile) | Trivy `misconfig` | má configuração HIGH/CRITICAL |
| Segredos no código | Trivy `secret` | credencial encontrada no repositório |
| Contêiner | Trivy `image` | CVE **HIGH/CRITICAL** com correção no SO ou nas bibliotecas |
| Deploy | `deploy.sh` + `smoke_test.sh` | a versão nova não fica saudável → **rollback automático** |

---

## 5. Pipeline DevSecOps

### 5.1 O que é analisado

- **SAST (Bandit)** — analisa o código Python em busca de padrões inseguros (SQL montado com strings, `eval`, senhas fixas, binds inseguros etc.).
- **SCA (Trivy fs)** — compara `requirements*.txt` com as bases de CVEs.
- **IaC (Trivy misconfig)** — boas práticas do `Dockerfile` (usuário não-root, healthcheck, tags fixas…).
- **Segredos (Trivy secret)** — procura chaves e tokens commitados por engano.
- **Contêiner (Trivy image)** — pacotes do Debian e bibliotecas Python dentro da imagem final.

Todos os relatórios são publicados em **Security → Code scanning** (formato SARIF), categorias `bandit`, `trivy-repositorio` e `trivy-imagem`. Os *quality gates* rodam em seguida e derrubam o pipeline: com um job vermelho, nem o merge (proteção de branch) nem a publicação da imagem (CD) acontecem.

### 5.2 Achados e correções feitas no A3

| Achado | Ferramenta | Severidade | Tratamento |
|--------|-----------|-----------|------------|
| Flask 3.0.3 — CVE-2026-27205 | Trivy fs | Baixa | Atualizado para 3.1.3 |
| pytest 8.2.2 — CVE-2025-71176 | Trivy fs | Moderada | Atualizado para 9.2.0 |
| pip 24.0 e setuptools 79.0.1 da imagem base (várias CVEs moderadas) | Trivy image | Moderada | Removidos da imagem final (não são usados em execução) |
| Pacotes do Debian desatualizados na imagem base | Trivy image | Variável | `apt-get upgrade` no build |
| B104 — servidor escutando em `0.0.0.0` (`app.py`) | Bandit | Média | **Risco aceito**: necessário dentro do contêiner; marcado com `# nosec B104` e justificativa |

Riscos aceitos de CVEs ficam em [`.trivyignore`](.trivyignore), sempre com justificativa, responsável e data de revisão.

### 5.3 Segredos e configurações

- Nenhuma senha no código: `.env` é ignorado pelo Git; só o modelo [`.env.example`](.env.example) é versionado.
- `POSTGRES_PASSWORD` e `GRAFANA_ADMIN_PASSWORD` não têm valor padrão no Compose: sem o segredo, o ambiente não sobe.
- No pipeline, a senha do banco vem de **GitHub Secrets** por *environment* (`staging` e `production`) e é mascarada nos logs.
- O acesso ao GHCR usa o `GITHUB_TOKEN` temporário do próprio Actions; cada job recebe só as permissões de que precisa (`permissions:`).
- Actions de terceiros sensíveis são fixadas pelo **hash do commit** e o Trivy por versão exata (ver riscos R2).

---

## 6. Observabilidade e telemetria

### 6.1 Métricas (Prometheus)

A API expõe `GET /metrics`, lido pelo Prometheus a cada 5 segundos.

| Métrica | Tipo | Para quê |
|---------|------|----------|
| `http_requests_total{method, endpoint, status}` | Counter | Tráfego e taxa de erros |
| `http_request_duration_seconds{method, endpoint}` | Histogram | Latência (p50, p95, p99) |
| `app_info{version}` | Info | Versão em execução (evidencia deploy e rollback) |
| `process_cpu_seconds_total`, `process_resident_memory_bytes` | Automáticas | Consumo de recursos |

O rótulo `endpoint` usa a rota modelo (`/tasks/<int:task_id>`), não a URL real, para não criar uma série nova a cada ID consultado.

### 6.2 Logs estruturados (Loki)

Cada requisição gera uma linha JSON no stdout:

```json
{"timestamp": "2026-12-09T10:15:02-0300", "level": "WARNING", "logger": "todo-api", "message": "requisicao", "version": "1.2.0", "method": "GET", "path": "/tasks/99", "endpoint": "/tasks/<int:task_id>", "status": 404, "duration_ms": 1.8}
```

2xx viram `INFO`, 4xx `WARNING`, 5xx `ERROR` (com o stack trace). O **Grafana Alloy** lê os logs dos contêineres do projeto pelo `docker.sock` e os envia ao **Loki**. Exemplos de consulta no Grafana (Explore → Loki):

```logql
{service="app"} | json | status >= 500
{service="app"} | json | duration_ms > 100
```

### 6.3 Dashboard (Grafana)

Provisionado automaticamente a partir de [`observability/grafana/dashboards/todo-api.json`](observability/grafana/dashboards/todo-api.json):

| Linha | Painéis | Sinal de ouro |
|-------|---------|---------------|
| Resumo | Versão em execução, API no ar, req/s, % de erros 5xx, latência p95, memória | todos |
| Tráfego | Requisições por endpoint e por status HTTP | Tráfego |
| Latência e erros | p50/p95/p99 e % de respostas 4xx e 5xx | Latência, Erros |
| Recursos | CPU e memória do processo da API | Saturação |
| Logs | Volume de logs por nível e os logs em tempo real | — |

---

## 7. Branches, commits e proteção da `main`

- **Trunk-Based Development**: `main` sempre deployável; branches curtas (`feat/…`, `fix/…`) integradas por PR.
- **Conventional Commits**: `feat:`, `fix:`, `test:`, `ci:`, `docs:`, `chore:`.
- **Proteção da `main`** (*Settings → Branches*): PR obrigatório com 1 aprovação, branch atualizada e os checks obrigatórios **Build & Test**, **SAST (Bandit)** e **Vulnerabilidades - dependências e contêiner (Trivy)**.

---

## 8. Versionamento e rollback

Releases por **tag semântica** (`vMAJOR.MINOR.PATCH`). Cada tag gera a imagem `ghcr.io/<usuario>/<repo>:X.Y.Z`, uma GitHub Release e o deploy. Os dois ambientes têm **rollback automático**: se o smoke test da versão nova falhar, a versão anterior é reimplantada sem rebuild (as imagens são imutáveis). Há também o workflow **Rollback manual**. Detalhes e a simulação documentada: [`docs/ROLLBACK.md`](docs/ROLLBACK.md). O roteiro da demonstração está em [`docs/ROTEIRO_DEMO.md`](docs/ROTEIRO_DEMO.md).

---

## 9. Análise de riscos

| # | Risco | Prob. | Impacto | Mitigação adotada |
|---|-------|-------|---------|-------------------|
| R1 | Dependência com vulnerabilidade conhecida chega à produção | Média | Alto | Trivy fs + image com gate HIGH/CRITICAL; versões fixadas em `requirements.txt` |
| R2 | Ferramenta do pipeline comprometida (ataque de cadeia de suprimentos) | Baixa | Crítico | Em 19/03/2026 as tags do `trivy-action`/`setup-trivy` foram trocadas por código que roubava credenciais (GHSA-69fq-xp46-6x23). Fixamos a action pelo **hash do commit** e o Trivy por versão exata, nunca `latest`; permissões mínimas por job |
| R3 | Senha vazada no repositório | Média | Alto | `.env` fora do Git, GitHub Secrets por environment, Trivy `secret` no CI |
| R4 | Deploy de versão defeituosa | Média | Alto | Homologação antes da produção, smoke test (`/health` + versão esperada) e rollback automático |
| R5 | Runner self-hosted executar código de terceiros (repositório público) | Baixa | Alto | Só o job de deploy em produção usa o runner; PRs de colaboradores externos precisam de aprovação manual; runner removido após a apresentação |
| R6 | Banco de dados indisponível | Baixa | Alto | `/health` retorna 503, healthcheck do Docker, painel de erros 5xx e logs `ERROR` com stack trace |
| R7 | Falhas sem visibilidade (descobertas pelo usuário) | Média | Médio | Métricas dos 4 sinais de ouro + logs centralizados no Grafana |
| R8 | `/metrics` exposto publicamente | Média | Baixo | Aceito no ambiente de demonstração; em produção real ficaria só na rede interna |
| R9 | Teste instável (flaky) bloqueando entregas | Média | Médio | Retries com `--retry-all-errors` nos smoke tests (ver post-mortem 2) |

---

## 10. Post-mortems (formato blameless)

### Post-mortem 1 — Pipeline quebrado na `main` (09/09/2026)

| | |
|---|---|
| **Resumo** | Um push direto na `main` quebrou o CI: os testes não conseguiam importar o módulo `app`. |
| **Linha do tempo** | 07:48 — push na `main`, CI falha · 07:55 — correção `2c35db7` · 07:55 — CI verde (~7 min de `main` quebrada) |
| **Causa raiz** | O CI chamava `pytest` direto; nesse modo a pasta do projeto não entra no `sys.path` e `import app` falha. `python -m pytest` inclui a pasta atual. |
| **Por que chegou na `main`?** | A proteção da branch ainda não estava ativa: o push não passou por PR nem por checks obrigatórios. |
| **Correção** | Comando trocado para `python -m pytest`. |
| **Ações preventivas** | Proteção da `main` ativada no mesmo dia (PR de teste `feature/teste-protecao`); hoje há 3 checks obrigatórios antes de qualquer merge. |

### Post-mortem 2 — Smoke test instável bloqueando o PR da Fase 2 (03/11/2026)

| | |
|---|---|
| **Resumo** | O CI do PR `feat/fase2-cd` falhou no smoke test do contêiner, embora a aplicação estivesse correta. |
| **Linha do tempo** | 17:05 — CI do PR falha · 17:09 — correção `86b8006` · 17:09 — CI verde |
| **Causa raiz** | O `curl` só repetia a tentativa em caso de *conexão recusada*. Durante a subida do contêiner ocorrem outros erros transitórios (conexão aceita e encerrada antes de o gunicorn ficar pronto), que derrubavam o teste na primeira tentativa. |
| **Impacto** | PR bloqueado por ~4 minutos; nada defeituoso chegou à `main` (o gate funcionou). |
| **Correção** | `--retry-all-errors` e 15 tentativas, no CI e em `scripts/smoke_test.sh`. |
| **Lições** | Testes instáveis corroem a confiança no pipeline; health checks devem tolerar a inicialização. |

### Simulação — Release defeituosa v1.1.0 (04/11/2026)

Falha **provocada** (variável `SIMULATE_FAILURE=true`) para validar o rollback: o smoke test da v1.1.0 falhou, o pipeline reimplantou a v1.0.0 automaticamente e marcou a release como falha. Evidências e passo a passo em [`docs/ROLLBACK.md`](docs/ROLLBACK.md).

---

## 11. Estrutura do repositório

```
├── app.py                          # API Flask + métricas + logs JSON
├── storage.py                      # PostgreSQL / memória
├── tests/test_app.py               # 22 testes (API, métricas, erros, logs)
├── Dockerfile                      # Multi-stage, não-root, endurecido
├── docker-compose.yml              # API + PostgreSQL
├── docker-compose.observability.yml# Prometheus, Loki, Alloy, Grafana
├── observability/
│   ├── prometheus/prometheus.yml
│   ├── alloy/config.alloy
│   └── grafana/{provisioning,dashboards}/
├── scripts/
│   ├── deploy.sh · smoke_test.sh   # deploy e validação
│   └── gerar_trafego.sh            # carga para a demo
├── .github/workflows/
│   ├── ci.yml                      # testes + SAST + Trivy
│   ├── cd.yml                      # GHCR + homologação + produção
│   └── rollback.yml                # rollback manual
├── docs/ROLLBACK.md · docs/ROTEIRO_DEMO.md
├── .trivyignore · .env.example · CHANGELOG.md
```
