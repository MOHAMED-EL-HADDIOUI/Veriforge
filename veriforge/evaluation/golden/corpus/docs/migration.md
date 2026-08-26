# Payments API Migration Guide

## From version 2 to version 3
Version 3 introduces the /v2/payments endpoint family.
The /v1/payments endpoints are deprecated in version 3.
Authentication now requires OAuth2 scopes instead of raw tokens.
Retry behavior changed because version 3 retries failed captures automatically.

## Migration steps
1. Obtain the new OAuth2 client credentials.
2. Switch the base URL from /v1 to /v2.
3. Enable idempotency keys on all mutating calls.
