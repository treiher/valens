"""Generation of exercises, routines, schedules and training history."""

from __future__ import annotations

import datetime
import random
from dataclasses import dataclass, field

from valens.demo.events import event_indices
from valens.demo.profiles import ExerciseConfig, Profile, RoutinePlan
from valens.models import (
    Exercise,
    ExerciseEquipment,
    ExerciseMuscle,
    Routine,
    RoutineActivity,
    RoutineSection,
    ScheduleRotation,
    ScheduleRotationRoutine,
    ScheduleSlot,
    Workout,
    WorkoutElement,
    WorkoutExerciseMeasurement,
    WorkoutExerciseNote,
    WorkoutRest,
    WorkoutSet,
)

# Muscle IDs mirror `MuscleID` in `crates/domain/src/exercise.rs`
PECS = 11
SERRATUS_ANTERIOR = 12
TRAPS = 21
LATS = 22
FRONT_DELTS = 31
SIDE_DELTS = 32
REAR_DELTS = 33
BICEPS = 41
TRICEPS = 42
FOREARMS = 51
ABS = 61
ERECTOR_SPINAE = 62
GLUTES = 71
ABDUCTORS = 72
HIP_FLEXORS = 73
HIP_ROTATORS = 74
QUADS = 81
HAMSTRINGS = 82
ADDUCTORS = 83
CALVES = 91

# Force values mirror `Force` in `crates/domain/src/exercise.rs`
PUSH = 1
PULL = 2
STATIC = 3

# Mechanic values mirror `Mechanic` in `crates/domain/src/exercise.rs`
COMPOUND = 1
ISOLATION = 2

# Laterality values mirror `Laterality` in `crates/domain/src/exercise.rs`
BILATERAL = 1
UNILATERAL = 2

# Sides values mirror `Sides` in `crates/domain/src/training.rs`
COMBINED = 1
PER_SIDE = 2
ALTERNATING = 3

# Side values mirror `Side` in `crates/domain/src/training.rs`
LEFT = 1
RIGHT = 2
ALTERNATING_SIDE = 3

# The sides of the sets of an activity, mirroring `Sides::sides`, `None` storing the unset side
SET_SIDES: dict[int, tuple[int | None, ...]] = {
    COMBINED: (None,),
    PER_SIDE: (LEFT, RIGHT),
    ALTERNATING: (ALTERNATING_SIDE,),
}

# Assistance values mirror `Assistance` in `crates/domain/src/exercise.rs`
UNASSISTED = 1
ASSISTED = 2

# Equipment values mirror `Equipment` in `crates/domain/src/exercise.rs`
BARBELL = 1
CABLE = 3
DUMBBELL = 4
KETTLEBELL = 7
MACHINE = 8
PARALLEL_BARS = 9

# Category values mirror `Category` in `crates/domain/src/exercise.rs`
STRENGTH = 1
PLYOMETRICS = 2
FLEXIBILITY = 3

# Stimulus values mirror `Stimulus` in `crates/domain/src/exercise.rs`
PRIMARY = 100
SECONDARY = 50

# Rest between rounds in seconds, by exercise class
LONG_REST = 180
REST = 150
SHORT_REST = 90

# Rests up to this duration are counted down automatically
AUTOMATIC_REST = SHORT_REST

RPE_STEP = 0.5

# Shift of the ratings of a session, drawn once per session
RATING_OFFSETS = (-0.5, 0.0, 0.0, 0.5)

DELOAD_FACTOR = 0.85

SESSION_NOTES = (
    "Everything moved well today.",
    "Rushed, cut the accessories short.",
    "Slept badly, kept the loads conservative.",
    "Gym was crowded, longer rests than planned.",
)

SESSION_EXERCISE_NOTES = (
    "Left knee felt off, stayed with the same load.",
    "Grip gave out before the last reps.",
    "Bar path drifted forward on the last round.",
)

# The measurement of an exercise in its first session and its change per session
MEASUREMENTS = {"Pike Stretch": (-8.0, 0.05), "Couch Stretch": (10.0, 0.04)}
# The difference of the right side to the left side of a measurement per side
RIGHT_MEASUREMENT_OFFSET = 1.5

