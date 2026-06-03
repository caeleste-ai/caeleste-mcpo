# Caeleste MCPO — Documentation

Caeleste MCPO is a permanent fork of [open-webui/mcpo](https://github.com/open-webui/mcpo) that adds production-grade observability, pluggable authentication, graceful config reload, env-variable expansion, Prometheus metrics, and an external plugin system — all opt-in via `MCPO_*` environment flags.

This documentation covers only the features added by this fork. For base mcpo usage (CLI flags, transport types, OAuth, config file format) see the [upstream README](../README.md).

---

## Sections

### Tutorials

Step-by-step learning guides for people new to the fork features.

- [Getting started with the Caeleste fork](tutorials/getting-started-fork.md)

### How-to guides

Goal-oriented recipes for specific tasks. Every guide assumes default-off behaviour unless stated otherwise.

- [Enable structlog JSON logging](how-to/enable-structlog.md)
- [Split health endpoints (`/healthz` / `/readyz`)](how-to/split-health-endpoints.md)
- [Enable environment-variable expansion in config](how-to/enable-env-expansion.md)
- [Enable graceful hot-reload](how-to/enable-graceful-reload.md)
- [Configure auth providers](how-to/configure-auth-providers.md)
- [Enable Prometheus metrics](how-to/enable-prometheus-metrics.md)
- [Write a plugin](how-to/write-a-plugin.md)
- [Integrate with Caeleste](how-to/integrate-with-caeleste.md)

### Reference

Precise descriptions of interfaces, env variables, and metric names.

- [Environment variables](reference/env-variables.md)
- [Auth provider API](reference/auth-provider-api.md)
- [Plugin API](reference/plugin-api.md)
- [Metrics catalog](reference/metrics-catalog.md)
- [Config schema](reference/config-schema.md)

### Explanation

Background reading on why things work the way they do.

- [Fork rationale](explanation/fork-rationale.md)
- [Graceful reload design](explanation/graceful-reload-design.md)
- [Auth provider design](explanation/auth-provider-design.md)
- [Plugin system design](explanation/plugin-system-design.md)

---

## Wave summary

| Wave | Priority | Feature |
|------|----------|---------|
| A | P0 | Pydantic/FastAPI OpenAPI compatibility fix |
| B | P4 | structlog structured logging + `/healthz`/`/readyz` |
| C | P3 | Environment-variable expansion in config files |
| D | P2 | Graceful route mount/unmount and hot-reload |
| E | P1 | Pluggable auth providers (env, file, http_callback) |
| F | P4 | Prometheus metrics (`/metrics`) |
| G | P5 | External plugin system via `mcpo.plugins` entry points |

All Wave B-G features default to **off** and are activated via `MCPO_*` env flags.
