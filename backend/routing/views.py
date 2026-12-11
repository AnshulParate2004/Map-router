import json
from urllib.parse import urlencode

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods

from routing.services.optimize import FuelPlanError
from routing.services.planner import plan_trip
from routing.services.providers import ExternalServiceError
from routing.services.stations import get_index


def _error(message: str, status: int) -> JsonResponse:
    return JsonResponse({"error": message}, status=status)


def _queries(request) -> tuple[str, str]:
    if request.method == "POST" and request.body:
        try:
            payload = json.loads(request.body.decode() or "{}")
        except json.JSONDecodeError as exc:
            raise QueryError("Request body must be JSON.") from exc
        if not isinstance(payload, dict):
            raise QueryError("Request body must be a JSON object.")
    elif request.method == "POST":
        payload = request.POST
    else:
        payload = request.GET
    start = payload.get("start") or payload.get("origin") or ""
    finish = payload.get("finish") or payload.get("end") or payload.get("destination") or ""
    start = str(start).strip()
    finish = str(finish).strip()
    if not start or not finish:
        raise QueryError("Provide both a start and a finish inside the United States.")
    if len(start) > 180 or len(finish) > 180:
        raise QueryError("Keep each location under 180 characters.")
    return start, finish


class QueryError(Exception):
    pass


@csrf_exempt
@require_http_methods(["GET", "POST"])
def route_api(request):
    try:
        start, finish = _queries(request)
        result = plan_trip(start, finish)
    except QueryError as exc:
        return _error(str(exc), 400)
    except FuelPlanError as exc:
        return _error(str(exc), 422)
    except ExternalServiceError as exc:
        return _error(str(exc), 400)
    except FileNotFoundError as exc:
        return _error(str(exc), 503)
    result["map_path"] = request.build_absolute_uri("/?" + urlencode({"start": start, "finish": finish}))
    return JsonResponse(result)


@require_GET
def health(request):
    try:
        index = get_index()
    except FileNotFoundError as exc:
        return _error(str(exc), 503)
    return JsonResponse(
        {
            "status": "ok",
            "station_count": len(index.stations),
            "source_csv": index.meta.get("source_csv"),
            "geocoder": index.meta.get("geocoder"),
        }
    )


@require_GET
def map_page(request):
    return render(
        request,
        "routing/map.html",
        {
            "start": request.GET.get("start", ""),
            "finish": request.GET.get("finish", ""),
        },
    )