EXERCISE_NOTES = {
    "Barbell Squat": "High bar, feet shoulder width.\nBelt from the third set on.",
    "Lat Pulldown": "Wide grip, thumbs over the bar.\nSeat pad at 4, knees locked in.",
    "Machine Chest Press": "Seat at 3, handles at nipple height.\nElbows at 45 degrees.",
    "Plank": "Forearms parallel, hips level with the shoulders.",
}


@dataclass(frozen=True)
class ExerciseType:
    """
    The values an exercise is prescribed and performed with.

    `phases` are the seconds of a repetition. An exercise without repetitions is a hold, whose
    single phase is its duration.
    """

    reps: bool
    phases: tuple[int, ...]
    weight: bool
    rpe: bool


@dataclass(frozen=True)
class ExerciseDefinition:
    type: ExerciseType
    muscles: tuple[tuple[int, int], ...]
    rest: int
    force: int
    mechanic: int
    laterality: int
    assistance: int
    equipment: tuple[int, ...]
    category: int
    stretch: tuple[tuple[int, int], ...] = ()


@dataclass
class Training:
    exercises: list[Exercise]
    routines: list[Routine]
    workouts: list[Workout]
    schedule_rotations: list[ScheduleRotation]
    schedule_slots: list[ScheduleSlot]


