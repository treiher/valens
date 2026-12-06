from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from datetime import date, datetime
from functools import cache, singledispatch, wraps
from http import HTTPStatus
from typing import Any
from urllib.parse import urlsplit

from flask import Blueprint, current_app, jsonify, make_response, request, session
from flask.typing import ResponseReturnValue
from sqlalchemy import Table, delete, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError, NoResultFound
from sqlalchemy.orm import selectinload
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    base64url_to_bytes,
    options_to_json_dict,
    parse_authentication_credential_json,
    parse_registration_credential_json,
)
from webauthn.helpers.exceptions import (
    InvalidAuthenticationResponse,
    InvalidJSONStructure,
    InvalidRegistrationResponse,
)
from webauthn.helpers.structs import (
    AttestationConveyancePreference,
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from valens import database as db, login_link, version
from valens.aaguid import AAGUID_NAMES
from valens.limits import (
    ASSISTANCE_IDS,
    CATEGORY_IDS,
    EQUIPMENT_IDS,
    FORCE_IDS,
    HEIGHT_MAX,
    HEIGHT_MIN,
    INTENSITY_MAX,
    INTENSITY_MIN,
    LATERALITY_IDS,
    MEASUREMENT_MAX,
    MEASUREMENT_MIN,
    MEASUREMENT_RESOLUTION,
    MEASUREMENT_SIDE_IDS,
    MECHANIC_IDS,
    MUSCLE_IDS,
    REPS_MAX,
    ROUNDS_MAX,
    ROUNDS_MIN,
    RPE_MAX,
    RPE_MIN,
    RPE_RESOLUTION,
    SIDE_IDS,
    SIDES_COMBINED,
    SIDES_IDS,
    SKINFOLD_MAX,
    SKINFOLD_MIN,
    STIMULUS_MAX,
    STIMULUS_MIN,
    TEMPO_PHASES_MAX,
    TIME_MAX,
    WEEKDAY_MAX,
    WEEKDAY_MIN,
    WEIGHT_MAX,
    WEIGHT_RESOLUTION,
)
from valens.models import (
    BodyFat,
    BodyWeight,
    DataVersion,
    Exercise,
    ExerciseEquipment,
    ExerciseMuscle,
    LoginLink,
    Passkey,
    Period,
    Role,
    Routine,
    RoutineActivity,
    RoutinePart,
    RoutineSection,
    ScheduleRotation,
    ScheduleRotationRoutine,
    ScheduleSlot,
    Sex,
    User,
    Workout,
    WorkoutElement,
    WorkoutExerciseMeasurement,
    WorkoutExerciseNote,
    WorkoutRest,
    WorkoutSet,
)

bp = Blueprint("api", __name__, url_prefix="/api")

REGISTRATION_CHALLENGE_KEY = "webauthn_registration_challenge"
AUTHENTICATION_CHALLENGE_KEY = "webauthn_authentication_challenge"

# Largest integer storable in an SQLite `INTEGER` column
MAX_ID = 2**63 - 1


class DeserializationError(Exception):
    pass


@singledispatch
def to_dict(
    model: object, exclude: list[str] | None = None, include: list[str] | None = None
) -> dict[str, object]:
    return model_to_dict(model, exclude, include)


@to_dict.register
def _(model: Exercise) -> dict[str, object]:
    return {
        **model_to_dict(model),
        "muscles": [
            to_dict(m, exclude=["user_id", "exercise_id"])
            for m in sorted(model.muscles, key=lambda x: x.muscle_id)
        ],
        "equipment": sorted(e.equipment for e in model.equipment),
    }


@to_dict.register
def _(model: Routine) -> dict[str, object]:
    return {
        **model_to_dict(model),
        "sections": [to_dict(s) for s in sorted(model.sections, key=lambda x: x.position)],
    }


@to_dict.register
def _(model: RoutineSection) -> dict[str, object]:
    return {
        **model_to_dict(model, exclude=["id", "routine_id"]),
        "parts": [to_dict(p) for p in sorted(model.parts, key=lambda x: x.position)],
    }


@to_dict.register
def _(model: RoutineActivity) -> dict[str, object]:
    return {
        **model_to_dict(model, exclude=["id"]),
    }


@to_dict.register
def _(model: ScheduleRotation) -> dict[str, object]:
    return {
        **model_to_dict(model),
        "routines": [r.routine_id for r in sorted(model.routines, key=lambda r: r.position)],
    }


@to_dict.register
def _(model: Workout) -> dict[str, object]:
    return {
        **model_to_dict(model),
        "elements": [to_dict(e) for e in model.elements],
        "exercise_notes": [
            {"exercise_id": n.exercise_id, "notes": n.notes}
            for n in sorted(model.exercise_notes, key=lambda n: n.exercise_id)
        ],
        "exercise_measurements": [
            {"exercise_id": m.exercise_id, "side": m.side, "value": m.value}
            for m in sorted(model.exercise_measurements, key=lambda m: (m.exercise_id, m.side))
        ],
    }


@to_dict.register
def _(model: Passkey) -> dict[str, object]:
    return model_to_dict(
        model,
        exclude=["user_id", "credential_id", "public_key", "sign_count", "transports", "aaguid"],
    )


@to_dict.register
def _(model: WorkoutElement) -> dict[str, object]:
    return {
        **model_to_dict(model, exclude=["workout_id", "position"], include=["automatic"]),
    }


def model_to_dict(
    model: object, exclude: list[str] | None = None, include: list[str] | None = None
) -> dict[str, object]:
    assert hasattr(model, "__table__")
    exclude_key = ("user_id",) if exclude is None else tuple(exclude)
    include_key = () if include is None else tuple(include)
    result: dict[str, object] = {}
    for name, is_date in _serialized_columns(model.__table__, exclude_key, include_key):
        value = getattr(model, name)
        if is_date and value is not None:
            value = value.isoformat()
        result[name] = value
    return result


@cache
def _serialized_columns(  # type: ignore[explicit-any]
    table: Table, exclude: tuple[str, ...], include: tuple[str, ...]
) -> tuple[tuple[str, bool], ...]:
    return (
        *(
            (col.name, issubclass(col.type.python_type, date))
            for col in table.columns
            if col.name not in exclude
        ),
        *((name, False) for name in include if name not in exclude),
    )


def to_routine_parts(json: list[dict[str, Any]]) -> list[RoutinePart]:  # type: ignore[explicit-any]
    return [
        (
            to_routine_section(part, position)
            if "rounds" in part
            else to_routine_activity(part, position)
        )
        for position, part in enumerate(json, start=1)
    ]


def to_routine_sections(json: list[dict[str, Any]]) -> list[RoutineSection]:  # type: ignore[explicit-any]
    return [to_routine_section(section, position) for position, section in enumerate(json, start=1)]


def to_routine_section(json: dict[str, Any], position: int) -> RoutineSection:  # type: ignore[explicit-any]
    return RoutineSection(
        position=position,
        rounds=to_int(json["rounds"], "rounds", ROUNDS_MIN, ROUNDS_MAX),
        parts=to_routine_parts(json["parts"]),
    )


def to_routine_activity(  # type: ignore[explicit-any]
    json: dict[str, Any], position: int
) -> RoutineActivity:
    reps = to_int(json["reps"], "reps", 0, REPS_MAX)
    tempo = to_tempo(
        json["tempo"], "tempo", TEMPO_PHASES_MAX if json["exercise_id"] is not None else 1
    )
    return RoutineActivity(
        position=position,
        exercise_id=to_optional_id(json["exercise_id"], "exercise_id"),
        reps=reps,
        tempo=tempo,
        weight=to_weight(json["weight"], "weight", 0.0),
        rpe=to_rpe(json["rpe"], "rpe"),
        automatic=to_bool(json["automatic"], "automatic"),
        countdown=to_countdown(
            json["countdown"], applies=json["exercise_id"] is not None and bool(tempo)
        ),
        sides=to_property_id(
            json["sides"],
            "sides",
            SIDES_IDS if json["exercise_id"] is not None else frozenset({SIDES_COMBINED}),
        ),
    )


def to_workout_elements(json: list[dict[str, Any]]) -> list[WorkoutElement]:  # type: ignore[explicit-any]
    return [
        (
            to_workout_set(element, position)
            if "exercise_id" in element
            else WorkoutRest(
                position=position,
                target_time=to_optional_int(element["target_time"], "target_time", 1, TIME_MAX),
                automatic=to_bool(element["automatic"], "automatic"),
            )
        )
        for position, element in enumerate(json, start=1)
    ]


def to_workout_set(element: dict[str, Any], position: int) -> WorkoutSet:  # type: ignore[explicit-any]
    target_reps = to_optional_int(element["target_reps"], "target_reps", 1, REPS_MAX)
    target_tempo = to_optional_tempo(element["target_tempo"], "target_tempo")
    return WorkoutSet(
        position=position,
        exercise_id=to_id(element["exercise_id"], "exercise_id"),
        reps=to_optional_int(element["reps"], "reps", 1, REPS_MAX),
        time=to_optional_int(element["time"], "time", 1, TIME_MAX),
        weight=to_optional_weight(element["weight"], "weight", WEIGHT_RESOLUTION),
        rpe=to_optional_rpe(element["rpe"], "rpe"),
        target_reps=target_reps,
        target_tempo=target_tempo,
        target_weight=to_optional_weight(
            element["target_weight"], "target_weight", WEIGHT_RESOLUTION
        ),
        target_rpe=to_optional_rpe(element["target_rpe"], "target_rpe"),
        side=to_optional_property_id(element["side"], "side", SIDE_IDS),
        automatic=to_bool(element["automatic"], "automatic"),
        countdown=to_countdown(element["countdown"], applies=target_tempo is not None),
    )


def to_countdown(json: object, *, applies: bool) -> bool:
    """
    Check a countdown flag against whether it applies to the set.

    `applies` is the result of `SetPacing::countdown_applies` in `crates/domain/src/training.rs`.
    """
    countdown = to_bool(json, "countdown")
    if countdown and not applies:
        raise DeserializationError("countdown must only be set for a set with a tempo")
    return countdown


def to_workout_exercise_notes(json: list[dict[str, Any]]) -> list[WorkoutExerciseNote]:  # type: ignore[explicit-any]
    return [
        WorkoutExerciseNote(
            exercise_id=to_id(note["exercise_id"], "exercise_id"),
            notes=to_string(note["notes"], "notes"),
        )
        for note in json
        if note["notes"]
    ]


def to_workout_exercise_measurements(  # type: ignore[explicit-any]
    json: list[dict[str, Any]],
) -> list[WorkoutExerciseMeasurement]:
    measurements = [
        WorkoutExerciseMeasurement(
            exercise_id=to_id(measurement["exercise_id"], "exercise_id"),
            side=to_property_id(measurement["side"], "side", MEASUREMENT_SIDE_IDS),
            value=to_measurement(measurement["value"], "measurement"),
        )
        for measurement in json
    ]
    if len({(m.exercise_id, m.side) for m in measurements}) < len(measurements):
        raise DeserializationError("exercise_measurements must not repeat an exercise and side")
    return measurements


def to_measurement(json: object, what: str) -> float:
    return to_multiple(json, what, MEASUREMENT_MIN, MEASUREMENT_MAX, MEASUREMENT_RESOLUTION)


def _referenced_exercises_exist(user_id: int, exercise_ids: set[int]) -> bool:
    """Return whether every referenced exercise belongs to the user."""
    if not exercise_ids:
        return True
    owned = set(
        db.session.execute(select(Exercise.id).where(Exercise.user_id == user_id)).scalars()
    )
    return exercise_ids <= owned


def _routine_exercise_ids(routine: Routine) -> set[int]:
    return _exercise_ids_in_parts(routine.sections)


def _exercise_ids_in_parts(parts: Iterable[RoutinePart]) -> set[int]:
    ids: set[int] = set()
    for part in parts:
        if isinstance(part, RoutineSection):
            ids |= _exercise_ids_in_parts(part.parts)
        elif isinstance(part, RoutineActivity) and part.exercise_id is not None:
            ids.add(part.exercise_id)
    return ids


def _workout_exercise_ids(workout: Workout) -> set[int]:
    return {e.exercise_id for e in workout.elements if isinstance(e, WorkoutSet)}


def schedule_to_dict(
    rotations: list[ScheduleRotation], slots: list[ScheduleSlot]
) -> dict[str, object]:
    entries: dict[int, list[dict[str, int]]] = {}
    for slot in sorted(slots, key=lambda s: (s.weekday, s.position)):
        entries.setdefault(slot.weekday, []).append(schedule_slot_to_dict(slot))
    return {
        "rotations": [to_dict(rotation) for rotation in sorted(rotations, key=lambda r: r.id)],
        "entries": [
            {"weekday": weekday, "slots": slots} for weekday, slots in sorted(entries.items())
        ],
    }


def schedule_slot_to_dict(slot: ScheduleSlot) -> dict[str, int]:
    if slot.routine_id is not None:
        return {"routine": slot.routine_id}
    assert slot.rotation_id is not None
    return {"rotation": slot.rotation_id}


def to_schedule_rotations(  # type: ignore[explicit-any]
    json: list[dict[str, Any]], user_id: int
) -> list[ScheduleRotation]:
    if len({rotation["id"] for rotation in json}) < len(json):
        raise DeserializationError("schedule must not contain duplicate rotations")
    for rotation in json:
        if len(set(rotation["routines"])) < len(rotation["routines"]):
            raise DeserializationError("rotation must not contain duplicate routines")
    return [
        ScheduleRotation(
            id=to_id(rotation["id"], "rotation id"),
            user_id=user_id,
            name=to_name(rotation["name"]),
            routines=[
                ScheduleRotationRoutine(
                    position=position, routine_id=to_id(routine_id, "routine id")
                )
                for position, routine_id in enumerate(rotation["routines"], start=1)
            ],
        )
        for rotation in json
    ]


def to_schedule_slots(  # type: ignore[explicit-any]
    json: list[dict[str, Any]], user_id: int
) -> list[ScheduleSlot]:
    if len({entry["weekday"] for entry in json}) < len(json):
        raise DeserializationError("schedule must not contain duplicate weekdays")
    return [
        to_schedule_slot(slot, user_id, entry["weekday"], position)
        for entry in json
        for position, slot in enumerate(entry["slots"], start=1)
    ]


def to_schedule_slot(  # type: ignore[explicit-any]
    json: dict[str, Any], user_id: int, weekday: int, position: int
) -> ScheduleSlot:
    weekday = to_int(weekday, "weekday", WEEKDAY_MIN, WEEKDAY_MAX)
    if set(json) == {"routine"}:
        return ScheduleSlot(
            user_id=user_id,
            weekday=weekday,
            position=position,
            routine_id=to_id(json["routine"], "routine id"),
        )
    if set(json) == {"rotation"}:
        return ScheduleSlot(
            user_id=user_id,
            weekday=weekday,
            position=position,
            rotation_id=to_id(json["rotation"], "rotation id"),
        )
    raise DeserializationError("slot must contain either 'routine' or 'rotation'")


def to_name(json: object) -> str:
    return _to_bounded_string(json, "name")


def to_label(json: object) -> str:
    return _to_bounded_string(json, "label")


def _to_bounded_string(json: object, what: str) -> str:
    if not isinstance(json, str):
        raise DeserializationError(f"{what} must be a string")
    value = json.strip()
    if not value:
        raise DeserializationError(f"{what} must not be empty")
    # The frontend limits the length in UTF-8 bytes (`str::len` in `Name::new`)
    if len(value.encode()) > 64:
        raise DeserializationError(f"{what} must be 64 characters or fewer")
    return value


def to_notes(json: object) -> str | None:
    if json is not None and not isinstance(json, str):
        raise DeserializationError("notes must be a string or null")
    return json


def to_string(json: object, what: str) -> str:
    if not isinstance(json, str):
        raise DeserializationError(f"{what} must be a string")
    return json


def to_bool(json: object, what: str) -> bool:
    if not isinstance(json, bool):
        raise DeserializationError(f"{what} must be a boolean")
    return json


def to_date(json: object) -> date:
    if not isinstance(json, str):
        raise DeserializationError("date must be a string")
    return date.fromisoformat(json)


def to_sex(json: object) -> Sex:
    if isinstance(json, bool) or not isinstance(json, int):
        raise DeserializationError("sex must be an integer")
    return Sex(json)


def to_role(json: object) -> Role:
    if isinstance(json, bool) or not isinstance(json, int):
        raise DeserializationError("role must be an integer")
    return Role(json)


def to_optional_property_id(json: object, what: str, valid_ids: frozenset[int]) -> int | None:
    return None if json is None else to_property_id(json, what, valid_ids)


def to_property_id(json: object, what: str, valid_ids: frozenset[int]) -> int:
    if isinstance(json, bool) or not isinstance(json, int):
        raise DeserializationError(f"{what} must be an integer")
    if json not in valid_ids:
        raise DeserializationError(f"{json} is not a valid {what}")
    return json


def to_optional_id(json: object, what: str) -> int | None:
    return None if json is None else to_id(json, what)


def to_id(json: object, what: str) -> int:
    return to_int(json, what, 1, MAX_ID)


def to_optional_tempo(json: object, what: str) -> list[int] | None:
    if json is None:
        return None
    value = to_tempo(json, what, TEMPO_PHASES_MAX)
    if not value:
        raise DeserializationError(f"{what} must not be empty")
    return value


def to_tempo(json: object, what: str, max_phases: int) -> list[int]:
    if not isinstance(json, list):
        raise DeserializationError(f"{what} must be a list")
    if len(json) > max_phases:
        raise DeserializationError(f"{what} must not have more than {max_phases} phases")
    phases = [to_int(phase, what, 0, TIME_MAX) for phase in json]
    if phases and sum(phases) == 0:
        raise DeserializationError(f"{what} must be longer than 0")
    if sum(phases) > TIME_MAX:
        raise DeserializationError(f"{what} must not be longer than {TIME_MAX}")
    return phases


def to_optional_int(json: object, what: str, minimum: int, maximum: int) -> int | None:
    return None if json is None else to_int(json, what, minimum, maximum)


def to_exercise_muscles(json: list[dict[str, Any]]) -> dict[int, tuple[int, int]]:  # type: ignore[explicit-any]
    """Map the muscle IDs of an exercise to their stimulus and stretch."""
    muscles = {}
    for m in json:
        muscle_id = to_property_id(m["muscle_id"], "muscle_id", MUSCLE_IDS)
        if muscle_id in muscles:
            raise DeserializationError("muscles must not repeat a muscle")
        stimulus = to_int(m["stimulus"], "stimulus", STIMULUS_MIN, STIMULUS_MAX)
        stretch = to_int(m["stretch"], "stretch", STIMULUS_MIN, STIMULUS_MAX)
        if stimulus == 0 and stretch == 0:
            raise DeserializationError("stimulus or stretch must be positive")
        muscles[muscle_id] = (stimulus, stretch)
    return muscles


def to_int(json: object, what: str, minimum: int, maximum: int) -> int:
    if isinstance(json, bool) or not isinstance(json, int):
        raise DeserializationError(f"{what} must be an integer")
    if not minimum <= json <= maximum:
        raise DeserializationError(f"{what} must be in the range {minimum} to {maximum}")
    return json


def to_optional_weight(json: object, what: str, minimum: float) -> float | None:
    return None if json is None else to_weight(json, what, minimum)


def to_weight(json: object, what: str, minimum: float) -> float:
    return to_multiple(json, what, minimum, WEIGHT_MAX, WEIGHT_RESOLUTION)


def to_optional_rpe(json: object, what: str) -> float | None:
    if json is None:
        return None
    value = to_rpe(json, what)
    if value == 0:
        raise DeserializationError(f"{what} must be positive")
    return value


def to_rpe(json: object, what: str) -> float:
    return to_multiple(json, what, RPE_MIN, RPE_MAX, RPE_RESOLUTION)


def to_multiple(
    json: object, what: str, minimum: float, maximum: float, resolution: float
) -> float:
    """Return the multiple of `resolution` closest to the number, which must lie in the range."""
    value = to_number(json, what)
    if not minimum <= value <= maximum:
        raise DeserializationError(f"{what} must be in the range {minimum} to {maximum}")
    steps = value / resolution
    if abs(steps - round(steps)) > 1e-3:
        raise DeserializationError(f"{what} must be a multiple of {resolution}")
    # Dividing the steps yields the float closest to the multiple, unlike multiplying them.
    return round(steps) / round(1 / resolution)


def to_positive_number(json: object, what: str) -> float:
    value = to_number(json, what)
    if value <= 0:
        raise DeserializationError(f"{what} must be positive")
    return value


def to_number(json: object, what: str) -> float:
    if isinstance(json, bool) or not isinstance(json, (int, float)):
        raise DeserializationError(f"{what} must be a number")
    try:
        value = float(json)
    except OverflowError:
        raise DeserializationError(f"{what} must be finite") from None
    if not math.isfinite(value):
        raise DeserializationError(f"{what} must be finite")
    return value


def json_expected(function: Callable) -> Callable:  # type: ignore[type-arg]
    @wraps(function)
    def decorated_function(*args: object, **kwargs: object) -> ResponseReturnValue:
        if not request.is_json:
            return "", HTTPStatus.UNSUPPORTED_MEDIA_TYPE
        return function(*args, **kwargs)

    return decorated_function


def session_required(function: Callable) -> Callable:  # type: ignore[type-arg]
    @wraps(function)
    def decorated_function(*args: object, **kwargs: object) -> ResponseReturnValue:
        if "user_id" not in session:
            return "", HTTPStatus.UNAUTHORIZED
        return function(*args, **kwargs)

    return decorated_function


def admin_required(function: Callable) -> Callable:  # type: ignore[type-arg]
    @wraps(function)
    def decorated_function(*args: object, **kwargs: object) -> ResponseReturnValue:
        if not _session_user_is_admin():
            return jsonify({"details": "user is not an administrator"}), HTTPStatus.FORBIDDEN
        return function(*args, **kwargs)

    return decorated_function


def session_user_required(function: Callable) -> Callable:  # type: ignore[type-arg]
    @wraps(function)
    def decorated_function(*args: object, **kwargs: object) -> ResponseReturnValue:
        if _session_user() is None:
            # The session references a user that no longer exists, so it is no longer valid
            session.clear()
            return "", HTTPStatus.UNAUTHORIZED
        return function(*args, **kwargs)

    return decorated_function


def self_or_admin(function: Callable) -> Callable:  # type: ignore[type-arg]
    @wraps(function)
    def decorated_function(*args: object, **kwargs: object) -> ResponseReturnValue:
        if kwargs["user_id"] != session["user_id"] and not _session_user_is_admin():
            return jsonify({"details": "user is not an administrator"}), HTTPStatus.FORBIDDEN
        return function(*args, **kwargs)

    return decorated_function


def public_url_required(function: Callable) -> Callable:  # type: ignore[type-arg]
    @wraps(function)
    def decorated_function(*args: object, **kwargs: object) -> ResponseReturnValue:
        if "PUBLIC_URL" not in current_app.config:
            return (
                jsonify({"details": "'PUBLIC_URL' is not set in app config"}),
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        return function(*args, **kwargs)

    return decorated_function


def conditional(collection: str) -> Callable:  # type: ignore[type-arg]
    def decorator(function: Callable) -> Callable:  # type: ignore[type-arg]
        @wraps(function)
        def decorated_function(*args: object, **kwargs: object) -> ResponseReturnValue:
            etag = collection_etag(session["user_id"], collection)
            if request.if_none_match.contains_weak(etag):
                response = make_response("", HTTPStatus.NOT_MODIFIED)
            else:
                response = make_response(function(*args, **kwargs))
            response.set_etag(etag, weak=True)
            # The response is user-specific, so shared caches must not store it and any
            # cache must revalidate the ETag before reusing it.
            response.cache_control.private = True
            response.cache_control.no_cache = True
            return response

        return decorated_function

    return decorator


def collection_etag(user_id: int, collection: str) -> str:
    stored = db.session.execute(
        select(DataVersion.version).where(
            DataVersion.user_id == user_id, DataVersion.collection == collection
        )
    ).scalar_one_or_none()
    # The user id makes the ETag user-specific to prevent the browser HTTP cache from
    # revalidating one user's cached response with a 304 meant for another user.
    return f"{collection}-{user_id}-{stored or 0}"


def bump_data_version(user_id: int, *collections: str) -> None:
    for collection in collections:
        db.session.execute(
            sqlite_insert(DataVersion)
            .values(user_id=user_id, collection=collection, version=1)
            .on_conflict_do_update(
                index_elements=[DataVersion.user_id, DataVersion.collection],
                set_={"version": DataVersion.version + 1},
            )
        )


def _session_user() -> User | None:
    user_id = session.get("user_id")
    if user_id is None:
        return None
    # The user data is determined from the database instead of the session to ensure that
    # out-of-band changes (e.g. via the CLI) take effect without re-login
    return db.session.execute(select(User).where(User.id == user_id)).scalar_one_or_none()


def _session_user_is_admin() -> bool:
    user = _session_user()
    return user is not None and user.role == Role.ADMIN


def _is_last_admin(user: User) -> bool:
    if user.role != Role.ADMIN:
        return False
    other_admin = (
        db.session.execute(select(User).where(User.role == Role.ADMIN, User.id != user.id))
        .scalars()
        .first()
    )
    return other_admin is None


def _public_url() -> str:
    url = current_app.config.get("PUBLIC_URL")
    assert isinstance(url, str)
    return url


def _relying_party(public_url: str) -> tuple[str, str]:
    """Return the relying party ID and the expected origin derived from `public_url`."""
    parts = urlsplit(public_url)
    assert parts.hostname is not None
    return (parts.hostname, f"{parts.scheme}://{parts.netloc}")


def _passkey_label(aaguid: str) -> str:
    # Some authenticators report an all-zero AAGUID with attestation `none`, so a mapped
    # name may not be available
    return AAGUID_NAMES.get(aaguid, "Passkey")


@bp.route("/version")
def read_version() -> ResponseReturnValue:
    return jsonify(version.get())


@bp.route("/session")
def read_session() -> ResponseReturnValue:
    user = _session_user()

    if user is None:
        session.clear()
        return "", HTTPStatus.NOT_FOUND

    return jsonify(to_dict(user))


@bp.route("/session", methods=["POST"])
@json_expected
def create_session() -> ResponseReturnValue:
    if not current_app.config["USERNAME_LOGIN_ENABLED"]:
        return jsonify({"details": "username login is disabled"}), HTTPStatus.FORBIDDEN

    try:
        assert isinstance(request.json, dict)
        name = to_name(request.json["name"])
    except (DeserializationError, KeyError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    try:
        user = db.session.execute(select(User).where(User.name == name)).scalars().one()
    except NoResultFound:
        return "", HTTPStatus.NOT_FOUND

    # Reset the session before authentication to prevent session fixation
    session.clear()
    session["user_id"] = user.id
    session.permanent = True

    return jsonify(to_dict(user))


@bp.route("/session", methods=["DELETE"])
def delete_session() -> ResponseReturnValue:
    session.clear()
    return "", HTTPStatus.NO_CONTENT


@bp.route("/auth")
def read_auth() -> ResponseReturnValue:
    # Passkeys cannot be offered without `PUBLIC_URL`, from which the relying party ID and
    # the expected origin are derived
    methods = ["passkey"] if "PUBLIC_URL" in current_app.config else []
    if current_app.config["USERNAME_LOGIN_ENABLED"]:
        methods.append("username")
    return jsonify({"methods": methods})


@bp.route("/auth/passkeys/registration/options", methods=["POST"])
@session_user_required
@public_url_required
def create_passkey_registration_options() -> ResponseReturnValue:
    user = _session_user()
    assert user is not None

    rp_id, _origin = _relying_party(_public_url())
    passkeys = db.session.execute(select(Passkey).where(Passkey.user_id == user.id)).scalars().all()
    options = generate_registration_options(
        rp_id=rp_id,
        rp_name="Valens",
        user_id=str(user.id).encode(),
        user_name=user.name,
        attestation=AttestationConveyancePreference.NONE,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=p.credential_id) for p in passkeys],
    )
    session[REGISTRATION_CHALLENGE_KEY] = options.challenge

    return jsonify(options_to_json_dict(options))


@bp.route("/auth/passkeys/registration", methods=["POST"])
@session_user_required
@json_expected
@public_url_required
def create_passkey() -> ResponseReturnValue:
    user = _session_user()
    assert user is not None

    challenge = session.pop(REGISTRATION_CHALLENGE_KEY, None)

    if challenge is None:
        return jsonify({"details": "no passkey registration in progress"}), HTTPStatus.BAD_REQUEST

    data = request.json

    assert isinstance(data, dict)

    rp_id, origin = _relying_party(_public_url())

    try:
        # Explicit parsing gives access to the sanitized transports, which
        # `verify_registration_response` does not return
        credential = parse_registration_credential_json(data)
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            require_user_verification=True,
        )
    except (InvalidJSONStructure, InvalidRegistrationResponse) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    transports = credential.response.transports or []

    passkey = Passkey(
        user_id=user.id,
        credential_id=verified.credential_id,
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
        transports=",".join(t.value for t in transports),
        aaguid=verified.aaguid,
        label=_passkey_label(verified.aaguid),
        created=date.today(),
    )
    db.session.add(passkey)

    try:
        db.session.commit()
    except IntegrityError:
        return jsonify({"details": "passkey is already registered"}), HTTPStatus.CONFLICT

    return (
        jsonify(to_dict(passkey)),
        HTTPStatus.CREATED,
        {"Location": f"/users/{passkey.user_id}/passkeys/{passkey.id}"},
    )


