"""Idempotent demo data: stations, trains, layouts, fares, users and runs.

Reference rows (roles, classes, quotas, coach types, 6 Karnataka stations, train 16589)
come from the SQL schema file; this command only adds what is missing. It adds trains
12627, 16585, 16590 (the BGM -> SBC return of 16589) and the Udyan Express pair
11301/11302 (Mumbai CSMT - Pune - KSR Bengaluru, all 33 stops).
"""

from datetime import date, time, timedelta
from decimal import Decimal
from typing import Any

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from psycopg.types.range import Range

from apps.accounts.models import Role, User
from apps.catalog.models import (
    CoachType,
    FareRule,
    Station,
    Train,
    TrainCoachComposition,
    TrainRoute,
    TrainRunningDay,
)
from apps.catalog.services import ensure_berth_layout
from apps.core.enums import TrainType
from apps.inventory.models import ClassAvailability, Seat, SeatSegmentInventory, TrainRun
from apps.inventory.services import create_run, open_run

STATIONS = [
    ("MAJN", "Mangaluru Jn", "Mangaluru", "Karnataka", "SWR"),
    ("MYS", "Mysuru Jn", "Mysuru", "Karnataka", "SWR"),
    ("NDLS", "New Delhi", "New Delhi", "Delhi", "NR"),
    # Udyan Express (11301/11302) route, Mumbai CSMT - Pune - Solapur - Guntakal - KSR Bengaluru.
    ("CSMT", "Chhatrapati Shivaji Maharaj Terminus", "Mumbai", "Maharashtra", "CR"),
    ("DR", "Dadar", "Mumbai", "Maharashtra", "CR"),
    ("KYN", "Kalyan Jn", "Kalyan", "Maharashtra", "CR"),
    ("LNL", "Lonavla", "Lonavla", "Maharashtra", "CR"),
    ("PUNE", "Pune Jn", "Pune", "Maharashtra", "CR"),
    ("URI", "Uruli", "Uruli Kanchan", "Maharashtra", "CR"),
    ("DD", "Daund Jn", "Daund", "Maharashtra", "CR"),
    ("KWV", "Kurduvadi", "Kurduvadi", "Maharashtra", "CR"),
    ("SUR", "Solapur", "Solapur", "Maharashtra", "CR"),
    ("AKOR", "Akalkot Road", "Akkalkot", "Maharashtra", "CR"),
    ("DUD", "Dudhani", "Dudhani", "Maharashtra", "CR"),
    ("GUR", "Ganagapur Road", "Ganagapur", "Karnataka", "CR"),
    ("KLBG", "Kalaburagi", "Kalaburagi", "Karnataka", "CR"),
    ("SDB", "Shahabad", "Shahabad", "Karnataka", "CR"),
    ("WADI", "Wadi Jn", "Wadi", "Karnataka", "CR"),
    ("NW", "Nalwar", "Nalwar", "Karnataka", "SCR"),
    ("YG", "Yadgir", "Yadgir", "Karnataka", "SCR"),
    ("SADP", "Saidapur", "Saidapur", "Karnataka", "SCR"),
    ("KSN", "Krishna", "Krishna", "Karnataka", "SCR"),
    ("RC", "Raichur", "Raichur", "Karnataka", "SCR"),
    ("MALM", "Mantralayam Road", "Mantralayam", "Andhra Pradesh", "SCR"),
    ("AD", "Adoni", "Adoni", "Andhra Pradesh", "SCR"),
    ("GTL", "Guntakal Jn", "Guntakal", "Andhra Pradesh", "SCR"),
    ("ATP", "Anantapur", "Anantapur", "Andhra Pradesh", "SCR"),
    ("DMM", "Dharmavaram Jn", "Dharmavaram", "Andhra Pradesh", "SCR"),
    ("SSPN", "Sri Sathya Sai Prasanthi Nilayam", "Puttaparthi", "Andhra Pradesh", "SCR"),
    ("PKD", "Penukonda", "Penukonda", "Andhra Pradesh", "SWR"),
    ("HUP", "Hindupur", "Hindupur", "Andhra Pradesh", "SWR"),
    ("GBD", "Gauribidanur", "Gauribidanur", "Karnataka", "SWR"),
    ("DBU", "Doddaballapur", "Doddaballapur", "Karnataka", "SWR"),
    ("YNK", "Yelahanka Jn", "Bengaluru", "Karnataka", "SWR"),
    ("BNC", "Bengaluru Cantonment", "Bengaluru", "Karnataka", "SWR"),
]

