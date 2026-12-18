---
id: architecture/guardrails-and-nfr
title: Production Guardrails & FinOps NFRs
kind: canonical
status: draft
owns:
  - security-guardrails
  - data-residency
  - reliability-nfr
  - cost-model
code_refs: []
platform_refs: []
updated_at: "{{DATE}}"
---

# Production Guardrails & FinOps NFRs

[<- Context Index](../index.md)

> Mandatory pre-build checklist covering security, data residency, reliability, and FinOps.

## 1. AuthN / AuthZ & Tenant Isolation
- **Identity source:** {{IDENTITY_PROVIDER}}
- **Tenant / scope boundary:** {{TENANT_ISOLATION_RULE}}
- **Fail-closed behavior:** {{FAIL_CLOSED_RULE}}

## 2. Data Residency & PII / Compliance
- **Deployment region(s):** {{ALLOWED_REGIONS}}
- **External AI / font / third-party calls:** {{EXTERNAL_DATA_POLICY}}
- **PII / log redaction:** {{LOG_REDACTION_RULE}}

## 3. Secrets & Blast Radius
- **Secret storage & scoping:** Per-service secrets only; never share signing private keys across worker Lambdas (prefer KMS `Sign`).
- **Token / cursor secrets:** Loaded from Secrets Manager / SSM; no hardcoded fallback strings.

## 4. Edge Security (CSP / WAF / SSRF)
- **Browser headers:** Strict CSP, HSTS, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` on static/SPA origins.
- **Outbound HTTP / SSRF:** Centralized HTTP client with DNS-rebinding-safe IP validation (block private/loopback/link-local/metadata CIDRs).
- **Content upload / rendering:** Strict MIME allowlist; sanitize HTML/SVG or serve as attachment.

## 5. State, DB Partitioning & DLQ / Retry
- **DB access & GSI cardinality:** Avoid constant partition keys on high-write GSIs; shard or stream-offload audit logs.
- **DLQ & Streams:** Configure `onFailure` DLQ on event streams and SQS queues; enforce idempotency keys on mutating creates.
- **Log retention & alarms:** Explicit log retention policy and alarms on DLQ depth, 5xx, and throttles.

## 6. Cost Model & FinOps Budgets
- **Idle monthly baseline:** {{IDLE_COST_ESTIMATE}}
- **Unit operation cost:** {{PER_CALL_COST_ESTIMATE}}
- **Budget guardrails:** Tag `project={{PROJECT_SLUG}}` and attach an AWS Budget alarm with active subscriber before load tests.
