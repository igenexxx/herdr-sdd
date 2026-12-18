# Production Guardrails Matrix

Every repository context MUST address these six pillars in `context/architecture/guardrails-and-nfr.md` (verified by `CTX-013`):

1. **AuthN / AuthZ & Tenant Isolation (`authn-authz`):**
   - Single identity boundary, explicit scope/tenant check on every route and data query, no silent fallback to local/legacy auth in production deploys, break-glass restrictions.
2. **Data Residency & PII (`data-residency`):**
   - Allowed cloud regions (e.g. EU GDPR vs US), restriction on sending prompts/PII to external APIs or third-party CDNs (such as external fonts), zero sensitive payloads in info logs.
3. **Secrets & Blast Radius (`secrets`):**
   - Separate per-service secrets; never grant workers read access to signing private keys or cross-service master secrets (use KMS `Sign`); never hardcode cursor/signing fallback literals.
4. **Edge Security (`edge-security`):**
   - CloudFront/gateway security headers (`CSP`, `HSTS`, `X-Frame-Options`, `nosniff`), WAF on public endpoints, DNS-rebinding-safe SSRF protection for any URL fetcher, strict MIME/SVG sanitization.
5. **State, DB Partitioning & DLQ / Retry (`state-reliability`):**
   - High-cardinality partition keys on GSIs (no single-partition hotspots), `onFailure` DLQ on streams/queues, idempotency keys on creates, explicit log retention and CloudWatch alarms.
6. **Cost Model & FinOps (`finops`):**
   - Idle baseline cost, per-request unit cost, budget tags and active alarm subscribers before running scale tests.
