from __future__ import annotations

import datetime
import enum

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Constraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    MetaData,
    String,
    UniqueConstraint,
    column,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Alembic's autogenerate does not support CHECK constraints
# (https://github.com/sqlalchemy/alembic/issues/508). CHECK constraints get lost when running
# "batch" migrations for SQLite and must be stated explicitly in the migration script
# (https://alembic.sqlalchemy.org/en/latest/batch.html#including-check-constraints).
# CHECK constraints are only specified at the table level to enable the schema to be kept identical
# when applying migrations despite the aforementioned limitations.


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Sex(enum.IntEnum):
    FEMALE = 0
    MALE = 1


class Role(enum.IntEnum):
    USER = 0
    ADMIN = 1


class User(Base):
    __tablename__ = "user"
    __table_args__ = (
        CheckConstraint(
            "typeof(height) = 'integer' or typeof(height) = 'null'",
            name="height_type_integer_or_null",
        ),
        # Upper bound mirrors `height` in `crates/domain/src/user.rs`
        CheckConstraint(column("height") > 0, name="height_gt_0"),
        CheckConstraint(column("height") <= 255, name="height_le_255"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    sex: Mapped[Sex] = mapped_column(Enum(Sex), nullable=False)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    role: Mapped[Role] = mapped_column(Enum(Role), nullable=False, server_default="USER")

    body_weight: Mapped[list[BodyWeight]] = relationship(
        "BodyWeight", backref="user", cascade="all, delete-orphan", passive_deletes=True
    )
    body_fat: Mapped[list[BodyFat]] = relationship(
        "BodyFat", backref="user", cascade="all, delete-orphan", passive_deletes=True
    )
    period: Mapped[list[Period]] = relationship(
        "Period", backref="user", cascade="all, delete-orphan", passive_deletes=True
    )
    exercises: Mapped[list[Exercise]] = relationship(
        "Exercise", backref="user", cascade="all, delete-orphan", passive_deletes=True
    )
    # Routines and schedule entries must be deleted by the ORM instead of the database-level
    # cascade, as the foreign keys of `routine_section` and `routine_activity` to `routine_part`
    # and of the schedule entries to `routine` are not cascading.
    routines: Mapped[list[Routine]] = relationship(
        "Routine", backref="user", cascade="all, delete-orphan"
    )
    workouts: Mapped[list[Workout]] = relationship(
        "Workout", backref="user", cascade="all, delete-orphan", passive_deletes=True
    )
    schedule_rotations: Mapped[list[ScheduleRotation]] = relationship(
        "ScheduleRotation", backref="user", cascade="all, delete-orphan"
    )
    schedule_slots: Mapped[list[ScheduleSlot]] = relationship(
        "ScheduleSlot", backref="user", cascade="all, delete-orphan"
    )


class Passkey(Base):
    __tablename__ = "passkey"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    credential_id: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    public_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sign_count: Mapped[int] = mapped_column(Integer, nullable=False)
    transports: Mapped[str] = mapped_column(String, nullable=False)
    aaguid: Mapped[str] = mapped_column(String, nullable=False)
    label: Mapped[str] = mapped_column(String, nullable=False)
    created: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    last_used: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)


class LoginLink(Base):
    __tablename__ = "login_link"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    token_hash: Mapped[str] = mapped_column(String, nullable=False)
    expires_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)


