# Changelog

Este projeto segue [Versionamento Semântico](https://semver.org/lang/pt-BR/) (`MAJOR.MINOR.PATCH`).

## [1.2.0]
- Pipeline DevSecOps: SAST com Bandit e scan de dependências, Dockerfile, segredos e imagem com Trivy, com quality gates e relatórios na aba Security.
- Observabilidade: endpoint `/metrics` (Prometheus), logs estruturados em JSON, stack Prometheus + Loki + Alloy + Grafana e dashboard provisionado.
- Deploy em produção simulada via runner self-hosted, com rollback automático.
- Segurança: Flask 3.0.3 → 3.1.3 (CVE-2026-27205) e pytest 8.2.2 → 9.2.0 (CVE-2025-71176); imagem sem pip/setuptools e com correções do Debian aplicadas.

## [1.1.0]
- Release usada na simulação de falha e rollback automático para 1.0.0 (ver `docs/ROLLBACK.md`).

## [1.0.0]
- API de tarefas (CRUD) com persistência em PostgreSQL.
- Endpoints `/health` e `/version`.
- Imagem Docker multi-stage, com usuário não-root e healthcheck.
- Pipeline de CI (testes + build) e CD (publicação no GHCR + deploy em homologação).
