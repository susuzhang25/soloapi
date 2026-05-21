"""SoloAPI Django Ninja API package.

- ``api``      – admin + user JSON endpoints (mounted at /api/)
- ``auth_api`` – login / register / setup-status  (mounted at /auth/)
"""

from ninja import NinjaAPI

api = NinjaAPI(
    title="SoloAPI Gateway",
    version="1.0",
    urls_namespace="soloapi-api",
    openapi_url="/openapi.json",
)

auth_api = NinjaAPI(
    title="SoloAPI Auth",
    version="1.0",
    urls_namespace="soloapi-auth",
    openapi_url=None,
)

# Import sub-modules so their @api.get / @auth_api.post decorators are executed.
from gateway.api import auth, admin, user  # noqa: E402, F401
