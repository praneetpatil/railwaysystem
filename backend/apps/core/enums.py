"""Python mirrors of every PostgreSQL enum type in schema ``rail`` (decision D3)."""

from django.db import models


class Gender(models.TextChoices):
    """gender_t."""

    M = "M"
    F = "F"
    T = "T"


class IdProof(models.TextChoices):
    """id_proof_t."""

    AADHAAR = "AADHAAR"
    PAN = "PAN"
    PASSPORT = "PASSPORT"
    VOTER_ID = "VOTER_ID"
    DL = "DL"


class TrainType(models.TextChoices):
    """train_type_t."""

    RAJDHANI = "RAJDHANI"
    SHATABDI = "SHATABDI"
    VANDE_BHARAT = "VANDE_BHARAT"
    DURONTO = "DURONTO"
    SUPERFAST = "SUPERFAST"
    MAIL_EXPRESS = "MAIL_EXPRESS"
    PASSENGER = "PASSENGER"
    GARIB_RATH = "GARIB_RATH"
    HUMSAFAR = "HUMSAFAR"


class Berth(models.TextChoices):
    """berth_t."""

    LB = "LB"
    MB = "MB"
    UB = "UB"
    SL = "SL"
    SU = "SU"
    WS = "WS"
    MS = "MS"
    AS = "AS"


class BerthPref(models.TextChoices):
    """berth_pref_t."""

    LB = "LB"
    MB = "MB"
    UB = "UB"
    SL = "SL"
    SU = "SU"
    WS = "WS"
    AS = "AS"
    NONE = "NONE"


class RunStatus(models.TextChoices):
    """run_status_t."""

    SCHEDULED = "SCHEDULED"
    OPEN = "OPEN"
    CHARTED = "CHARTED"
    DEPARTED = "DEPARTED"
    CANCELLED = "CANCELLED"


class SeatStatus(models.TextChoices):
    """seat_status_t."""

    AVAILABLE = "AVAILABLE"
    HELD = "HELD"
    BOOKED = "BOOKED"
    BLOCKED = "BLOCKED"


class RequestType(models.TextChoices):
    """request_type_t."""

    BOOK = "BOOK"
    CANCEL = "CANCEL"
    ENQUIRY = "ENQUIRY"


class Channel(models.TextChoices):
    """channel_t."""

    WEB = "WEB"
    COUNTER = "COUNTER"
    SIMULATOR = "SIMULATOR"


class RequestStatus(models.TextChoices):
    """request_status_t."""

    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    DONE = "DONE"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"


class HoldStatus(models.TextChoices):
    """hold_status_t."""

    ACTIVE = "ACTIVE"
    CONVERTED = "CONVERTED"
    EXPIRED = "EXPIRED"
    RELEASED = "RELEASED"


class BookingStatus(models.TextChoices):
    """booking_status_t."""

    CONFIRMED = "CONFIRMED"
    RAC = "RAC"
    WAITLISTED = "WAITLISTED"
    PARTIALLY_CANCELLED = "PARTIALLY_CANCELLED"
    CANCELLED = "CANCELLED"
    CHART_DROPPED = "CHART_DROPPED"


class PaxStatus(models.TextChoices):
    """pax_status_t."""

    CNF = "CNF"
    RAC = "RAC"
    WL = "WL"
    CAN = "CAN"


class QueueType(models.TextChoices):
    """queue_type_t."""

    RAC = "RAC"
    WL = "WL"


class PayMethod(models.TextChoices):
    """pay_method_t."""

    UPI = "UPI"
    CARD = "CARD"
    NETBANKING = "NETBANKING"
    WALLET = "WALLET"
    CASH = "CASH"


class PayStatus(models.TextChoices):
    """pay_status_t."""

    INITIATED = "INITIATED"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"
    REFUNDED = "REFUNDED"


class RefundStatus(models.TextChoices):
    """refund_status_t."""

    PENDING = "PENDING"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"


class TxnType(models.TextChoices):
    """txn_type_t."""

    HOLD = "HOLD"
    BOOK = "BOOK"
    CANCEL = "CANCEL"
    PROMOTE = "PROMOTE"
    EXPIRE = "EXPIRE"
    ROLLBACK = "ROLLBACK"


class LockStrategy(models.TextChoices):
    """lock_strategy_t."""

    GLOBAL = "GLOBAL"
    FINE_GRAINED = "FINE_GRAINED"
    PESSIMISTIC_2PL = "PESSIMISTIC_2PL"
    OPTIMISTIC = "OPTIMISTIC"


class Isolation(models.TextChoices):
    """isolation_t."""

    READ_COMMITTED = "READ_COMMITTED"
    REPEATABLE_READ = "REPEATABLE_READ"
    SERIALIZABLE = "SERIALIZABLE"


class TxnStatus(models.TextChoices):
    """txn_status_t."""

    BEGIN = "BEGIN"
    PREPARED = "PREPARED"
    COMMITTED = "COMMITTED"
    ABORTED = "ABORTED"


class AbortReason(models.TextChoices):
    """abort_reason_t."""

    DEADLOCK_VICTIM = "DEADLOCK_VICTIM"
    LOCK_TIMEOUT = "LOCK_TIMEOUT"
    VERSION_CONFLICT = "VERSION_CONFLICT"
    SERIALIZATION_FAILURE = "SERIALIZATION_FAILURE"
    PAYMENT_FAILED = "PAYMENT_FAILED"
    HOLD_EXPIRED = "HOLD_EXPIRED"
    NO_SEATS = "NO_SEATS"
    ERROR = "ERROR"


class Entity(models.TextChoices):
    """entity_t."""

    SEAT_SEGMENT = "SEAT_SEGMENT"
    HOLD = "HOLD"
    BOOKING = "BOOKING"
    PASSENGER = "PASSENGER"
    PAYMENT = "PAYMENT"
    QUEUE = "QUEUE"
    RUN = "RUN"


class LockEvent(models.TextChoices):
    """lock_event_t."""

    REQUEST = "REQUEST"
    GRANTED = "GRANTED"
    RELEASED = "RELEASED"
    TIMEOUT = "TIMEOUT"
    ABORTED = "ABORTED"


class DeadlockSrc(models.TextChoices):
    """deadlock_src_t."""

    APP_WAIT_FOR_GRAPH = "APP_WAIT_FOR_GRAPH"
    POSTGRES = "POSTGRES"


class Invariant(models.TextChoices):
    """invariant_t."""

    DOUBLE_BOOKING = "DOUBLE_BOOKING"
    CAPACITY_MISMATCH = "CAPACITY_MISMATCH"
    ORPHAN_HOLD = "ORPHAN_HOLD"
    WL_ORDER_BROKEN = "WL_ORDER_BROKEN"
    CNF_WITHOUT_SEAT = "CNF_WITHOUT_SEAT"


class Severity(models.TextChoices):
    """severity_t."""

    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class AlertSrc(models.TextChoices):
    """alert_src_t."""

    INVARIANT = "INVARIANT"
    DEADLOCK = "DEADLOCK"
    LATENCY = "LATENCY"
    HOLD_STUCK = "HOLD_STUCK"
    QUEUE_BACKLOG = "QUEUE_BACKLOG"
    SYSTEM = "SYSTEM"