# Names, muscles and properties are taken from `crates/domain/src/catalog.rs` and kept in sync
# by hand
EXERCISES = {
    "Barbell Squat": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        (
            (QUADS, PRIMARY),
            (GLUTES, PRIMARY),
            (ADDUCTORS, PRIMARY),
            (ERECTOR_SPINAE, PRIMARY),
            (CALVES, SECONDARY),
        ),
        LONG_REST,
        force=PUSH,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(BARBELL,),
        category=STRENGTH,
    ),
    "Goblet Squat": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        (
            (QUADS, PRIMARY),
            (GLUTES, PRIMARY),
            (ADDUCTORS, PRIMARY),
            (ERECTOR_SPINAE, SECONDARY),
            (CALVES, SECONDARY),
        ),
        REST,
        force=PUSH,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(KETTLEBELL,),
        category=STRENGTH,
    ),
    "Dumbbell Lunge": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((QUADS, PRIMARY), (GLUTES, PRIMARY), (ADDUCTORS, PRIMARY)),
        REST,
        force=PUSH,
        mechanic=COMPOUND,
        laterality=UNILATERAL,
        assistance=UNASSISTED,
        equipment=(DUMBBELL,),
        category=STRENGTH,
        stretch=((HIP_FLEXORS, SECONDARY),),
    ),
    "Leg Press": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((QUADS, PRIMARY), (GLUTES, PRIMARY), (ADDUCTORS, PRIMARY), (HAMSTRINGS, SECONDARY)),
        REST,
        force=PUSH,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(MACHINE,),
        category=STRENGTH,
    ),
    "Barbell Deadlift": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        (
            (GLUTES, PRIMARY),
            (ERECTOR_SPINAE, PRIMARY),
            (QUADS, SECONDARY),
            (HAMSTRINGS, SECONDARY),
            (ADDUCTORS, SECONDARY),
            (TRAPS, SECONDARY),
            (FOREARMS, SECONDARY),
        ),
        LONG_REST,
        force=PULL,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(BARBELL,),
        category=STRENGTH,
    ),
    "Barbell Romanian Deadlift": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        (
            (GLUTES, PRIMARY),
            (ERECTOR_SPINAE, PRIMARY),
            (HAMSTRINGS, PRIMARY),
            (ADDUCTORS, SECONDARY),
            (TRAPS, SECONDARY),
            (FOREARMS, SECONDARY),
        ),
        REST,
        force=PULL,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(BARBELL,),
        category=STRENGTH,
        stretch=((HAMSTRINGS, PRIMARY),),
    ),
    "Barbell Hip Thrust": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((GLUTES, PRIMARY), (QUADS, SECONDARY), (ADDUCTORS, SECONDARY)),
        REST,
        force=PUSH,
        mechanic=ISOLATION,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(BARBELL,),
        category=STRENGTH,
    ),
    "Seated Leg Curl": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((HAMSTRINGS, PRIMARY),),
        SHORT_REST,
        force=PULL,
        mechanic=ISOLATION,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(MACHINE,),
        category=STRENGTH,
        stretch=((HAMSTRINGS, PRIMARY),),
    ),
    "Leg Extension": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((QUADS, PRIMARY),),
        SHORT_REST,
        force=PUSH,
        mechanic=ISOLATION,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(MACHINE,),
        category=STRENGTH,
    ),
    "Machine Hip Abduction": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((ABDUCTORS, PRIMARY), (GLUTES, SECONDARY)),
        SHORT_REST,
        force=PULL,
        mechanic=ISOLATION,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(MACHINE,),
        category=STRENGTH,
    ),
    "Machine Standing Calf Raise": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((CALVES, PRIMARY),),
        SHORT_REST,
        force=PUSH,
        mechanic=ISOLATION,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(MACHINE,),
        category=STRENGTH,
        stretch=((CALVES, PRIMARY),),
    ),
    "Barbell Bench Press": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((PECS, PRIMARY), (FRONT_DELTS, PRIMARY), (TRICEPS, SECONDARY)),
        LONG_REST,
        force=PUSH,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(BARBELL,),
        category=STRENGTH,
    ),
    "Machine Chest Press": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((PECS, PRIMARY), (FRONT_DELTS, PRIMARY), (TRICEPS, SECONDARY)),
        REST,
        force=PUSH,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(MACHINE,),
        category=STRENGTH,
    ),
    "Push Up": ExerciseDefinition(
        ExerciseType(reps=True, phases=(2, 1), weight=False, rpe=True),
        (
            (PECS, PRIMARY),
            (FRONT_DELTS, PRIMARY),
            (TRICEPS, SECONDARY),
            (SERRATUS_ANTERIOR, SECONDARY),
            (ABS, SECONDARY),
        ),
        SHORT_REST,
        force=PUSH,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(),
        category=STRENGTH,
    ),
    "Dip": ExerciseDefinition(
        ExerciseType(reps=True, phases=(1, 1, 1, 0), weight=False, rpe=True),
        ((PECS, PRIMARY), (FRONT_DELTS, PRIMARY), (TRICEPS, PRIMARY)),
        REST,
        force=PUSH,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(PARALLEL_BARS,),
        category=STRENGTH,
        stretch=((PECS, SECONDARY), (FRONT_DELTS, SECONDARY)),
    ),
    "Barbell Shoulder Press": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        (
            (FRONT_DELTS, PRIMARY),
            (SIDE_DELTS, SECONDARY),
            (TRICEPS, SECONDARY),
            (SERRATUS_ANTERIOR, SECONDARY),
        ),
        LONG_REST,
        force=PUSH,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(BARBELL,),
        category=STRENGTH,
    ),
    "Dumbbell Shoulder Press": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=False),
        (
            (FRONT_DELTS, PRIMARY),
            (SIDE_DELTS, SECONDARY),
            (TRICEPS, SECONDARY),
            (SERRATUS_ANTERIOR, SECONDARY),
        ),
        REST,
        force=PUSH,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(DUMBBELL,),
        category=STRENGTH,
    ),
    "Dumbbell Lateral Raise": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((SIDE_DELTS, PRIMARY), (FRONT_DELTS, SECONDARY)),
        SHORT_REST,
        force=PULL,
        mechanic=ISOLATION,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(DUMBBELL,),
        category=STRENGTH,
    ),
    "Cable Rope Face Pull": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((REAR_DELTS, PRIMARY), (SIDE_DELTS, SECONDARY), (TRAPS, SECONDARY)),
        SHORT_REST,
        force=PULL,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(CABLE,),
        category=STRENGTH,
    ),
    "Cable Row": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        (
            (LATS, PRIMARY),
            (TRAPS, PRIMARY),
            (REAR_DELTS, PRIMARY),
            (BICEPS, SECONDARY),
            (FOREARMS, SECONDARY),
        ),
        REST,
        force=PULL,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(CABLE,),
        category=STRENGTH,
    ),
    "Lat Pulldown": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        (
            (LATS, PRIMARY),
            (TRAPS, SECONDARY),
            (BICEPS, SECONDARY),
            (REAR_DELTS, SECONDARY),
            (FOREARMS, SECONDARY),
        ),
        REST,
        force=PULL,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(MACHINE,),
        category=STRENGTH,
    ),
    "Dumbbell Curl": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((BICEPS, PRIMARY),),
        SHORT_REST,
        force=PULL,
        mechanic=ISOLATION,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(DUMBBELL,),
        category=STRENGTH,
    ),
    "Barbell Skull Crusher": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((TRICEPS, PRIMARY),),
        SHORT_REST,
        force=PUSH,
        mechanic=ISOLATION,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(BARBELL,),
        category=STRENGTH,
    ),
    "Crunch": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=False, rpe=False),
        ((ABS, PRIMARY),),
        SHORT_REST,
        force=PULL,
        mechanic=ISOLATION,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(),
        category=STRENGTH,
    ),
    "Jefferson Curl": ExerciseDefinition(
        ExerciseType(reps=True, phases=(), weight=True, rpe=True),
        ((ERECTOR_SPINAE, PRIMARY), (HAMSTRINGS, SECONDARY)),
        REST,
        force=PULL,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(BARBELL,),
        category=FLEXIBILITY,
        stretch=((HAMSTRINGS, PRIMARY), (ERECTOR_SPINAE, SECONDARY)),
    ),
    "Pike Stretch": ExerciseDefinition(
        ExerciseType(reps=False, phases=(), weight=False, rpe=False),
        (),
        SHORT_REST,
        force=STATIC,
        mechanic=COMPOUND,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(),
        category=FLEXIBILITY,
        stretch=((HAMSTRINGS, PRIMARY), (ERECTOR_SPINAE, SECONDARY)),
    ),
    "Couch Stretch": ExerciseDefinition(
        ExerciseType(reps=False, phases=(), weight=False, rpe=False),
        (),
        SHORT_REST,
        force=STATIC,
        mechanic=COMPOUND,
        laterality=UNILATERAL,
        assistance=UNASSISTED,
        equipment=(),
        category=FLEXIBILITY,
        stretch=((HIP_FLEXORS, PRIMARY), (QUADS, PRIMARY)),
    ),
    "Plank": ExerciseDefinition(
        ExerciseType(reps=False, phases=(), weight=False, rpe=False),
        ((ABS, PRIMARY),),
        SHORT_REST,
        force=STATIC,
        mechanic=ISOLATION,
        laterality=BILATERAL,
        assistance=UNASSISTED,
        equipment=(),
        category=STRENGTH,
    ),
}