# train_no, name, type, source, dest, stops: (seq, station, arr, dep, day_offset, km, platform)
TRAINS: list[tuple[str, str, str, str, str, list[tuple[Any, ...]]]] = [
    (
        "12627",
        "Karnataka Express",
        TrainType.SUPERFAST,
        "SBC",
        "NDLS",
        [
            (1, "SBC", None, time(19, 20), 0, 0, "3"),
            (2, "DVG", time(0, 5), time(0, 7), 1, 262, "1"),
            (3, "UBL", time(3, 40), time(3, 50), 1, 405, "2"),
            (4, "NDLS", time(6, 10), None, 3, 2354, "8"),
        ],
    ),
    (
        "16585",
        "Mangaluru Express",
        TrainType.MAIL_EXPRESS,
        "SBC",
        "MAJN",
        [
            (1, "SBC", None, time(21, 15), 0, 0, "2"),
            (2, "YPR", time(21, 33), time(21, 35), 0, 6, "4"),
            (3, "MAJN", time(8, 30), None, 1, 352, "1"),
        ],
    ),
    (
        # Return working of 16589, so BGM/UBL/DVG -> SBC journeys exist.
        "16590",
        "Rani Chennamma Express",
        TrainType.MAIL_EXPRESS,
        "BGM",
        "SBC",
        [
            (1, "BGM", None, time(21, 0), 0, 0, "1"),
            (2, "LD", time(22, 13), time(22, 15), 0, 52, "1"),
            (3, "UBL", time(23, 45), time(23, 55), 0, 130, "2"),
            (4, "DVG", time(2, 10), time(2, 12), 1, 273, "1"),
            (5, "YPR", time(7, 0), time(7, 2), 1, 529, "3"),
            (6, "SBC", time(7, 30), None, 1, 535, "1"),
        ],
    ),
    (
        # Timetable as published by Indian Railways (via erail.in, Nov 2026); daily.
        "11301",
        "Udyan Express",
        TrainType.MAIL_EXPRESS,
        "CSMT",
        "SBC",
        [
            (1, "CSMT", None, time(7, 55), 0, 0, "17"),
            (2, "DR", time(8, 7), time(8, 10), 0, 9, "10"),
            (3, "KYN", time(8, 42), time(8, 45), 0, 54, "4"),
            (4, "LNL", time(10, 33), time(10, 35), 0, 128, "1"),
            (5, "PUNE", time(11, 40), time(11, 45), 0, 192, "3"),
            (6, "URI", time(12, 13), time(12, 15), 0, 220, "2"),
            (7, "DD", time(12, 55), time(13, 0), 0, 267, "3"),
            (8, "KWV", time(14, 13), time(14, 15), 0, 376, "3"),
            (9, "SUR", time(15, 35), time(15, 40), 0, 455, "1"),
            (10, "AKOR", time(16, 11), time(16, 13), 0, 490, "1"),
            (11, "DUD", time(16, 35), time(16, 37), 0, 518, "1"),
            (12, "GUR", time(16, 58), time(17, 0), 0, 541, "2"),
            (13, "KLBG", time(17, 30), time(17, 35), 0, 568, "2"),
            (14, "SDB", time(17, 58), time(18, 0), 0, 594, "3"),
            (15, "WADI", time(18, 30), time(18, 35), 0, 605, "2"),
            (16, "NW", time(18, 49), time(18, 50), 0, 618, "1"),
            (17, "YG", time(19, 8), time(19, 10), 0, 644, "3"),
            (18, "SADP", time(19, 24), time(19, 25), 0, 667, "3"),
            (19, "KSN", time(19, 40), time(19, 50), 0, 687, "2"),
            (20, "RC", time(20, 13), time(20, 15), 0, 712, "2"),
            (21, "MALM", time(20, 43), time(20, 45), 0, 740, "1"),
            (22, "AD", time(21, 18), time(21, 20), 0, 781, "1"),
            (23, "GTL", time(22, 15), time(22, 25), 0, 833, "3"),
            (24, "ATP", time(23, 28), time(23, 30), 0, 919, "1"),
            (25, "DMM", time(0, 35), time(0, 40), 1, 952, "2"),
            (26, "SSPN", time(1, 10), time(1, 12), 1, 985, "2"),
            (27, "PKD", time(1, 30), time(1, 31), 1, 1005, "1"),
            (28, "HUP", time(1, 55), time(1, 57), 1, 1043, "3"),
            (29, "GBD", time(2, 14), time(2, 15), 1, 1066, "3"),
            (30, "DBU", time(2, 50), time(2, 51), 1, 1105, "3"),
            (31, "YNK", time(3, 14), time(3, 15), 1, 1126, "1"),
            (32, "BNC", time(5, 8), time(5, 9), 1, 1148, "1"),
            (33, "SBC", time(6, 0), None, 1, 1153, "4"),
        ],
    ),
    (
        # Return working of 11301; daily.
        "11302",
        "Udyan Express",
        TrainType.MAIL_EXPRESS,
        "SBC",
        "CSMT",
        [
            (1, "SBC", None, time(21, 5), 0, 0, "2"),
            (2, "BNC", time(21, 15), time(21, 17), 0, 5, "2"),
            (3, "YNK", time(21, 55), time(21, 57), 0, 27, "1"),
            (4, "DBU", time(22, 15), time(22, 16), 0, 48, "2"),
            (5, "GBD", time(22, 45), time(22, 46), 0, 87, "2"),
            (6, "HUP", time(23, 3), time(23, 5), 0, 111, "2"),
            (7, "PKD", time(23, 31), time(23, 32), 0, 148, "3"),
            (8, "SSPN", time(23, 55), time(23, 57), 0, 168, "2"),
            (9, "DMM", time(0, 25), time(0, 30), 1, 201, "1"),
            (10, "ATP", time(0, 58), time(1, 0), 1, 235, "1"),
            (11, "GTL", time(2, 25), time(2, 30), 1, 302, "1"),
            (12, "AD", time(3, 13), time(3, 15), 1, 372, "3"),
            (13, "MALM", time(3, 48), time(3, 50), 1, 413, "2"),
            (14, "RC", time(4, 13), time(4, 15), 1, 441, "3"),
            (15, "KSN", time(4, 30), time(4, 40), 1, 466, "2"),
            (16, "SADP", time(4, 59), time(5, 0), 1, 486, "3"),
            (17, "YG", time(5, 28), time(5, 30), 1, 510, "3"),
            (18, "NW", time(5, 58), time(6, 0), 1, 535, "1"),
            (19, "WADI", time(7, 5), time(7, 10), 1, 549, "3"),
            (20, "SDB", time(7, 22), time(7, 23), 1, 559, "1"),
            (21, "KLBG", time(7, 52), time(7, 55), 1, 585, "3"),
            (22, "GUR", time(8, 20), time(8, 22), 1, 612, "1"),
            (23, "DUD", time(8, 53), time(8, 55), 1, 635, "2"),
            (24, "AKOR", time(9, 14), time(9, 15), 1, 663, "2"),
            (25, "SUR", time(10, 55), time(11, 0), 1, 698, "1"),
            (26, "KWV", time(12, 0), time(12, 2), 1, 777, "2"),
            (27, "DD", time(14, 25), time(14, 30), 1, 886, "2"),
            (28, "URI", time(15, 13), time(15, 15), 1, 933, "1"),
            (29, "PUNE", time(16, 5), time(16, 10), 1, 962, "3"),
            (30, "LNL", time(17, 23), time(17, 25), 1, 1025, "2"),
            (31, "KYN", time(18, 52), time(18, 55), 1, 1100, "7"),
            (32, "DR", time(19, 42), time(19, 45), 1, 1144, "12"),
            (33, "CSMT", time(20, 15), None, 1, 1153, "16"),
        ],
    ),
]

