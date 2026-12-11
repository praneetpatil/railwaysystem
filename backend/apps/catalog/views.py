"""Public catalogue endpoints (stations, search, availability, train detail, fare)."""

from dataclasses import asdict
from datetime import date as date_type
from typing import Any

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.models import Train
from apps.catalog.serializers import (
    AvailabilitySerializer,
    FareSerializer,
    JourneyParamsSerializer,
    SearchResultSerializer,
    StationSerializer,
    TrainDetailSerializer,
)
from apps.catalog.services.availability import AvailKey, get_availability_many
from apps.catalog.services.fare import quote_fare_for_run
from apps.catalog.services.search import attach_classes, autocomplete_stations, search_trains
from apps.core.exceptions import NotFound
from apps.inventory.models import ClassAvailability, TrainRun

P_FROM = OpenApiParameter("from", str, description="Boarding station code, e.g. SBC")
P_TO = OpenApiParameter("to", str, description="Destination station code, e.g. UBL")
P_CLASS = OpenApiParameter("class", str, description="Travel class, e.g. SL")
P_QUOTA = OpenApiParameter("quota", str, description="Quota, default GN")


class PublicView(APIView):
    """No authentication: a bad token must not break public search."""

    authentication_classes: tuple[Any, ...] = ()
    permission_classes = (AllowAny,)


def _params(request: Request, required: tuple[str, ...]) -> dict[str, Any]:
    """Validate query parameters (``from``/``to``/``class``/``quota`` map to ``*_code``)."""
    q = request.query_params
    raw = {
        "from_code": q.get("from"),
        "to_code": q.get("to"),
        "date": q.get("date"),
        "class_code": q.get("class"),
        "quota_code": q.get("quota"),
        "run_id": q.get("run_id"),
        "age": q.get("age"),
    }
    raw = {k: v for k, v in raw.items() if v not in (None, "")}
    ser = JourneyParamsSerializer(data=raw)
    ser.is_valid(raise_exception=True)
    data: dict[str, Any] = dict(ser.validated_data)
    missing = {name: ["This query parameter is required."] for name in required if name not in data}
    if missing:
        raise serializers.ValidationError(
            {{"from_code": "from", "to_code": "to", "class_code": "class"}.get(k, k): v
             for k, v in missing.items()}
        )  # fmt: skip
    for key in ("from_code", "to_code", "class_code", "quota_code"):
        if key in data:
            data[key] = data[key].upper()
    data.setdefault("quota_code", "GN")
    return data


class StationListView(PublicView):
    """Station autocomplete."""

    @extend_schema(
        parameters=[OpenApiParameter("q", str, description="Code prefix, name or city")],
        responses=StationSerializer(many=True),
        summary="Station autocomplete (max 10)",
    )
    def get(self, request: Request) -> Response:
        """Return up to 10 matching stations, exact code match first."""
        stations = autocomplete_stations(request.query_params.get("q", ""))
        return Response(StationSerializer(stations, many=True).data)


class TrainSearchView(PublicView):
    """Trains between two stations on a date."""

    @extend_schema(
        parameters=[
            P_FROM,
            P_TO,
            OpenApiParameter("date", OpenApiTypes.DATE, description="Journey date at boarding"),
            P_CLASS,
            P_QUOTA,
        ],
        responses=SearchResultSerializer(many=True),
        summary="Search trains with availability and fare per class",
    )
    def get(self, request: Request) -> Response:
        """Paginated search results."""
        p = _params(request, ("from_code", "to_code", "date"))
        on_date: date_type = p["date"]
        hits = search_trains(p["from_code"], p["to_code"], on_date)
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(hits, request, view=self) or []
        rows = attach_classes(page, p["quota_code"], p.get("class_code"))
        return paginator.get_paginated_response(SearchResultSerializer(rows, many=True).data)


class RunAvailabilityView(PublicView):
    """Availability of one run for a journey."""

    @extend_schema(
        parameters=[P_FROM, P_TO, P_CLASS, P_QUOTA],
        responses={200: AvailabilitySerializer(many=True)},
        summary="Segment-aware availability for a run",
    )
    def get(self, request: Request, run_id: str) -> Response:
        """Availability per class (or the one requested) for ``from -> to``."""
        run_pk = int(run_id)
        p = _params(request, ("from_code", "to_code"))
        try:
            run = TrainRun.objects.get(pk=run_pk)
        except TrainRun.DoesNotExist as exc:
            raise NotFound(f"Run {run_pk} not found.") from exc
        from_seq, to_seq = run.segment_range(p["from_code"], p["to_code"])
        classes = ClassAvailability.objects.filter(run_id=run_pk, quota_id=p["quota_code"])
        if "class_code" in p:
            classes = classes.filter(travel_class_id=p["class_code"])
        keys = [
            AvailKey(run_pk, c, p["quota_code"], from_seq, to_seq)
            for c in classes.order_by("travel_class_id").values_list("travel_class_id", flat=True)
        ]
        answers = get_availability_many(keys)
        return Response(
            {
                "run_id": run_pk,
                "from": p["from_code"],
                "to": p["to_code"],
                "quota": p["quota_code"],
                "classes": [
                    {"class_code": k.class_code, "availability": asdict(answers[k])} for k in keys
                ],
            }
        )


class TrainDetailView(PublicView):
    """Train with the full route."""

    @extend_schema(responses=TrainDetailSerializer, summary="Train and its route")
    def get(self, request: Request, train_no: str) -> Response:
        """Return the train and its ordered stops."""
        try:
            train = Train.objects.prefetch_related("stops__station").get(pk=train_no)
        except Train.DoesNotExist as exc:
            raise NotFound(f"Train {train_no} not found.") from exc
        return Response(TrainDetailSerializer(train).data)


class FareView(PublicView):
    """Fare breakup."""

    @extend_schema(
        parameters=[
            OpenApiParameter("run_id", int),
            P_FROM,
            P_TO,
            P_CLASS,
            P_QUOTA,
            OpenApiParameter("age", int, description="Accepted; children 5-11 pay full fare"),
        ],
        responses=FareSerializer,
        summary="Fare breakup for one passenger",
    )
    def get(self, request: Request) -> Response:
        """Fare for one passenger (age is accepted but does not change the amount)."""
        p = _params(request, ("run_id", "from_code", "to_code", "class_code"))
        quote = quote_fare_for_run(
            p["run_id"], p["from_code"], p["to_code"], p["class_code"], p["quota_code"]
        )
        return Response(FareSerializer(asdict(quote)).data)
