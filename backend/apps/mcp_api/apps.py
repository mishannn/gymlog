from django.apps import AppConfig


class McpApiConfig(AppConfig):
    name = "apps.mcp_api"
    label = "mcp_api"

    def ready(self) -> None:
        from apps.accounts.cleanup import register_cleanup_hook

        from .services import cleanup_user_mcp_data

        register_cleanup_hook(cleanup_user_mcp_data)
