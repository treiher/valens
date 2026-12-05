"""Values mirrored from the domain crate, kept in sync by hand."""

# Mirrors `MuscleID` in `crates/domain/src/exercise.rs`
MUSCLE_IDS = frozenset(
    {1, 11, 12, 21, 22, 31, 32, 33, 41, 42, 51, 61, 62, 71, 72, 73, 74, 81, 82, 83, 91}
)

# Mirrors `Force` in `crates/domain/src/exercise.rs`
FORCE_IDS = frozenset({1, 2, 3})

# Mirrors `Mechanic` in `crates/domain/src/exercise.rs`
MECHANIC_IDS = frozenset({1, 2})

# Mirrors `Laterality` in `crates/domain/src/exercise.rs`
LATERALITY_IDS = frozenset({1, 2})

# Mirrors `Assistance` in `crates/domain/src/exercise.rs`
ASSISTANCE_IDS = frozenset({1, 2})

# Mirrors `Equipment` in `crates/domain/src/exercise.rs`
EQUIPMENT_IDS = frozenset({1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13})

# Mirrors `Category` in `crates/domain/src/exercise.rs`
CATEGORY_IDS = frozenset({1, 2, 3, 4})

# Mirrors `height` in `crates/domain/src/user.rs`
HEIGHT_MIN = 1
HEIGHT_MAX = 255

# Mirrors the skinfold fields in `crates/domain/src/body_fat.rs`
SKINFOLD_MIN = 1
SKINFOLD_MAX = 255

# Mirrors `Intensity` in `crates/domain/src/period.rs`
INTENSITY_MIN = 1
INTENSITY_MAX = 4

# Mirrors `Stimulus` in `crates/domain/src/exercise.rs`, bounding the stimulus and the stretch of
# a muscle of an exercise. An entry sets at least one of both values.
STIMULUS_MIN = 0
STIMULUS_MAX = 100

# Mirrors `Rounds` in `crates/domain/src/routine.rs`
ROUNDS_MIN = 1
ROUNDS_MAX = 999

# Mirrors `Reps` in `crates/domain/src/training.rs`
REPS_MAX = 999

# Mirrors `Time` in `crates/domain/src/training.rs`
TIME_MAX = 999

# Mirrors `Tempo` in `crates/domain/src/training.rs`
TEMPO_PHASES_MAX = 4

# Mirrors `Weight` in `crates/domain/src/training.rs`
WEIGHT_MAX = 999.99
WEIGHT_RESOLUTION = 0.01

# Mirrors `RPE` in `crates/domain/src/training.rs`
RPE_MIN = 0
RPE_MAX = 10
RPE_RESOLUTION = 0.5

# Mirrors `Sides` in `crates/domain/src/training.rs`
SIDES_IDS = frozenset({1, 2, 3})
SIDES_COMBINED = 1

# Mirrors `Side` in `crates/domain/src/training.rs`, whose unset value is the absent value
SIDE_IDS = frozenset({1, 2, 3})

# Mirrors the unset, left and right `Side` in `crates/domain/src/training.rs`, the unset value
# keying the measurement of a bilateral exercise; no measurement is taken for the alternating side
MEASUREMENT_SIDE_IDS = frozenset({0, 1, 2})

# Mirrors `Measurement` in `crates/domain/src/training.rs`
MEASUREMENT_MIN = -9999.99
MEASUREMENT_MAX = 9999.99
MEASUREMENT_RESOLUTION = 0.01

# Mirrors `Weekday` in `crates/domain/src/schedule.rs`
WEEKDAY_MIN = 1
WEEKDAY_MAX = 7