@dataclass
class _Session:
    """A scheduled training session, before its sets are generated."""

    date: datetime.date
    week: int
    routine: str


@dataclass
class _Set:
    exercise: str
    reps: int | None
    time: int | None
    weight: float | None
    rpe: float | None
    target_reps: int | None
    target_tempo: list[int]
    target_weight: float | None
    target_rpe: float | None
    rest: int


@dataclass
class _Record:
    """A performed training session."""

    date: datetime.date
    routine: str
    sets: list[_Set]
    rests: bool
    notes: str | None = None
    exercise_notes: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class _Progress:
    """The working load of an exercise and the reps or seconds targeted with it."""

    load: float
    counter: int
    performed: int = 0


def training(profile: Profile, today: datetime.date, rng: random.Random) -> Training:
    config = {c.name: c for c in profile.exercises}
    exercises = {
        name: Exercise(
            user_id=profile.id,
            name=name,
            notes=EXERCISE_NOTES.get(name),
            force=EXERCISES[name].force,
            mechanic=EXERCISES[name].mechanic,
            laterality=EXERCISES[name].laterality,
            assistance=EXERCISES[name].assistance,
            category=EXERCISES[name].category,
            muscles=_muscles(profile.id, EXERCISES[name]),
            equipment=[
                ExerciseEquipment(user_id=profile.id, equipment=equipment)
                for equipment in EXERCISES[name].equipment
            ],
        )
        for name in config
    }
    records, progress = _history(profile, config, _sessions(profile, today, rng), rng)
    routines = _routines(profile, config, exercises, progress)
    rotations, slots = _schedule(profile, routines)
    return Training(
        exercises=list(exercises.values()),
        routines=list(routines.values()),
        workouts=_workouts(profile, records, routines, exercises),
        schedule_rotations=rotations,
        schedule_slots=slots,
    )


def _muscles(user_id: int, definition: ExerciseDefinition) -> list[ExerciseMuscle]:
    """Merge the worked and stretched muscles into one entry per muscle."""
    stimulus = dict(definition.muscles)
    stretch = dict(definition.stretch)
    return [
        ExerciseMuscle(
            user_id=user_id,
            muscle_id=muscle,
            stimulus=stimulus.get(muscle, 0),
            stretch=stretch.get(muscle, 0),
        )
        for muscle in dict.fromkeys([*stimulus, *stretch])
    ]


