"""Public read-only common catalog HTTP endpoint."""

from __future__ import annotations

from django.views.decorators.csrf import csrf_exempt

from apps.common.http import json_error, json_response

from . import services


@csrf_exempt
def common_catalog_view(request):
    if request.method != "GET":
        return json_error(405, "NOT_FOUND", "Method Not Allowed")
    known_revision = request.GET.get("knownRevision")
    return json_response(services.get_common_catalog(known_revision))
