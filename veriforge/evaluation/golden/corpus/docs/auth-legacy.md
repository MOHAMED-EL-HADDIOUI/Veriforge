<!-- updated_at: 2023-06-15 -->
# Legacy Authentication Notes

## Authentication
The payments service uses API key authentication.
Clients send the key in the X-Api-Key header on every request.
This mechanism predates the central identity provider rollout.