class DataVersion(Base):
    __tablename__ = "data_version"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    collection: Mapped[str] = mapped_column(String, primary_key=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class BodyWeight(Base):
    __tablename__ = "body_weight"
    __table_args__ = (
        CheckConstraint("typeof(weight) = 'real'", name="weight_type_real"),
        CheckConstraint(column("weight") > 0, name="weight_gt_0"),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    date: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    weight: Mapped[float] = mapped_column(Float, nullable=False)


class BodyFat(Base):
    __tablename__ = "body_fat"
    __table_args__ = (
        CheckConstraint(
            "typeof(chest) = 'integer' or typeof(chest) = 'null'",
            name="chest_type_integer_or_null",
        ),
        CheckConstraint(
            "typeof(abdominal) = 'integer' or typeof(abdominal) = 'null'",
            name="abdominal_type_integer_or_null",
        ),
        CheckConstraint(
            "typeof(thigh) = 'integer' or typeof(thigh) = 'null'",
            name="thigh_type_integer_or_null",
        ),
        CheckConstraint(
            "typeof(tricep) = 'integer' or typeof(tricep) = 'null'",
            name="tricep_type_integer_or_null",
        ),
        CheckConstraint(
            "typeof(subscapular) = 'integer' or typeof(subscapular) = 'null'",
            name="subscapular_type_integer_or_null",
        ),
        CheckConstraint(
            "typeof(suprailiac) = 'integer' or typeof(suprailiac) = 'null'",
            name="suprailiac_type_integer_or_null",
        ),
        CheckConstraint(
            "typeof(midaxillary) = 'integer' or typeof(midaxillary) = 'null'",
            name="midaxillary_type_integer_or_null",
        ),
        # Upper bounds mirror the skinfold fields in `crates/domain/src/body_fat.rs`
        CheckConstraint(column("chest") > 0, name="chest_gt_0"),
        CheckConstraint(column("abdominal") > 0, name="abdominal_gt_0"),
        CheckConstraint(column("thigh") > 0, name="thigh_gt_0"),
        CheckConstraint(column("tricep") > 0, name="tricep_gt_0"),
        CheckConstraint(column("subscapular") > 0, name="subscapular_gt_0"),
        CheckConstraint(column("suprailiac") > 0, name="suprailiac_gt_0"),
        CheckConstraint(column("midaxillary") > 0, name="midaxillary_gt_0"),
        CheckConstraint(column("chest") <= 255, name="chest_le_255"),
        CheckConstraint(column("abdominal") <= 255, name="abdominal_le_255"),
        CheckConstraint(column("thigh") <= 255, name="thigh_le_255"),
        CheckConstraint(column("tricep") <= 255, name="tricep_le_255"),
        CheckConstraint(column("subscapular") <= 255, name="subscapular_le_255"),
        CheckConstraint(column("suprailiac") <= 255, name="suprailiac_le_255"),
        CheckConstraint(column("midaxillary") <= 255, name="midaxillary_le_255"),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    date: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    chest: Mapped[int | None] = mapped_column(Integer)
    abdominal: Mapped[int | None] = mapped_column(Integer)
    thigh: Mapped[int | None] = mapped_column(Integer)
    tricep: Mapped[int | None] = mapped_column(Integer)
    subscapular: Mapped[int | None] = mapped_column(Integer)
    suprailiac: Mapped[int | None] = mapped_column(Integer)
    midaxillary: Mapped[int | None] = mapped_column(Integer)


class Period(Base):
    __tablename__ = "period"
    __table_args__ = (
        CheckConstraint("typeof(intensity) = 'integer'", name="intensity_type_integer"),
        # Bounds mirror `Intensity` in `crates/domain/src/period.rs`
        CheckConstraint(column("intensity") >= 1, name="intensity_ge_1"),
        CheckConstraint(column("intensity") <= 4, name="intensity_le_4"),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    date: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    intensity: Mapped[int] = mapped_column(Integer, nullable=False)


class Exercise(Base):
    __tablename__ = "exercise"
    __table_args__ = (
        UniqueConstraint("user_id", "name"),
        CheckConstraint(
            "typeof(force) = 'integer' or typeof(force) = 'null'",
            name="force_type_integer_or_null",
        ),
        CheckConstraint(
            "typeof(mechanic) = 'integer' or typeof(mechanic) = 'null'",
            name="mechanic_type_integer_or_null",
        ),
        CheckConstraint(
            "typeof(laterality) = 'integer' or typeof(laterality) = 'null'",
            name="laterality_type_integer_or_null",
        ),
        CheckConstraint(
            "typeof(assistance) = 'integer' or typeof(assistance) = 'null'",
            name="assistance_type_integer_or_null",
        ),
        CheckConstraint(
            "typeof(category) = 'integer' or typeof(category) = 'null'",
            name="category_type_integer_or_null",
        ),
        # Bounds mirror the exercise properties in `crates/domain/src/exercise.rs`
        CheckConstraint(column("force") >= 1, name="force_ge_1"),
        CheckConstraint(column("force") <= 3, name="force_le_3"),
        CheckConstraint(column("mechanic") >= 1, name="mechanic_ge_1"),
        CheckConstraint(column("mechanic") <= 2, name="mechanic_le_2"),
        CheckConstraint(column("laterality") >= 1, name="laterality_ge_1"),
        CheckConstraint(column("laterality") <= 2, name="laterality_le_2"),
        CheckConstraint(column("assistance") >= 1, name="assistance_ge_1"),
        CheckConstraint(column("assistance") <= 2, name="assistance_le_2"),
        CheckConstraint(column("category") >= 1, name="category_ge_1"),
        CheckConstraint(column("category") <= 4, name="category_le_4"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    notes: Mapped[str | None] = mapped_column(String)
    force: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mechanic: Mapped[int | None] = mapped_column(Integer, nullable=True)
    laterality: Mapped[int | None] = mapped_column(Integer, nullable=True)
    assistance: Mapped[int | None] = mapped_column(Integer, nullable=True)
    category: Mapped[int | None] = mapped_column(Integer, nullable=True)

    muscles: Mapped[list[ExerciseMuscle]] = relationship(
        "ExerciseMuscle", backref="exercise", cascade="all, delete-orphan"
    )
    equipment: Mapped[list[ExerciseEquipment]] = relationship(
        "ExerciseEquipment", backref="exercise", cascade="all, delete-orphan"
    )
    sets: Mapped[list[WorkoutSet]] = relationship(
        "WorkoutSet", back_populates="exercise", cascade="all, delete-orphan"
    )
    routine_activities: Mapped[list[RoutineActivity]] = relationship(
        "RoutineActivity", back_populates="exercise", cascade="all, delete-orphan"
    )
    exercise_notes: Mapped[list[WorkoutExerciseNote]] = relationship(
        "WorkoutExerciseNote", back_populates="exercise", cascade="all, delete-orphan"
    )
    exercise_measurements: Mapped[list[WorkoutExerciseMeasurement]] = relationship(
        "WorkoutExerciseMeasurement", back_populates="exercise", cascade="all, delete-orphan"
    )


class ExerciseMuscle(Base):
    __tablename__ = "exercise_muscle"
    __table_args__ = (
        UniqueConstraint("user_id", "exercise_id", "muscle_id"),
        CheckConstraint("typeof(muscle_id) = 'integer'", name="muscle_id_integer"),
        CheckConstraint("typeof(stimulus) = 'integer'", name="stimulus_integer"),
        CheckConstraint("typeof(stretch) = 'integer'", name="stretch_integer"),
        # Bounds mirror `Stimulus` in `crates/domain/src/exercise.rs`. An entry sets at least one
        # of both values.
        CheckConstraint(column("stimulus") >= 0, name="stimulus_ge_0"),
        CheckConstraint(column("stimulus") <= 100, name="stimulus_le_100"),
        CheckConstraint(column("stretch") >= 0, name="stretch_ge_0"),
        CheckConstraint(column("stretch") <= 100, name="stretch_le_100"),
        CheckConstraint(column("stimulus") + column("stretch") >= 1, name="stimulus_or_stretch"),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), nullable=False, primary_key=True
    )
    exercise_id: Mapped[int] = mapped_column(
        ForeignKey("exercise.id", ondelete="CASCADE"), nullable=False, primary_key=True
    )
    muscle_id: Mapped[int] = mapped_column(Integer, nullable=False, primary_key=True)
    stimulus: Mapped[int] = mapped_column(Integer, nullable=False)
    stretch: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ExerciseEquipment(Base):
    __tablename__ = "exercise_equipment"
    __table_args__ = (
        UniqueConstraint("user_id", "exercise_id", "equipment"),
        CheckConstraint("typeof(equipment) = 'integer'", name="equipment_integer"),
        # Bounds mirror `Equipment` in `crates/domain/src/exercise.rs`
        CheckConstraint(column("equipment") >= 1, name="equipment_ge_1"),
        CheckConstraint(column("equipment") <= 13, name="equipment_le_13"),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), nullable=False, primary_key=True
    )
    exercise_id: Mapped[int] = mapped_column(
        ForeignKey("exercise.id", ondelete="CASCADE"), nullable=False, primary_key=True
    )
    equipment: Mapped[int] = mapped_column(Integer, nullable=False, primary_key=True)


class Routine(Base):
    __tablename__ = "routine"
    __table_args__ = (UniqueConstraint("user_id", "name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    notes: Mapped[str | None] = mapped_column(String)
    archived: Mapped[bool] = mapped_column(default=False)

    sections: Mapped[list[RoutineSection]] = relationship(
        "RoutineSection", back_populates="routine", cascade="all, delete-orphan"
    )
    workouts: Mapped[list[Workout]] = relationship("Workout", back_populates="routine")


class RoutinePart(Base):
    __tablename__ = "routine_part"
    __table_args__: tuple[CheckConstraint, ...] = (
        CheckConstraint("typeof(position) = 'integer'", name="position_type_integer"),
        CheckConstraint("typeof(type) = 'text'", name="type_type_text"),
        CheckConstraint(column("position") > 0, name="position_gt_0"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(String, nullable=False)
    routine_section_id: Mapped[int | None] = mapped_column(
        ForeignKey("routine_section.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)

    section: Mapped[RoutineSection] = relationship(
        "RoutineSection",
        back_populates="parts",
        foreign_keys=[routine_section_id],
    )

    __mapper_args__ = {  # noqa: RUF012
        "polymorphic_identity": "routine_part",
        "polymorphic_on": type,
    }


class RoutineSection(RoutinePart):
    __tablename__ = "routine_section"
    __table_args__ = (
        CheckConstraint("typeof(rounds) = 'integer'", name="rounds_type_integer"),
        CheckConstraint(column("rounds") > 0, name="rounds_gt_0"),
    )

    id: Mapped[int] = mapped_column(Integer, ForeignKey("routine_part.id"), primary_key=True)
    routine_id: Mapped[int | None] = mapped_column(ForeignKey("routine.id", ondelete="CASCADE"))
    rounds: Mapped[int] = mapped_column(Integer, nullable=False)

    parts: Mapped[list[RoutinePart]] = relationship(
        "RoutinePart",
        back_populates="section",
        cascade="all, delete-orphan",
        foreign_keys=RoutinePart.routine_section_id,
    )
    routine: Mapped[Routine] = relationship("Routine", back_populates="sections")

    __mapper_args__ = {  # noqa: RUF012
        "polymorphic_identity": "routine_section",
        "polymorphic_load": "selectin",
        "inherit_condition": id == RoutinePart.id,
    }


class RoutineActivity(RoutinePart):
    __tablename__ = "routine_activity"
    __table_args__ = (
        CheckConstraint("typeof(reps) = 'integer'", name="reps_type_integer"),
        CheckConstraint(column("reps") >= 0, name="reps_ge_0"),
        CheckConstraint("json_valid(tempo)", name="tempo_valid_json"),
        CheckConstraint("json_type(tempo) = 'array'", name="tempo_type_array"),
        CheckConstraint("typeof(weight) = 'real'", name="weight_type_real"),
        CheckConstraint(column("weight") >= 0, name="weight_ge_0"),
        CheckConstraint("typeof(rpe) = 'real'", name="rpe_type_real"),
        # Bounds mirror `RPE` in `crates/domain/src/training.rs`
        CheckConstraint(column("rpe") >= 0, name="rpe_ge_0"),
        CheckConstraint(column("rpe") <= 10, name="rpe_le_10"),
        CheckConstraint("typeof(sides) = 'integer'", name="sides_type_integer"),
        # Bounds mirror `Sides` in `crates/domain/src/training.rs`
        CheckConstraint(column("sides") >= 1, name="sides_ge_1"),
        CheckConstraint(column("sides") <= 3, name="sides_le_3"),
        CheckConstraint("typeof(countdown) = 'integer'", name="countdown_type_integer"),
        CheckConstraint(column("countdown") >= 0, name="countdown_ge_0"),
        CheckConstraint(column("countdown") <= 1, name="countdown_le_1"),
    )

    id: Mapped[int] = mapped_column(Integer, ForeignKey("routine_part.id"), primary_key=True)
    exercise_id: Mapped[int | None] = mapped_column(ForeignKey("exercise.id", ondelete="CASCADE"))
    reps: Mapped[int]
    tempo: Mapped[list[int]] = mapped_column(JSON)
    weight: Mapped[float] = mapped_column(Float)
    rpe: Mapped[float] = mapped_column(Float)
    automatic: Mapped[bool]
    countdown: Mapped[bool] = mapped_column(default=False)
    sides: Mapped[int] = mapped_column(default=1)

    exercise: Mapped[Exercise] = relationship("Exercise", back_populates="routine_activities")

    __mapper_args__ = {  # noqa: RUF012
        "polymorphic_identity": "routine_activity",
        "polymorphic_load": "selectin",
        "inherit_condition": id == RoutinePart.id,
    }


class ScheduleRotation(Base):
    __tablename__ = "schedule_rotation"
    __table_args__ = (UniqueConstraint("user_id", "name"),)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)

    routines: Mapped[list[ScheduleRotationRoutine]] = relationship(
        "ScheduleRotationRoutine", back_populates="rotation", cascade="all, delete-orphan"
    )


class ScheduleRotationRoutine(Base):
    __tablename__ = "schedule_rotation_routine"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id", "rotation_id"],
            ["schedule_rotation.user_id", "schedule_rotation.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("typeof(position) = 'integer'", name="position_type_integer"),
        CheckConstraint(column("position") > 0, name="position_gt_0"),
    )

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rotation_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    routine_id: Mapped[int] = mapped_column(ForeignKey("routine.id"), nullable=False)

    rotation: Mapped[ScheduleRotation] = relationship("ScheduleRotation", back_populates="routines")
    routine: Mapped[Routine] = relationship("Routine")


class ScheduleSlot(Base):
    __tablename__ = "schedule_slot"
    __table_args__ = (
        UniqueConstraint("user_id", "weekday", "position"),
        ForeignKeyConstraint(
            ["user_id", "rotation_id"],
            ["schedule_rotation.user_id", "schedule_rotation.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("typeof(weekday) = 'integer'", name="weekday_type_integer"),
        # Bounds mirror `Weekday` in `crates/domain/src/schedule.rs`
        CheckConstraint(column("weekday") >= 1, name="weekday_ge_1"),
        CheckConstraint(column("weekday") <= 7, name="weekday_le_7"),
        CheckConstraint("typeof(position) = 'integer'", name="position_type_integer"),
        CheckConstraint(column("position") > 0, name="position_gt_0"),
        CheckConstraint(
            "(routine_id IS NULL) != (rotation_id IS NULL)", name="routine_xor_rotation"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    routine_id: Mapped[int | None] = mapped_column(ForeignKey("routine.id"))
    rotation_id: Mapped[int | None] = mapped_column(Integer)

    routine: Mapped[Routine] = relationship("Routine")
    # `viewonly` avoids writing `user_id` through the composite foreign key, which would overlap
    # with the `user` relationship
    rotation: Mapped[ScheduleRotation] = relationship("ScheduleRotation", viewonly=True)


class Workout(Base):
    __tablename__ = "workout"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    routine_id: Mapped[int | None] = mapped_column(ForeignKey("routine.id", ondelete="CASCADE"))
    date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    notes: Mapped[str | None] = mapped_column(String)

    routine: Mapped[Routine] = relationship("Routine", back_populates="workouts")
    elements: Mapped[list[WorkoutElement]] = relationship(
        "WorkoutElement", back_populates="workout", cascade="all, delete-orphan"
    )
    exercise_notes: Mapped[list[WorkoutExerciseNote]] = relationship(
        "WorkoutExerciseNote", back_populates="workout", cascade="all, delete-orphan"
    )
    exercise_measurements: Mapped[list[WorkoutExerciseMeasurement]] = relationship(
        "WorkoutExerciseMeasurement", back_populates="workout", cascade="all, delete-orphan"
    )


class WorkoutExerciseNote(Base):
    __tablename__ = "workout_exercise_note"

    workout_id: Mapped[int] = mapped_column(
        ForeignKey("workout.id", ondelete="CASCADE"), primary_key=True
    )
    exercise_id: Mapped[int] = mapped_column(
        ForeignKey("exercise.id", ondelete="CASCADE"), primary_key=True
    )
    notes: Mapped[str] = mapped_column(String, nullable=False)

    workout: Mapped[Workout] = relationship("Workout", back_populates="exercise_notes")
    exercise: Mapped[Exercise] = relationship("Exercise", back_populates="exercise_notes")


class WorkoutExerciseMeasurement(Base):
    __tablename__ = "workout_exercise_measurement"
    __table_args__ = (
        CheckConstraint("typeof(side) = 'integer'", name="side_type_integer"),
        CheckConstraint("typeof(value) = 'real'", name="value_type_real"),
        # Bounds mirror the unset, left and right `Side` and `Measurement` in
        # `crates/domain/src/training.rs`
        CheckConstraint(column("side") >= 0, name="side_ge_0"),
        CheckConstraint(column("side") <= 2, name="side_le_2"),
        CheckConstraint(column("value") >= -9999.99, name="value_ge_min"),
        CheckConstraint(column("value") <= 9999.99, name="value_le_max"),
    )

    workout_id: Mapped[int] = mapped_column(
        ForeignKey("workout.id", ondelete="CASCADE"), primary_key=True
    )
    exercise_id: Mapped[int] = mapped_column(
        ForeignKey("exercise.id", ondelete="CASCADE"), primary_key=True
    )
    side: Mapped[int] = mapped_column(Integer, primary_key=True)
    value: Mapped[float] = mapped_column(Float, nullable=False)

    workout: Mapped[Workout] = relationship("Workout", back_populates="exercise_measurements")
    exercise: Mapped[Exercise] = relationship("Exercise", back_populates="exercise_measurements")


class WorkoutElement(Base):
    __tablename__ = "workout_element"
    __table_args__: tuple[Constraint, ...] = (
        CheckConstraint(
            "typeof(position) = 'integer'",
            name="position_type_integer",
        ),
        CheckConstraint("typeof(type) = 'text'", name="type_type_text"),
        CheckConstraint(
            "typeof(automatic) = 'integer'",
            name="automatic_type_integer",
        ),
        CheckConstraint(column("position") > 0, name="position_gt_0"),
        CheckConstraint(column("automatic") >= 0, name="rpe_ge_0"),
        CheckConstraint(column("automatic") <= 1, name="rpe_le_1"),
    )

    workout_id: Mapped[int] = mapped_column(
        ForeignKey("workout.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str]
    automatic: Mapped[bool] = mapped_column(default=False)

    workout: Mapped[Workout] = relationship("Workout", back_populates="elements")

    __mapper_args__ = {  # noqa: RUF012
        "polymorphic_identity": "activity",
        "polymorphic_on": "type",
    }


class WorkoutSet(WorkoutElement):
    __tablename__ = "workout_set"
    __table_args__ = (
        CheckConstraint(
            "typeof(position) = 'integer'",
            name="position_type_integer",
        ),
        CheckConstraint(
            "typeof(reps) = 'integer' or typeof(reps) = 'null'",
            name="reps_type_integer_or_null",
        ),
        CheckConstraint(
            "typeof(time) = 'integer' or typeof(time) = 'null'",
            name="time_type_integer_or_null",
        ),
        CheckConstraint(
            "typeof(weight) = 'real' or typeof(weight) = 'null'",
            name="weight_type_real_or_null",
        ),
        CheckConstraint(
            "typeof(rpe) = 'real' or typeof(rpe) = 'null'",
            name="rpe_type_real_or_null",
        ),
        CheckConstraint(
            "typeof(target_reps) = 'integer' or typeof(target_reps) = 'null'",
            name="target_reps_type_integer_or_null",
        ),
        CheckConstraint(
            "json_valid(target_tempo) or target_tempo is null",
            name="target_tempo_valid_json_or_null",
        ),
        CheckConstraint(
            "json_type(target_tempo) = 'array' or target_tempo is null",
            name="target_tempo_type_array_or_null",
        ),
        CheckConstraint(
            "typeof(target_weight) = 'real' or typeof(target_weight) = 'null'",
            name="target_weight_type_real_or_null",
        ),
        CheckConstraint(
            "typeof(target_rpe) = 'real' or typeof(target_rpe) = 'null'",
            name="target_rpe_type_real_or_null",
        ),
        CheckConstraint(
            "typeof(side) = 'integer' or typeof(side) = 'null'",
            name="side_type_integer_or_null",
        ),
        CheckConstraint(column("position") > 0, name="position_gt_0"),
        CheckConstraint(column("reps") > 0, name="reps_gt_0"),
        CheckConstraint(column("time") > 0, name="time_gt_0"),
        CheckConstraint(column("weight") > 0, name="weight_gt_0"),
        # Bounds of `rpe` and `target_rpe` mirror `RPE` in `crates/domain/src/training.rs`
        CheckConstraint(column("rpe") > 0, name="rpe_gt_0"),
        CheckConstraint(column("rpe") <= 10, name="rpe_le_10"),
        CheckConstraint(column("target_reps") > 0, name="target_reps_gt_0"),
        CheckConstraint("json_array_length(target_tempo) > 0", name="target_tempo_length_gt_0"),
        CheckConstraint(column("target_weight") > 0, name="target_weight_gt_0"),
        CheckConstraint(column("target_rpe") > 0, name="target_rpe_gt_0"),
        CheckConstraint(column("target_rpe") <= 10, name="target_rpe_le_10"),
        # Bounds mirror `Side` in `crates/domain/src/training.rs`, whose unset value is stored as
        # NULL
        CheckConstraint(column("side") >= 1, name="side_ge_1"),
        CheckConstraint(column("side") <= 3, name="side_le_3"),
        CheckConstraint("typeof(countdown) = 'integer'", name="countdown_type_integer"),
        CheckConstraint(column("countdown") >= 0, name="countdown_ge_0"),
        CheckConstraint(column("countdown") <= 1, name="countdown_le_1"),
        ForeignKeyConstraint(
            ["workout_id", "position"],
            [WorkoutElement.workout_id, WorkoutElement.position],
            ondelete="CASCADE",
        ),
    )

    workout_id: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    exercise_id: Mapped[int] = mapped_column(
        ForeignKey("exercise.id", ondelete="CASCADE"), nullable=False
    )
    reps: Mapped[int | None]
    time: Mapped[int | None]
    weight: Mapped[float | None] = mapped_column(Float)
    rpe: Mapped[float | None] = mapped_column(Float)
    target_reps: Mapped[int | None]
    target_tempo: Mapped[list[int] | None] = mapped_column(JSON(none_as_null=True))
    target_weight: Mapped[float | None] = mapped_column(Float)
    target_rpe: Mapped[float | None] = mapped_column(Float)
    side: Mapped[int | None]
    countdown: Mapped[bool] = mapped_column(default=False)

    exercise: Mapped[Exercise] = relationship("Exercise", back_populates="sets")

    __mapper_args__ = {  # noqa: RUF012
        "polymorphic_identity": "set",
        "polymorphic_load": "selectin",
    }


class WorkoutRest(WorkoutElement):
    __tablename__ = "workout_rest"
    __table_args__ = (
        CheckConstraint(
            "typeof(position) = 'integer'",
            name="position_type_integer",
        ),
        CheckConstraint(
            "typeof(target_time) = 'integer' or typeof(target_time) = 'null'",
            name="target_time_type_integer_or_null",
        ),
        CheckConstraint(column("position") > 0, name="position_gt_0"),
        CheckConstraint(column("target_time") > 0, name="target_time_gt_0"),
        ForeignKeyConstraint(
            ["workout_id", "position"],
            [WorkoutElement.workout_id, WorkoutElement.position],
            ondelete="CASCADE",
        ),
    )

    workout_id: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    target_time: Mapped[int | None]

    __mapper_args__ = {  # noqa: RUF012
        "polymorphic_identity": "rest",
        "polymorphic_load": "selectin",
    }
