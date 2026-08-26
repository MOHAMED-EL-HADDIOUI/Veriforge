# Payments Architecture

## Services
The payments service handles charges and refunds.
The notification service depends on payments service for receipt events.
The risk service depends on payments service for charge telemetry.
The jobs cluster runs background workers including the refund worker.

## Data stores
PostgreSQL 15 stores transactions.
Redis stores rate-limit counters and short-lived caches.
