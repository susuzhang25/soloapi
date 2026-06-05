"""SoloAPI Django Ninja API package."""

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

# Import app routers/endpoints so decorators are executed.
from gateway.api import admin, admin_backup, admin_deployments, admin_logs, admin_settings, admin_sites, auth, user  # noqa: E402, F401

from apps.billing.api_admin import router as billing_admin_router  # noqa: E402
from apps.billing.api_user import router as billing_user_router  # noqa: E402
from apps.agents.api_admin import router as agents_admin_router  # noqa: E402
from apps.databases.api_workspace import router as databases_workspace_router  # noqa: E402
from apps.payment.api_admin import router as payment_admin_router  # noqa: E402
from apps.products.api_admin import router as products_admin_router  # noqa: E402
from apps.products.api_workspace import router as products_workspace_router  # noqa: E402
from apps.users.api_admin import router as users_admin_router  # noqa: E402

api.add_router("", billing_admin_router)
api.add_router("", billing_user_router)
api.add_router("", agents_admin_router)
api.add_router("", databases_workspace_router)
api.add_router("", payment_admin_router)
api.add_router("", products_admin_router)
api.add_router("", products_workspace_router)
api.add_router("", users_admin_router)
api.add_router("", admin_logs.router)
api.add_router("", admin_settings.router)
api.add_router("", admin_backup.router)
api.add_router("", admin_deployments.router)
api.add_router("", admin_sites.router)