#: coach_label, class_code (position is the list order)
COMPOSITION = [
    ("S1", "SL"), ("S2", "SL"), ("S3", "SL"), ("S4", "SL"),
    ("B1", "3A"), ("B2", "3A"), ("A1", "2A"),
]  # fmt: skip

# class -> (base_per_km, reservation_fee, superfast_charge, tatkal_pct, tatkal_min, tatkal_max, gst)
CLASS_FARE = {  # noqa: E501
    "SL": (
        Decimal("0.5500"),
        Decimal("20"),
        Decimal("30"),
        Decimal("30"),
        Decimal("100"),
        Decimal("200"),
        Decimal("0"),
    ),  # noqa: E501
    "3A": (
        Decimal("1.4500"),
        Decimal("40"),
        Decimal("45"),
        Decimal("30"),
        Decimal("300"),
        Decimal("400"),
        Decimal("5"),
    ),  # noqa: E501
    "2A": (
        Decimal("2.0500"),
        Decimal("50"),
        Decimal("45"),
        Decimal("30"),
        Decimal("400"),
        Decimal("500"),
        Decimal("5"),
    ),  # noqa: E501
}
TYPE_FACTOR = {
    TrainType.RAJDHANI: Decimal("1.30"), TrainType.SHATABDI: Decimal("1.25"),
    TrainType.VANDE_BHARAT: Decimal("1.40"), TrainType.DURONTO: Decimal("1.20"),
    TrainType.SUPERFAST: Decimal("1.10"), TrainType.MAIL_EXPRESS: Decimal("1.00"),
    TrainType.PASSENGER: Decimal("0.60"), TrainType.GARIB_RATH: Decimal("0.80"),
    TrainType.HUMSAFAR: Decimal("1.05"),
}  # fmt: skip
SUPERFAST_TYPES = {
    TrainType.SUPERFAST, TrainType.RAJDHANI, TrainType.SHATABDI,
    TrainType.DURONTO, TrainType.VANDE_BHARAT,
}  # fmt: skip

