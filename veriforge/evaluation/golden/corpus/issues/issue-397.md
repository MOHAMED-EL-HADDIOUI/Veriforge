#397: Plan rollout for payments v3 migration

State: open

We need a rollout plan for the /v2 endpoints. Idempotency keys will be
mandatory for all mutating calls in version 3. Old /v1 clients keep
working until the deprecation window closes.