def _sessions(profile: Profile, today: datetime.date, rng: random.Random) -> list[_Session]:
    """Return the sessions of the last year, as the schedule places them and attendance allows."""
    schedule = profile.schedule
    start = today - datetime.timedelta(days=364)
    start += datetime.timedelta(days=-start.weekday() % 7)
    sessions: list[_Session] = []

    for week in range((today - start).days // 7 + 1):
        for slot, weekday in enumerate(schedule.weekdays):
            date = start + datetime.timedelta(days=week * 7 + weekday - 1)
            if date > today:
                continue
            if schedule.rotation is None:
                routine = schedule.routines[slot]
            else:
                routine = schedule.routines[len(sessions) % len(schedule.routines)]
            sessions.append(_Session(date=date, week=week, routine=routine))

    sessions = _attended(sessions, rng)

    for index in event_indices(rng, profile.shifted_sessions, len(sessions)):
        session = sessions[index]
        shift = -1 if session.date.isoweekday() + 1 in schedule.weekdays else 1
        session.date += datetime.timedelta(days=shift)

    return sessions


def _attended(sessions: list[_Session], rng: random.Random) -> list[_Session]:
    """Remove the sessions that fall into a holiday or an illness."""
    gaps = [
        (int(len(sessions) * fraction) + rng.randint(-5, 5), rng.randint(*duration))
        for fraction, duration in ((0.25, (3, 5)), (0.6, (7, 10)))
    ]
    absent = {
        sessions[index].date + datetime.timedelta(days=day)
        for index, duration in gaps
        for day in range(duration)
    }
    return [session for session in sessions if session.date not in absent]


def _history(
    profile: Profile,
    config: dict[str, ExerciseConfig],
    sessions: list[_Session],
    rng: random.Random,
) -> tuple[list[_Record], dict[str, _Progress]]:
    plans = {plan.name: plan for plan in profile.routines}
    progress = {
        c.name: _Progress(load=c.start_load, counter=c.rep_range[0]) for c in config.values()
    }
    total = len(sessions)
    dropped_sections = event_indices(rng, profile.dropped_sections, total)
    dropped_rounds = event_indices(rng, profile.dropped_rounds, total)
    substitutions = event_indices(rng, profile.substitutions, total)
    stalls = event_indices(rng, profile.stalls, total)
    without_rests = event_indices(rng, profile.sessions_without_rests, total)
    session_notes = sorted(event_indices(rng, profile.session_notes, total))
    exercise_notes = sorted(event_indices(rng, profile.exercise_notes, total))
    weeks = sessions[-1].week + 1
    records = []

    for index, session in enumerate(sessions):
        plan = plans[session.routine]
        sections = plan.sections[:-1] if index in dropped_sections else plan.sections
        substitution = _substitution(plan, config, substitute=index in substitutions)
        deload = (session.week + 1) % profile.deload_interval == 0
        stalled = index in stalls or session.week >= weeks - profile.plateau_weeks
        rating = rng.choice(RATING_OFFSETS)
        sets = []

        for section in sections:
            rounds = section.rounds
            if deload or index in dropped_rounds:
                rounds = max(1, rounds - 1)
            for round_index in range(rounds):
                for exercise in section.exercises:
                    name = substitution.get(exercise, exercise)
                    performed = _set(
                        config[name],
                        progress[name],
                        rounds=rounds,
                        round_index=round_index,
                        deload=deload,
                        backoff=index in stalls and round_index == rounds - 1,
                    )
                    sets.append(_rated(performed, rating))

        for name in dict.fromkeys(s.exercise for s in sets):
            _advance(config[name], progress[name], profile.progression_interval, stalled=stalled)

        record = _Record(
            date=session.date,
            routine=session.routine,
            sets=sets,
            rests=index not in without_rests,
        )
        if index in session_notes:
            record.notes = SESSION_NOTES[session_notes.index(index) % len(SESSION_NOTES)]
        if index in exercise_notes:
            note = SESSION_EXERCISE_NOTES[exercise_notes.index(index) % len(SESSION_EXERCISE_NOTES)]
            record.exercise_notes = [(sets[0].exercise, note)]
        records.append(record)

    return records, progress


def _substitution(
    plan: RoutinePlan, config: dict[str, ExerciseConfig], *, substitute: bool
) -> dict[str, str]:
    """Map the leading exercise of `plan` to the alternative it is replaced by."""
    name = plan.sections[0].exercises[0]
    alternative = config[name].alternative
    if not substitute or alternative is None:
        return {}
    return {name: alternative}


def _set(
    config: ExerciseConfig,
    progress: _Progress,
    *,
    rounds: int,
    round_index: int,
    deload: bool,
    backoff: bool,
) -> _Set:
    definition = EXERCISES[config.name]
    top = config.rep_range[1]
    target = progress.counter
    achieved = target

    # Reps decay across the rounds once the top of the range is targeted
    if round_index > 0 and target == top:
        achieved -= 1
    if backoff:
        achieved -= 1
    achieved = max(1, achieved)

    target_weight = progress.load
    if deload:
        target_weight = _snap(progress.load * DELOAD_FACTOR, config.increment)
    weight = max(config.increment, target_weight - config.increment) if backoff else target_weight

    # The rating rises across the rounds and with the proximity to the top of the rep range
    rpe = config.target_rpe - RPE_STEP * (rounds - 1 - round_index)
    rpe = min(rpe + (RPE_STEP if target == top else 0.0), 10.0)
    if deload:
        rpe -= 1.0
    rpe = max(rpe, RPE_STEP)

    return _Set(
        exercise=config.name,
        reps=achieved if definition.type.reps else None,
        time=_seconds_per_rep(definition, achieved),
        weight=weight if definition.type.weight else None,
        rpe=rpe if definition.type.rpe else None,
        target_reps=target if definition.type.reps else None,
        target_tempo=_tempo(definition, target),
        target_weight=target_weight if definition.type.weight else None,
        target_rpe=config.target_rpe if definition.type.rpe else None,
        rest=definition.rest,
    )


def _rated(performed: _Set, offset: float) -> _Set:
    """Shift the rating of a set by how the day went."""
    if performed.rpe is not None:
        performed.rpe = min(max(performed.rpe + offset, RPE_STEP), 10.0)
    return performed


def _tempo(definition: ExerciseDefinition, count: int) -> list[int]:
    """Return the phases of a repetition, or the single phase of a hold of `count` seconds."""
    if definition.type.reps:
        return list(definition.type.phases)
    return [count]


def _seconds_per_rep(definition: ExerciseDefinition, count: int) -> int | None:
    return sum(_tempo(definition, count)) or None


def _snap(weight: float, increment: float) -> float:
    return round(weight / increment) * increment if increment else 0.0


def _advance(config: ExerciseConfig, progress: _Progress, interval: int, *, stalled: bool) -> None:
    """Apply double progression: raise the reps first, the load once the rep range is exhausted."""
    progress.performed += 1
    if stalled or progress.performed % interval != 0:
        return

    progress.counter += config.rep_step
    if progress.counter <= config.rep_range[1]:
        return

    if config.increment > 0:
        progress.counter = config.rep_range[0]
        progress.load += config.increment
    else:
        progress.counter = config.rep_range[1]


def _routines(
    profile: Profile,
    config: dict[str, ExerciseConfig],
    exercises: dict[str, Exercise],
    progress: dict[str, _Progress],
) -> dict[str, Routine]:
    """Create the routines, targeting the working loads the history ends with."""
    return {
        plan.name: Routine(
            id=profile.id * 100 + index,
            user_id=profile.id,
            name=plan.name,
            notes=plan.notes,
            archived=plan.archived,
            sections=[
                RoutineSection(
                    position=position,
                    rounds=section.rounds,
                    parts=[
                        part
                        for offset, name in enumerate(section.exercises)
                        for part in [
                            _activity(
                                2 * offset + 1, config[name], progress[name], exercises[name]
                            ),
                            _rest(2 * offset + 2, EXERCISES[name].rest),
                        ]
                    ],
                )
                for position, section in enumerate(plan.sections, start=1)
            ],
        )
        for index, plan in enumerate(profile.routines, start=1)
    }


def _activity(
    position: int, config: ExerciseConfig, progress: _Progress, exercise: Exercise
) -> RoutineActivity:
    definition = EXERCISES[config.name]
    return RoutineActivity(
        position=position,
        exercise=exercise,
        reps=progress.counter if definition.type.reps else 0,
        tempo=_tempo(definition, progress.counter),
        weight=progress.load if definition.type.weight else 0.0,
        rpe=config.target_rpe if definition.type.rpe else 0.0,
        automatic=False,
        # A hold is counted down by default.
        countdown=not definition.type.reps,
        sides=_sides(definition, config),
    )


def _sides(definition: ExerciseDefinition, config: ExerciseConfig) -> int:
    """
    Return the sides of an exercise of a persona.

    An exercise the persona alternates is alternating, the sides of any other exercise mirror
    `Sides::for_laterality` in `crates/domain/src/training.rs`.
    """
    if config.alternating:
        return ALTERNATING
    return PER_SIDE if definition.laterality == UNILATERAL else COMBINED


def _rest(position: int, rest: int) -> RoutineActivity:
    return RoutineActivity(
        position=position,
        reps=0,
        tempo=[rest],
        weight=0.0,
        rpe=0.0,
        automatic=rest <= AUTOMATIC_REST,
    )


def _workouts(
    profile: Profile,
    records: list[_Record],
    routines: dict[str, Routine],
    exercises: dict[str, Exercise],
) -> list[Workout]:
    config = {c.name: c for c in profile.exercises}
    measured: dict[str, int] = {}
    workouts = []
    for record in records:
        measurements: list[WorkoutExerciseMeasurement] = []
        for name in dict.fromkeys(s.exercise for s in record.sets):
            if name not in MEASUREMENTS:
                continue
            first, change = MEASUREMENTS[name]
            value = round(first + change * measured.get(name, 0), 2)
            measured[name] = measured.get(name, 0) + 1
            sides = (
                [(LEFT, value), (RIGHT, round(value + RIGHT_MEASUREMENT_OFFSET, 2))]
                if _sides(EXERCISES[name], config[name]) != COMBINED
                else [(0, value)]
            )
            measurements.extend(
                WorkoutExerciseMeasurement(exercise=exercises[name], side=side, value=v)
                for side, v in sides
            )
        workouts.append(
            Workout(
                user_id=profile.id,
                date=record.date,
                notes=record.notes,
                routine=routines[record.routine],
                elements=_elements(record, config, exercises),
                exercise_notes=[
                    WorkoutExerciseNote(exercise=exercises[name], notes=notes)
                    for name, notes in record.exercise_notes
                ],
                exercise_measurements=measurements,
            )
        )
    return workouts


def _elements(
    record: _Record, config: dict[str, ExerciseConfig], exercises: dict[str, Exercise]
) -> list[WorkoutElement]:
    elements: list[WorkoutElement] = []

    for performed in record.sets:
        sides = _sides(EXERCISES[performed.exercise], config[performed.exercise])
        position = len(elements) + 1
        elements.extend(
            WorkoutSet(
                position=position + offset,
                exercise=exercises[performed.exercise],
                reps=performed.reps,
                time=performed.time,
                weight=performed.weight,
                rpe=performed.rpe,
                target_reps=performed.target_reps,
                target_tempo=performed.target_tempo or None,
                target_weight=performed.target_weight,
                target_rpe=performed.target_rpe,
                countdown=performed.target_reps is None and bool(performed.target_tempo),
                side=side,
            )
            for offset, side in enumerate(SET_SIDES[sides])
        )
        if record.rests:
            elements.append(
                WorkoutRest(
                    position=len(elements) + 1,
                    target_time=performed.rest,
                    automatic=performed.rest <= AUTOMATIC_REST,
                )
            )

    return elements


def _schedule(
    profile: Profile, routines: dict[str, Routine]
) -> tuple[list[ScheduleRotation], list[ScheduleSlot]]:
    schedule = profile.schedule

    if schedule.rotation is None:
        return (
            [],
            [
                ScheduleSlot(
                    user_id=profile.id,
                    weekday=weekday,
                    position=1,
                    routine_id=routines[schedule.routines[slot]].id,
                )
                for slot, weekday in enumerate(schedule.weekdays)
            ],
        )

    rotation = ScheduleRotation(
        id=1,
        user_id=profile.id,
        name=schedule.rotation,
        routines=[
            ScheduleRotationRoutine(position=position, routine_id=routines[name].id)
            for position, name in enumerate(schedule.routines, start=1)
        ],
    )
    return (
        [rotation],
        [
            ScheduleSlot(user_id=profile.id, weekday=weekday, position=1, rotation_id=rotation.id)
            for weekday in schedule.weekdays
        ],
    )
