"""How the API documentation (OpenAPI) describes the two ways of authenticating."""
from drf_spectacular.extensions import OpenApiAuthenticationExtension


class JWTOrApiKeyScheme(OpenApiAuthenticationExtension):
    target_class = "apps.accounts.apikeys.JWTOrApiKeyAuthentication"
    name = ["jwtAuth", "apiKeyAuth"]

    def get_security_definition(self, auto_schema):
        return [
            {"type": "http", "scheme": "bearer", "bearerFormat": "JWT", "description": "A person's access token from /auth/login/."},
            {"type": "apiKey", "in": "header", "name": "X-API-Key", "description": "An organization API key (sk_...). `Authorization: Bearer sk_...` works too. Only on endpoints that accept keys."},
        ]

    def get_security_requirement(self, auto_schema):
        return [{"jwtAuth": []}, {"apiKeyAuth": []}]  # either one, not both