# email, username, role, full_name, gender, mobile, password
USERS = [
    ("admin@rail.test", "admin", "ADMIN", "Admin User", "M", "9000000001", "Admin@123"),
    ("ops@rail.test", "ops", "OPS", "Ops User", "F", "9000000002", "Ops@12345"),
    ("clerk@rail.test", "clerk", "CLERK", "Counter Clerk", "M", "9000000003", "Clerk@123"),
    ("p1@rail.test", "p1", "PASSENGER", "Passenger One", "M", "9000000011", "Pass@123"),
    ("p2@rail.test", "p2", "PASSENGER", "Passenger Two", "F", "9000000012", "Pass@123"),
    ("p3@rail.test", "p3", "PASSENGER", "Passenger Three", "T", "9000000013", "Pass@123"),
]  # fmt: skip


class Command(BaseCommand):
    """Seed demo data; safe to run repeatedly."""

    help = "Seed demo stations, trains, layouts, fares, users and runs (idempotent)."

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        """Run every seeding step in one transaction and print a summary."""
        self._stations()
        self._trains()
        self._layouts()
        self._compositions()
        self._fares()
        self._users()
        self._runs()
        self._summary()

    def _stations(self) -> None:
        for code, name, city, state, zone in STATIONS:
            Station.objects.get_or_create(
                station_code=code,
                defaults={"station_name": name, "city": city, "state": state, "zone_code": zone},
            )

    def _trains(self) -> None:
        for no, name, ttype, src, dst, stops in TRAINS:
            Train.objects.get_or_create(
                train_no=no,
                defaults={
                    "train_name": name,
                    "train_type": ttype,
                    "source_id": src,
                    "dest_id": dst,
                },
            )
            for seq, station, arr, dep, day, km, plat in stops:
                TrainRoute.objects.get_or_create(
                    train_id=no,
                    stop_seq=seq,
                    defaults={
                        "station_id": station, "arrival_time": arr, "departure_time": dep,
                        "day_offset": day, "distance_km": km, "platform_no": plat,
                    },
                )  # fmt: skip
            for weekday in range(1, 8):
                TrainRunningDay.objects.get_or_create(train_id=no, weekday=weekday)

    def _layouts(self) -> None:
        for coach_type in CoachType.objects.filter(travel_class_id__in=CLASS_FARE).select_related(
            "travel_class"
        ):
            ensure_berth_layout(coach_type)

    def _compositions(self) -> None:
        types = {ct.travel_class_id: ct for ct in CoachType.objects.all()}
        trains = ["16589", *(t[0] for t in TRAINS)]
        for train_no in trains:
            for position, (label, class_code) in enumerate(COMPOSITION, start=1):
                TrainCoachComposition.objects.get_or_create(
                    train_id=train_no,
                    coach_label=label,
                    defaults={"coach_type": types[class_code], "position_no": position},
                )

    def _fares(self) -> None:
        valid = Range(date(2026, 1, 1), None, "[)")
        for ttype in TrainType.values:
            factor = TYPE_FACTOR[TrainType(ttype)]
            for class_code, (km, fee, sf, pct, tmin, tmax, gst) in CLASS_FARE.items():
                for quota in ("GN", "TQ"):
                    if FareRule.objects.filter(
                        train_type=ttype, travel_class_id=class_code, quota_id=quota
                    ).exists():
                        continue
                    FareRule.objects.create(
                        train_type=ttype,
                        travel_class_id=class_code,
                        quota_id=quota,
                        base_per_km=(km * factor).quantize(Decimal("0.0001")),
                        reservation_fee=fee,
                        superfast_charge=sf if TrainType(ttype) in SUPERFAST_TYPES else 0,
                        tatkal_pct=pct if quota == "TQ" else 0,
                        tatkal_min=tmin if quota == "TQ" else 0,
                        tatkal_max=tmax if quota == "TQ" else 0,
                        gst_pct=gst,
                        valid_during=valid,
                    )

    def _users(self) -> None:
        roles = {r.role_code: r for r in Role.objects.all()}
        for email, username, role, name, gender, mobile, password in USERS:
            User.objects.get_or_create(
                email=email,
                defaults={
                    "username": username, "role": roles[role], "full_name": name,
                    "gender": gender, "mobile": mobile, "password": make_password(password),
                },
            )  # fmt: skip

    def _runs(self) -> None:
        today = timezone.localdate()
        for train in Train.objects.filter(train_no__in=["16589", *(t[0] for t in TRAINS)]):
            for offset in (7, 8):
                journey = today + timedelta(days=offset)
                if not TrainRun.objects.filter(train=train, journey_date=journey).exists():
                    create_run(train.train_no, journey)
        # Open seeded runs so they are searchable (Module 5 open_run is idempotent).
        for run_id in TrainRun.objects.filter(run_status="SCHEDULED").values_list(
            "run_id", flat=True
        ):
            open_run(run_id)

    def _summary(self) -> None:
        rows = [
            ("stations", Station.objects.count()),
            ("trains", Train.objects.count()),
            ("fare rules", FareRule.objects.count()),
            ("users", User.objects.count()),
            ("runs", TrainRun.objects.count()),
            ("seats", Seat.objects.count()),
            ("seat-segment rows", SeatSegmentInventory.objects.count()),
            ("class availability", ClassAvailability.objects.count()),
        ]
        self.stdout.write(f"{'table':<22}{'rows':>8}")
        for label, count in rows:
            self.stdout.write(f"{label:<22}{count:>8}")
