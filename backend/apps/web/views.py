from django.http import JsonResponse

from apps.accounts.middleware import security_headers_view
from apps.accounts.views import home_page

home = home_page


@security_headers_view
def health(_request):
    return JsonResponse(
        {"ok": True, "service": "gymlog-api"},
        json_dumps_params={"ensure_ascii": False, "separators": (",", ":")},
    )
