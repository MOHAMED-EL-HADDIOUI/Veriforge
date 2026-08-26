# Payments Service Runbook

## Overview
The payments service handles all charge and refund traffic for the storefront.
It uses OAuth2 bearer token authentication for inbound API calls.
The service is backed by PostgreSQL 15 and Redis for rate limiting.

## Troubleshooting refunds
If refunds stall, check the refund queue depth and the worker heartbeat.
Stalled workers should be restarted with the standard supervisor command.
The refund queue is named refund-queue-01 and lives on the jobs cluster.

## Deployment
Deploys run through the CI pipeline after tests pass.
The rollout strategy is blue-green with automatic rollback on error rate
above 1 percent for five minutes.