@bp.route("/auth/passkeys/authentication/options", methods=["POST"])
@public_url_required
def create_passkey_authentication_options() -> ResponseReturnValue:
    rp_id, _origin = _relying_party(_public_url())
    # Empty `allow_credentials` enables the discoverable credential flow, in which the
    # authenticator determines the credential without the user entering a username
    options = generate_authentication_options(
        rp_id=rp_id,
        allow_credentials=[],
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    session[AUTHENTICATION_CHALLENGE_KEY] = options.challenge

    return jsonify(options_to_json_dict(options))


@bp.route("/auth/passkeys/authentication", methods=["POST"])
@json_expected
@public_url_required
def create_passkey_authentication() -> ResponseReturnValue:
    challenge = session.pop(AUTHENTICATION_CHALLENGE_KEY, None)

    if challenge is None:
        return (
            jsonify({"details": "no passkey authentication in progress"}),
            HTTPStatus.BAD_REQUEST,
        )

    data = request.json

    assert isinstance(data, dict)

    try:
        credential_id = base64url_to_bytes(to_string(data["rawId"], "rawId"))
    except (DeserializationError, KeyError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    passkey = (
        db.session.execute(select(Passkey).where(Passkey.credential_id == credential_id))
        .scalars()
        .one_or_none()
    )

    if passkey is None:
        return "", HTTPStatus.NOT_FOUND

    rp_id, origin = _relying_party(_public_url())

    try:
        # Explicit parsing gives access to the signature, which is logged below to allow
        # diagnosing authenticators that produce unverifiable assertions
        credential = parse_authentication_credential_json(data)
    except (InvalidJSONStructure, InvalidAuthenticationResponse) as e:
        return jsonify({"details": str(e)}), HTTPStatus.UNAUTHORIZED

    try:
        # The stored sign count is not passed to the verification to prevent a rejection on
        # a sign count regression (synced passkeys always report a sign count of zero)
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            credential_public_key=passkey.public_key,
            credential_current_sign_count=0,
            require_user_verification=True,
        )
    except InvalidAuthenticationResponse as e:
        current_app.logger.warning(
            "failed verification of passkey %d of user %d: %s"
            " (signature of %d bytes, user agent %s)",
            passkey.id,
            passkey.user_id,
            e,
            len(credential.response.signature),
            request.user_agent.string,
        )
        return jsonify({"details": str(e)}), HTTPStatus.UNAUTHORIZED

    if passkey.sign_count > 0 and verified.new_sign_count <= passkey.sign_count:
        current_app.logger.warning(
            "sign count regression for passkey %d of user %d (%d -> %d)",
            passkey.id,
            passkey.user_id,
            passkey.sign_count,
            verified.new_sign_count,
        )

    passkey.sign_count = verified.new_sign_count
    passkey.last_used = date.today()

    user = db.session.execute(select(User).where(User.id == passkey.user_id)).scalars().one()

    # Reset the session before authentication to prevent session fixation
    session.clear()
    session["user_id"] = user.id
    session.permanent = True

    db.session.commit()

    return jsonify(to_dict(user))


@bp.route("/auth/login-link", methods=["POST"])
@session_required
@admin_required
@json_expected
@public_url_required
def create_login_link() -> ResponseReturnValue:
    data = request.json

    assert isinstance(data, dict)

    try:
        user_id = to_id(data["user_id"], "user_id")
    except (DeserializationError, KeyError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    if db.session.execute(select(User).where(User.id == user_id)).scalars().one_or_none() is None:
        return "", HTTPStatus.NOT_FOUND

    token = login_link.create(user_id)
    db.session.commit()

    return jsonify({"url": login_link.url(_public_url(), token)}), HTTPStatus.CREATED


@bp.route("/auth/session", methods=["POST"])
@json_expected
def create_session_from_login_link() -> ResponseReturnValue:
    data = request.json

    assert isinstance(data, dict)

    try:
        token = to_string(data["token"], "token")
    except (DeserializationError, KeyError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    link = (
        db.session.execute(
            select(LoginLink).where(LoginLink.token_hash == login_link.token_hash(token))
        )
        .scalars()
        .one_or_none()
    )

    if link is None:
        return "", HTTPStatus.NOT_FOUND

    if link.expires_at < datetime.now():
        db.session.delete(link)
        db.session.commit()
        return "", HTTPStatus.NOT_FOUND

    user = db.session.execute(select(User).where(User.id == link.user_id)).scalars().one()

    db.session.delete(link)

    # Reset the session before authentication to prevent session fixation
    session.clear()
    session["user_id"] = user.id
    session.permanent = True

    db.session.commit()

    return jsonify(to_dict(user))


@bp.route("/users")
@session_required
@admin_required
def read_users() -> ResponseReturnValue:
    users = db.session.execute(select(User)).scalars().all()
    return jsonify([to_dict(u) for u in users])


@bp.route("/users/<int:user_id>")
@session_required
@self_or_admin
def read_user(user_id: int) -> ResponseReturnValue:
    try:
        user = db.session.execute(select(User).where(User.id == user_id)).scalars().one()
    except NoResultFound:
        return "", HTTPStatus.NOT_FOUND

    return jsonify(to_dict(user))


@bp.route("/users", methods=["POST"])
@session_required
@admin_required
@json_expected
def create_user() -> ResponseReturnValue:
    data = request.json

    assert isinstance(data, dict)

    try:
        user = User(
            name=to_name(data["name"]),
            sex=to_sex(data["sex"]),
            height=to_optional_int(data.get("height"), "height", HEIGHT_MIN, HEIGHT_MAX),
            role=to_role(data["role"]),
        )
    except (DeserializationError, KeyError, ValueError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    db.session.add(user)

    try:
        db.session.commit()
    except IntegrityError:
        return jsonify({"details": "name is already used"}), HTTPStatus.CONFLICT

    return (
        jsonify(to_dict(user)),
        HTTPStatus.CREATED,
        {"Location": f"/users/{user.id}"},
    )


@bp.route("/users/<int:user_id>", methods=["PUT"])
@session_required
@self_or_admin
@json_expected
def replace_user(user_id: int) -> ResponseReturnValue:
    is_admin = _session_user_is_admin()

    try:
        user = db.session.execute(select(User).where(User.id == user_id)).scalars().one()
    except NoResultFound:
        return "", HTTPStatus.NOT_FOUND

    data = request.json

    assert isinstance(data, dict)

    try:
        name = to_name(data["name"])
        sex = to_sex(data["sex"])
        height = to_optional_int(data.get("height"), "height", HEIGHT_MIN, HEIGHT_MAX)
        role = to_role(data["role"])
    except (DeserializationError, KeyError, ValueError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    if role != user.role and not is_admin:
        return (
            jsonify({"details": "role can only be changed by an administrator"}),
            HTTPStatus.FORBIDDEN,
        )

    if user.role == Role.ADMIN and role != Role.ADMIN and _is_last_admin(user):
        return (
            jsonify({"details": "last administrator cannot be demoted"}),
            HTTPStatus.CONFLICT,
        )

    user.name = name
    user.sex = sex
    user.height = height
    user.role = role

    try:
        db.session.commit()
    except IntegrityError:
        return jsonify({"details": "name is already used"}), HTTPStatus.CONFLICT

    return jsonify(to_dict(user)), HTTPStatus.OK


@bp.route("/users/<int:user_id>", methods=["PATCH"])
@session_required
@self_or_admin
@json_expected
def update_user(user_id: int) -> ResponseReturnValue:
    is_admin = _session_user_is_admin()

    try:
        user = db.session.execute(select(User).where(User.id == user_id)).scalars().one()
    except NoResultFound:
        return "", HTTPStatus.NOT_FOUND

    data = request.json

    assert isinstance(data, dict)

    try:
        name = to_name(data["name"]) if "name" in data else user.name
        sex = to_sex(data["sex"]) if "sex" in data else user.sex
        height = to_optional_int(data.get("height", user.height), "height", HEIGHT_MIN, HEIGHT_MAX)
        role = to_role(data["role"]) if "role" in data else user.role
    except (DeserializationError, KeyError, ValueError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    if role != user.role and not is_admin:
        return (
            jsonify({"details": "role can only be changed by an administrator"}),
            HTTPStatus.FORBIDDEN,
        )

    if user.role == Role.ADMIN and role != Role.ADMIN and _is_last_admin(user):
        return (
            jsonify({"details": "last administrator cannot be demoted"}),
            HTTPStatus.CONFLICT,
        )

    user.name = name
    user.sex = sex
    user.height = height
    user.role = role

    try:
        db.session.commit()
    except IntegrityError:
        return jsonify({"details": "name is already used"}), HTTPStatus.CONFLICT

    return jsonify(to_dict(user)), HTTPStatus.OK


@bp.route("/users/<int:user_id>", methods=["DELETE"])
@session_required
@admin_required
def delete_user(user_id: int) -> ResponseReturnValue:
    try:
        user = db.session.execute(select(User).where(User.id == user_id)).scalars().one()
    except NoResultFound:
        return "", HTTPStatus.NOT_FOUND

    if _is_last_admin(user):
        return (
            jsonify({"details": "last administrator cannot be deleted"}),
            HTTPStatus.CONFLICT,
        )

    db.session.delete(user)
    db.session.commit()

    return "", HTTPStatus.NO_CONTENT


@bp.route("/users/<int:user_id>/passkeys")
@session_required
@self_or_admin
def read_passkeys(user_id: int) -> ResponseReturnValue:
    if db.session.execute(select(User).where(User.id == user_id)).scalars().one_or_none() is None:
        return "", HTTPStatus.NOT_FOUND

    passkeys = db.session.execute(select(Passkey).where(Passkey.user_id == user_id)).scalars().all()

    return jsonify([to_dict(p) for p in passkeys])


@bp.route("/users/<int:user_id>/passkeys/<int:passkey_id>", methods=["PATCH"])
@session_required
@self_or_admin
@json_expected
def update_passkey(user_id: int, passkey_id: int) -> ResponseReturnValue:
    try:
        passkey = (
            db.session.execute(
                select(Passkey).where(Passkey.id == passkey_id).where(Passkey.user_id == user_id)
            )
            .scalars()
            .one()
        )
    except NoResultFound:
        return "", HTTPStatus.NOT_FOUND

    data = request.json

    assert isinstance(data, dict)

    try:
        passkey.label = to_label(data["label"])
    except (DeserializationError, KeyError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    db.session.commit()

    return jsonify(to_dict(passkey)), HTTPStatus.OK


@bp.route("/users/<int:user_id>/passkeys/<int:passkey_id>", methods=["DELETE"])
@session_required
@self_or_admin
def delete_passkey(user_id: int, passkey_id: int) -> ResponseReturnValue:
    try:
        passkey = (
            db.session.execute(
                select(Passkey).where(Passkey.id == passkey_id).where(Passkey.user_id == user_id)
            )
            .scalars()
            .one()
        )
    except NoResultFound:
        return "", HTTPStatus.NOT_FOUND

    # Without username login, a passkey is the only way to log in again, so deleting the
    # last passkey of the own account is rejected. Admins keep the ability to remove all
    # passkeys of other users, whose access can be restored with a one-time login link.
    if (
        not current_app.config["USERNAME_LOGIN_ENABLED"]
        and user_id == session["user_id"]
        and len(
            db.session.execute(select(Passkey.id).where(Passkey.user_id == user_id)).scalars().all()
        )
        == 1
    ):
        return jsonify({"details": "last passkey cannot be deleted"}), HTTPStatus.CONFLICT

    db.session.delete(passkey)
    db.session.commit()

    return "", HTTPStatus.NO_CONTENT


@bp.route("/body_weight")
@session_required
@conditional("body_weight")
def read_body_weight() -> ResponseReturnValue:
    body_weight = (
        db.session.execute(select(BodyWeight).where(BodyWeight.user_id == session["user_id"]))
        .scalars()
        .all()
    )
    return jsonify([to_dict(bw) for bw in body_weight])


@bp.route("/body_weight", methods=["POST"])
@session_required
@json_expected
def create_body_weight() -> ResponseReturnValue:
    data = request.json

    assert isinstance(data, dict)

    try:
        body_weight = BodyWeight(
            user_id=session["user_id"],
            date=to_date(data["date"]),
            weight=to_positive_number(data["weight"], "weight"),
        )
    except (DeserializationError, KeyError, ValueError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    db.session.add(body_weight)
    bump_data_version(session["user_id"], "body_weight")

    try:
        db.session.commit()
    except IntegrityError:
        return jsonify({"details": "entry with this date already exists"}), HTTPStatus.CONFLICT

    return (
        jsonify(to_dict(body_weight)),
        HTTPStatus.CREATED,
        {"Location": f"/body_weight/{body_weight.date}"},
    )


@bp.route("/body_weight/<date_>", methods=["PUT"])
@session_required
@json_expected
def replace_body_weight(date_: str) -> ResponseReturnValue:
    try:
        body_weight = (
            db.session.execute(
                select(BodyWeight)
                .where(BodyWeight.user_id == session["user_id"])
                .where(BodyWeight.date == date.fromisoformat(date_))
            )
            .scalars()
            .one()
        )
    except (NoResultFound, ValueError):
        return "", HTTPStatus.NOT_FOUND

    data = request.json

    assert isinstance(data, dict)

    try:
        body_weight.weight = to_positive_number(data["weight"], "weight")
    except (DeserializationError, KeyError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    bump_data_version(session["user_id"], "body_weight")
    db.session.commit()

    return (
        jsonify(to_dict(body_weight)),
        HTTPStatus.OK,
    )


@bp.route("/body_weight/<date_>", methods=["DELETE"])
@session_required
def delete_body_weight(date_: str) -> ResponseReturnValue:
    try:
        body_weight = (
            db.session.execute(
                select(BodyWeight)
                .where(BodyWeight.user_id == session["user_id"])
                .where(BodyWeight.date == date.fromisoformat(date_))
            )
            .scalars()
            .one()
        )
    except (NoResultFound, ValueError):
        return "", HTTPStatus.NOT_FOUND

    db.session.delete(body_weight)
    bump_data_version(session["user_id"], "body_weight")
    db.session.commit()

    return "", HTTPStatus.NO_CONTENT


@bp.route("/body_fat")
@session_required
@conditional("body_fat")
def read_body_fat() -> ResponseReturnValue:
    body_fat = (
        db.session.execute(select(BodyFat).where(BodyFat.user_id == session["user_id"]))
        .scalars()
        .all()
    )
    return jsonify([to_dict(bf) for bf in body_fat])


@bp.route("/body_fat", methods=["POST"])
@session_required
@json_expected
def create_body_fat() -> ResponseReturnValue:
    data = request.json

    assert isinstance(data, dict)

    try:
        body_fat = BodyFat(
            user_id=int(session["user_id"]),
            date=to_date(data["date"]),
            **{
                part: to_optional_int(data[part], part, SKINFOLD_MIN, SKINFOLD_MAX)
                for part in [
                    "chest",
                    "abdominal",
                    "thigh",
                    "tricep",
                    "subscapular",
                    "suprailiac",
                    "midaxillary",
                ]
            },
        )
    except (DeserializationError, KeyError, ValueError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    db.session.add(body_fat)
    bump_data_version(session["user_id"], "body_fat")

    try:
        db.session.commit()
    except IntegrityError:
        return jsonify({"details": "entry with this date already exists"}), HTTPStatus.CONFLICT

    return (
        jsonify(to_dict(body_fat)),
        HTTPStatus.CREATED,
        {"Location": f"/body_fat/{body_fat.date}"},
    )


@bp.route("/body_fat/<date_>", methods=["PUT"])
@session_required
@json_expected
def replace_body_fat(date_: str) -> ResponseReturnValue:
    try:
        body_fat = (
            db.session.execute(
                select(BodyFat)
                .where(BodyFat.user_id == session["user_id"])
                .where(BodyFat.date == date.fromisoformat(date_))
            )
            .scalars()
            .one()
        )
    except (NoResultFound, ValueError):
        return "", HTTPStatus.NOT_FOUND

    data = request.json

    assert isinstance(data, dict)

    try:
        for attr in [
            "chest",
            "abdominal",
            "thigh",
            "tricep",
            "subscapular",
            "suprailiac",
            "midaxillary",
        ]:
            setattr(body_fat, attr, to_optional_int(data[attr], attr, SKINFOLD_MIN, SKINFOLD_MAX))
    except (DeserializationError, KeyError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    bump_data_version(session["user_id"], "body_fat")
    db.session.commit()

    return (
        jsonify(to_dict(body_fat)),
        HTTPStatus.OK,
    )


@bp.route("/body_fat/<date_>", methods=["DELETE"])
@session_required
def delete_body_fat(date_: str) -> ResponseReturnValue:
    try:
        body_fat = (
            db.session.execute(
                select(BodyFat)
                .where(BodyFat.user_id == session["user_id"])
                .where(BodyFat.date == date.fromisoformat(date_))
            )
            .scalars()
            .one()
        )
    except (NoResultFound, ValueError):
        return "", HTTPStatus.NOT_FOUND

    db.session.delete(body_fat)
    bump_data_version(session["user_id"], "body_fat")
    db.session.commit()

    return "", HTTPStatus.NO_CONTENT


@bp.route("/period")
@session_required
@conditional("period")
def read_period() -> ResponseReturnValue:
    period = (
        db.session.execute(select(Period).where(Period.user_id == session["user_id"]))
        .scalars()
        .all()
    )
    return jsonify([to_dict(p) for p in period])


@bp.route("/period", methods=["POST"])
@session_required
@json_expected
def create_period() -> ResponseReturnValue:
    data = request.json

    assert isinstance(data, dict)

    try:
        period = Period(
            user_id=session["user_id"],
            date=to_date(data["date"]),
            intensity=to_int(data["intensity"], "intensity", INTENSITY_MIN, INTENSITY_MAX),
        )
    except (DeserializationError, KeyError, ValueError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    db.session.add(period)
    bump_data_version(session["user_id"], "period")

    try:
        db.session.commit()
    except IntegrityError:
        return jsonify({"details": "entry with this date already exists"}), HTTPStatus.CONFLICT

    return (
        jsonify(to_dict(period)),
        HTTPStatus.CREATED,
        {"Location": f"/period/{period.date}"},
    )


@bp.route("/period/<date_>", methods=["PUT"])
@session_required
@json_expected
def replace_period(date_: str) -> ResponseReturnValue:
    try:
        period = (
            db.session.execute(
                select(Period)
                .where(Period.user_id == session["user_id"])
                .where(Period.date == date.fromisoformat(date_))
            )
            .scalars()
            .one()
        )
    except (NoResultFound, ValueError):
        return "", HTTPStatus.NOT_FOUND

    data = request.json

    assert isinstance(data, dict)

    try:
        period.intensity = to_int(data["intensity"], "intensity", INTENSITY_MIN, INTENSITY_MAX)
    except (DeserializationError, KeyError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    bump_data_version(session["user_id"], "period")
    db.session.commit()

    return (
        jsonify(to_dict(period)),
        HTTPStatus.OK,
    )


@bp.route("/period/<date_>", methods=["DELETE"])
@session_required
def delete_period(date_: str) -> ResponseReturnValue:
    try:
        period = (
            db.session.execute(
                select(Period)
                .where(Period.user_id == session["user_id"])
                .where(Period.date == date.fromisoformat(date_))
            )
            .scalars()
            .one()
        )
    except (NoResultFound, ValueError):
        return "", HTTPStatus.NOT_FOUND

    db.session.delete(period)
    bump_data_version(session["user_id"], "period")
    db.session.commit()

    return "", HTTPStatus.NO_CONTENT


@bp.route("/exercises")
@session_required
@conditional("exercises")
def read_exercises() -> ResponseReturnValue:
    exercises = (
        db.session.execute(
            select(Exercise)
            .where(Exercise.user_id == session["user_id"])
            .options(selectinload(Exercise.muscles), selectinload(Exercise.equipment))
        )
        .scalars()
        .all()
    )
    return jsonify([to_dict(e) for e in exercises])


@bp.route("/exercises", methods=["POST"])
@session_required
@json_expected
def create_exercise() -> ResponseReturnValue:
    data = request.json

    assert isinstance(data, dict)

    try:
        exercise = Exercise(
            user_id=session["user_id"],
            name=to_name(data["name"]),
            notes=to_notes(data["notes"]),
            force=to_optional_property_id(data["force"], "force", FORCE_IDS),
            mechanic=to_optional_property_id(data["mechanic"], "mechanic", MECHANIC_IDS),
            laterality=to_optional_property_id(data["laterality"], "laterality", LATERALITY_IDS),
            assistance=to_optional_property_id(data["assistance"], "assistance", ASSISTANCE_IDS),
            category=to_optional_property_id(data["category"], "category", CATEGORY_IDS),
            muscles=[
                ExerciseMuscle(
                    user_id=session["user_id"],
                    muscle_id=muscle_id,
                    stimulus=stimulus,
                    stretch=stretch,
                )
                for muscle_id, (stimulus, stretch) in to_exercise_muscles(data["muscles"]).items()
            ],
            equipment=[
                ExerciseEquipment(user_id=session["user_id"], equipment=equipment)
                for equipment in sorted(
                    {to_property_id(e, "equipment", EQUIPMENT_IDS) for e in data["equipment"]}
                )
            ],
        )
    except (DeserializationError, KeyError, TypeError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    db.session.add(exercise)
    bump_data_version(session["user_id"], "exercises")

    try:
        db.session.commit()
    except IntegrityError:
        return jsonify({"details": "name is already used"}), HTTPStatus.CONFLICT

    return (
        jsonify(to_dict(exercise)),
        HTTPStatus.CREATED,
        {"Location": f"/exercises/{exercise.id}"},
    )


@bp.route("/exercises/<int:id_>", methods=["PUT"])
@session_required
@json_expected
def replace_exercise(id_: int) -> ResponseReturnValue:
    try:
        exercise = (
            db.session.execute(
                select(Exercise)
                .where(Exercise.id == id_)
                .where(Exercise.user_id == session["user_id"])
            )
            .scalars()
            .one()
        )
    except (NoResultFound, ValueError):
        return "", HTTPStatus.NOT_FOUND

    data = request.json

    assert isinstance(data, dict)

    try:
        exercise.name = to_name(data["name"])
        exercise.notes = to_notes(data["notes"])
        exercise.force = to_optional_property_id(data["force"], "force", FORCE_IDS)
        exercise.mechanic = to_optional_property_id(data["mechanic"], "mechanic", MECHANIC_IDS)
        exercise.laterality = to_optional_property_id(
            data["laterality"], "laterality", LATERALITY_IDS
        )
        exercise.assistance = to_optional_property_id(
            data["assistance"], "assistance", ASSISTANCE_IDS
        )
        exercise.category = to_optional_property_id(data["category"], "category", CATEGORY_IDS)
        _replace_exercise_muscles(exercise, data["muscles"])
        _replace_exercise_equipment(exercise, data["equipment"])
    except (DeserializationError, KeyError, TypeError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    bump_data_version(session["user_id"], "exercises")

    try:
        db.session.commit()
    except IntegrityError:
        return jsonify({"details": "name is already used"}), HTTPStatus.CONFLICT

    return (
        jsonify(to_dict(exercise)),
        HTTPStatus.OK,
    )


def _replace_exercise_muscles(exercise: Exercise, json: list[dict[str, Any]]) -> None:  # type: ignore[explicit-any]
    muscles = to_exercise_muscles(json)

    for m in exercise.muscles:
        if m.muscle_id in muscles:
            m.stimulus, m.stretch = muscles[m.muscle_id]
        else:
            db.session.delete(m)

    for muscle_id, (stimulus, stretch) in muscles.items():
        if any(m.muscle_id == muscle_id for m in exercise.muscles):
            continue
        exercise.muscles.append(
            ExerciseMuscle(
                user_id=exercise.user_id, muscle_id=muscle_id, stimulus=stimulus, stretch=stretch
            )
        )


def _replace_exercise_equipment(exercise: Exercise, json: list[object]) -> None:
    equipment = {to_property_id(e, "equipment", EQUIPMENT_IDS) for e in json}

    for e in exercise.equipment:
        if e.equipment not in equipment:
            db.session.delete(e)

    for value in sorted(equipment):
        if any(e.equipment == value for e in exercise.equipment):
            continue
        exercise.equipment.append(ExerciseEquipment(user_id=exercise.user_id, equipment=value))


@bp.route("/exercises/<int:id_>", methods=["DELETE"])
@session_required
def delete_exercise(id_: int) -> ResponseReturnValue:
    try:
        exercise = (
            db.session.execute(
                select(Exercise)
                .where(Exercise.id == id_)
                .where(Exercise.user_id == session["user_id"])
            )
            .scalars()
            .one()
        )
    except (NoResultFound, ValueError):
        return "", HTTPStatus.NOT_FOUND

    db.session.delete(exercise)
    # Deleting an exercise cascades to its workout sets and routine activities.
    bump_data_version(session["user_id"], "exercises", "workouts", "routines")
    db.session.commit()

    return "", HTTPStatus.NO_CONTENT


@bp.route("/routines")
@session_required
@conditional("routines")
def read_routines() -> ResponseReturnValue:
    routines = (
        db.session.execute(
            select(Routine)
            .where(Routine.user_id == session["user_id"])
            .options(
                selectinload(Routine.sections).selectinload(
                    RoutineSection.parts, recursion_depth=-1
                )
            )
        )
        .scalars()
        .all()
    )
    return jsonify([to_dict(r) for r in routines])


@bp.route("/routines", methods=["POST"])
@session_required
@json_expected
def create_routine() -> ResponseReturnValue:
    data = request.json

    assert isinstance(data, dict)

    try:
        routine = Routine(
            user_id=session["user_id"],
            name=to_name(data["name"]),
            notes=to_notes(data["notes"]),
            archived=to_bool(data["archived"], "archived"),
            sections=to_routine_sections(data["sections"]),
        )
    except (DeserializationError, KeyError, TypeError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    if not _referenced_exercises_exist(session["user_id"], _routine_exercise_ids(routine)):
        return (
            jsonify({"details": "routine references an unknown exercise"}),
            HTTPStatus.CONFLICT,
        )

    db.session.add(routine)
    bump_data_version(session["user_id"], "routines")

    try:
        db.session.commit()
    except IntegrityError:
        return jsonify({"details": "name is already used"}), HTTPStatus.CONFLICT

    return (
        jsonify(to_dict(routine)),
        HTTPStatus.CREATED,
        {"Location": f"/routines/{routine.id}"},
    )


@bp.route("/routines/<int:id_>", methods=["PUT", "PATCH"])
@session_required
@json_expected
def update_routine(id_: int) -> ResponseReturnValue:
    try:
        routine = (
            db.session.execute(
                select(Routine)
                .where(Routine.id == id_)
                .where(Routine.user_id == session["user_id"])
            )
            .scalars()
            .one()
        )
    except (NoResultFound, ValueError):
        return "", HTTPStatus.NOT_FOUND

    data = request.json

    assert isinstance(data, dict)

    try:
        if "name" in data or request.method == "PUT":
            routine.name = to_name(data["name"])
        if "notes" in data or request.method == "PUT":
            routine.notes = to_notes(data["notes"])
        if "archived" in data or request.method == "PUT":
            routine.archived = to_bool(data["archived"], "archived")
        if "sections" in data or request.method == "PUT":
            routine.sections = to_routine_sections(data["sections"])
    except (DeserializationError, KeyError, TypeError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    if ("sections" in data or request.method == "PUT") and not _referenced_exercises_exist(
        session["user_id"], _routine_exercise_ids(routine)
    ):
        return (
            jsonify({"details": "routine references an unknown exercise"}),
            HTTPStatus.CONFLICT,
        )

    bump_data_version(session["user_id"], "routines")

    try:
        db.session.commit()
    except IntegrityError:
        return jsonify({"details": "name is already used"}), HTTPStatus.CONFLICT

    return (
        jsonify(to_dict(routine)),
        HTTPStatus.OK,
    )


@bp.route("/routines/<int:id_>", methods=["DELETE"])
@session_required
def delete_routine(id_: int) -> ResponseReturnValue:
    try:
        routine = (
            db.session.execute(
                select(Routine)
                .where(Routine.id == id_)
                .where(Routine.user_id == session["user_id"])
            )
            .scalars()
            .one()
        )
    except (NoResultFound, ValueError):
        return "", HTTPStatus.NOT_FOUND

    if (
        db.session.execute(
            select(ScheduleSlot)
            .where(ScheduleSlot.user_id == session["user_id"])
            .where(ScheduleSlot.routine_id == id_)
        ).first()
        is not None
        or db.session.execute(
            select(ScheduleRotationRoutine)
            .join(ScheduleRotation)
            .where(ScheduleRotation.user_id == session["user_id"])
            .where(ScheduleRotationRoutine.routine_id == id_)
        ).first()
        is not None
    ):
        return (
            jsonify({"details": "routine is used in the schedule"}),
            HTTPStatus.CONFLICT,
        )

    db.session.delete(routine)
    # Deleting a routine detaches it from the workouts that referenced it.
    bump_data_version(session["user_id"], "routines", "workouts")
    db.session.commit()

    return "", HTTPStatus.NO_CONTENT


@bp.route("/schedule")
@session_required
@conditional("schedule")
def read_schedule() -> ResponseReturnValue:
    rotations = (
        db.session.execute(
            select(ScheduleRotation)
            .where(ScheduleRotation.user_id == session["user_id"])
            .options(selectinload(ScheduleRotation.routines))
        )
        .scalars()
        .all()
    )
    slots = (
        db.session.execute(select(ScheduleSlot).where(ScheduleSlot.user_id == session["user_id"]))
        .scalars()
        .all()
    )
    return jsonify(schedule_to_dict(list(rotations), list(slots)))


@bp.route("/schedule", methods=["PUT"])
@session_required
@json_expected
def replace_schedule() -> ResponseReturnValue:
    data = request.json

    assert isinstance(data, dict)

    try:
        rotations = to_schedule_rotations(data["rotations"], session["user_id"])
        slots = to_schedule_slots(data["entries"], session["user_id"])
    except (DeserializationError, KeyError, TypeError, ValueError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    routine_ids = set(
        db.session.execute(
            select(Routine.id).where(Routine.user_id == session["user_id"])
        ).scalars()
    )
    referenced_routine_ids = {r.routine_id for rotation in rotations for r in rotation.routines} | {
        slot.routine_id for slot in slots if slot.routine_id is not None
    }
    if not referenced_routine_ids <= routine_ids:
        return (
            jsonify({"details": "schedule references an unknown routine"}),
            HTTPStatus.CONFLICT,
        )

    rotation_ids = {rotation.id for rotation in rotations}
    if any(slot.rotation_id is not None and slot.rotation_id not in rotation_ids for slot in slots):
        return (
            jsonify({"details": "schedule references an unknown rotation"}),
            HTTPStatus.CONFLICT,
        )

    # Delete slots before rotations so an `ON DELETE CASCADE` from a slot's rotation never fires
    db.session.execute(delete(ScheduleSlot).where(ScheduleSlot.user_id == session["user_id"]))
    db.session.execute(
        delete(ScheduleRotation).where(ScheduleRotation.user_id == session["user_id"])
    )

    db.session.add_all([*rotations, *slots])
    bump_data_version(session["user_id"], "schedule")

    try:
        db.session.commit()
    except IntegrityError:
        return jsonify({"details": "rotation name is already used"}), HTTPStatus.CONFLICT

    return jsonify(schedule_to_dict(rotations, slots)), HTTPStatus.OK


@bp.route("/workouts")
@session_required
@conditional("workouts")
def read_workouts() -> ResponseReturnValue:
    workouts = (
        db.session.execute(
            select(Workout)
            .where(Workout.user_id == session["user_id"])
            .options(
                selectinload(Workout.elements),
                selectinload(Workout.exercise_notes),
                selectinload(Workout.exercise_measurements),
            )
        )
        .scalars()
        .all()
    )
    return jsonify([to_dict(w) for w in workouts])


@bp.route("/workouts", methods=["POST"])
@session_required
@json_expected
def create_workout() -> ResponseReturnValue:
    data = request.json

    assert isinstance(data, dict)

    try:
        routine_id = to_optional_id(data["routine_id"], "routine_id")
        routine = (
            (
                db.session.execute(
                    select(Routine)
                    .where(Routine.user_id == session["user_id"])
                    .where(Routine.id == routine_id)
                )
                .scalars()
                .one()
            )
            if routine_id is not None
            else None
        )

        workout = Workout(
            user_id=session["user_id"],
            routine=routine,
            date=to_date(data["date"]),
            notes=to_notes(data["notes"]),
            elements=to_workout_elements(data["elements"]),
            exercise_notes=to_workout_exercise_notes(data["exercise_notes"]),
            exercise_measurements=to_workout_exercise_measurements(data["exercise_measurements"]),
        )
        _check_exercise_entries_have_sets(workout)
    except (DeserializationError, NoResultFound, KeyError, TypeError, ValueError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    if not _referenced_exercises_exist(session["user_id"], _workout_exercise_ids(workout)):
        return (
            jsonify({"details": "workout references an unknown exercise"}),
            HTTPStatus.CONFLICT,
        )

    db.session.add(workout)
    bump_data_version(session["user_id"], "workouts")

    db.session.commit()

    return (
        jsonify(to_dict(workout)),
        HTTPStatus.CREATED,
        {"Location": f"/workouts/{workout.id}"},
    )


def _apply_workout_update(workout: Workout, data: dict[str, Any], *, is_put: bool) -> None:  # type: ignore[explicit-any]
    replaced = [
        key
        for key in ("elements", "exercise_notes", "exercise_measurements")
        if key in data or is_put
    ]
    for key in replaced:
        for child in getattr(workout, key):
            db.session.delete(child)
        db.session.flush()
    if "date" in data or is_put:
        workout.date = to_date(data["date"])
    if "notes" in data or is_put:
        workout.notes = to_notes(data["notes"])
    if "elements" in replaced:
        workout.elements = to_workout_elements(data["elements"])
    if "exercise_notes" in replaced:
        workout.exercise_notes = to_workout_exercise_notes(data["exercise_notes"])
    if "exercise_measurements" in replaced:
        workout.exercise_measurements = to_workout_exercise_measurements(
            data["exercise_measurements"]
        )
    _check_exercise_entries_have_sets(workout)


def _check_exercise_entries_have_sets(workout: Workout) -> None:
    set_exercise_ids = {e.exercise_id for e in workout.elements if isinstance(e, WorkoutSet)}
    if any(n.exercise_id not in set_exercise_ids for n in workout.exercise_notes):
        raise DeserializationError("exercise_notes must only contain exercises with a set")
    if any(m.exercise_id not in set_exercise_ids for m in workout.exercise_measurements):
        raise DeserializationError("exercise_measurements must only contain exercises with a set")


@bp.route("/workouts/<int:id_>", methods=["PUT", "PATCH"])
@session_required
@json_expected
def update_workout(id_: int) -> ResponseReturnValue:
    try:
        workout = (
            db.session.execute(
                select(Workout)
                .where(Workout.id == id_)
                .where(Workout.user_id == session["user_id"])
                .options(
                    selectinload(Workout.elements),
                    selectinload(Workout.exercise_notes),
                    selectinload(Workout.exercise_measurements),
                )
            )
            .scalars()
            .one()
        )
    except (NoResultFound, ValueError):
        return "", HTTPStatus.NOT_FOUND

    data = request.json

    assert isinstance(data, dict)

    try:
        _apply_workout_update(workout, data, is_put=request.method == "PUT")
    except (DeserializationError, KeyError, TypeError, ValueError) as e:
        return jsonify({"details": str(e)}), HTTPStatus.BAD_REQUEST

    if not _referenced_exercises_exist(session["user_id"], _workout_exercise_ids(workout)):
        return (
            jsonify({"details": "workout references an unknown exercise"}),
            HTTPStatus.CONFLICT,
        )

    bump_data_version(session["user_id"], "workouts")
    db.session.commit()

    return (
        jsonify(to_dict(workout)),
        HTTPStatus.OK,
    )


@bp.route("/workouts/<int:id_>", methods=["DELETE"])
@session_required
def delete_workout(id_: int) -> ResponseReturnValue:
    try:
        workout = (
            db.session.execute(
                select(Workout)
                .where(Workout.id == id_)
                .where(Workout.user_id == session["user_id"])
            )
            .scalars()
            .one()
        )
    except (NoResultFound, ValueError):
        return "", HTTPStatus.NOT_FOUND

    db.session.delete(workout)
    bump_data_version(session["user_id"], "workouts")
    db.session.commit()

    return "", HTTPStatus.NO_CONTENT
