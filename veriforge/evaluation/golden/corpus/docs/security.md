<!-- updated_at: 2025-03-10 -->
# Payments Service Security

## Authentication
The payments service uses OAuth2 bearer token authentication.
Tokens are issued by the central identity provider and expire after one hour.
All endpoints require a valid bearer token, and unauthenticated calls return a 401 status.
This supersedes the legacy API key authentication described in older notes.

## Secrets
API keys must never be committed to the repository.
Secrets live in the vault under the payments namespace.
