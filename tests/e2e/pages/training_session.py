from __future__ import annotations

import re
import uuid
from typing import TYPE_CHECKING, Literal

from playwright.sync_api import expect

from .base import BasePage, Dialog, phase_bar_fills
from .exercises import ExerciseListDialog
from .utils import expect_stretch_per_muscle, get_text, parse_float, parse_int

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page


def parse_set(text: str) -> tuple[int | None, int | None, float | None, float | None]:
    """Parse the values of a set in the form they are shown in one cell."""
    reps = re.match(r"^(\d+)(?![\d.]| s| kg)", text)
    time = re.search(r"(\d+) s\b", text)
    weight = re.search(r"([\d.]+) kg", text)
    rpe = re.search(r"@ ([\d.]+)", text)
    return (
        int(reps.group(1)) if reps else None,
        int(time.group(1)) if time else None,
        float(weight.group(1)) if weight else None,
        float(rpe.group(1)) if rpe else None,
    )


class TrainingSessionPage(BasePage):
    def __init__(self, page: Page, session_id: int, base_url: str | None = None) -> None:
        super().__init__(page, base_url)

        self.session_id = session_id
        self.replace_exercise_dialog: ExerciseListDialog = ExerciseListDialog(page)
        self.session_exercise_notes_dialog: SessionExerciseNotesDialog = SessionExerciseNotesDialog(
            page
        )
        self.exercise_notes_dialog: ExerciseNotesDialog = ExerciseNotesDialog(page)
        self.one_rep_max_dialog: OneRepMaxCalculatorDialog = OneRepMaxCalculatorDialog(page)
        self.drop_set_dialog: DropSetCalculatorDialog = DropSetCalculatorDialog(page)

    @property
    def path(self) -> str:
        return f"/training_session/{uuid.UUID(int=self.session_id)}"

    def expect_stretch_per_muscle(self, muscle: str, sets: str, minutes: str) -> None:
        expect_stretch_per_muscle(self.page, muscle, sets, minutes)

    def expect_page(self) -> None:
        expect(self.page).to_have_url(re.compile(r"/training_session/[^/]+$"))

    def expect_view_mode(self) -> None:
        expect(self.page.get_by_test_id("session-notes")).to_be_hidden()

    def expect_edit_mode(self) -> None:
        expect(self.page.get_by_test_id("session-notes")).to_be_visible()

    def edit(self) -> None:
        if self.fab_has_icon("edit"):
            self.fab().click()
        self.expect_edit_mode()

    def view(self) -> None:
        if not self.fab_has_icon("edit"):
            self.fab().click()
        self.expect_view_mode()

    def save(self) -> None:
        self.expect_fab("save")
        self.fab().click()
        self.wait_until_idle()

    def get_sets(self) -> list[tuple[int | None, int | None, float | None, float | None]]:
        self.expect_view_mode()
        sets: list[tuple[int | None, int | None, float | None, float | None]] = []
        for row in self.page.locator("table tr").all():
            sides = row.get_by_test_id("set-side-values").all()
            if sides:
                texts = [get_text(side) for side in sides]
                sets.extend(parse_set(text) for text in texts if text not in {"", "\u2013"})
                continue
            tds = [td.inner_text().strip() for td in row.locator("td").all()]
            if len(tds) == 6:
                sets.append(
                    (parse_int(tds[1]), parse_int(tds[2]), parse_float(tds[3]), parse_float(tds[4]))
                )
        return sets

    def get_side_rows(self) -> list[list[str]]:
        self.expect_view_mode()
        return [
            [get_text(side) for side in row.get_by_test_id("set-side-values").all()]
            for row in self.page.get_by_test_id("set-sides-row").all()
        ]

    def tap_set_marker(self, index: int) -> None:
        self.page.get_by_test_id("set-number").nth(index).click()

    def get_form(self) -> list[tuple[int | None, int | None, float | None, float | None]]:
        self.expect_edit_mode()
        return [
            (
                parse_int(tds[0]),
                parse_int(tds[1]),
                parse_float(tds[2]),
                parse_float(tds[3]),
            )
            for row in self.page.locator("table tr").all()
            for tds in [[td.input_value() for td in row.locator("input").all()]]
            if len(tds) == 4
        ]

    def get_form_input_modes(self) -> list[str | None]:
        self.expect_edit_mode()
        return [
            inp.get_attribute("inputmode")
            for row in self.page.locator("table tr").all()
            for inputs_in_row in [row.locator("input").all()]
            if len(inputs_in_row) == 4
            for inp in inputs_in_row
        ][:4]

    def set_form(
        self, index: int, values: tuple[int | None, int | None, float | None, float | None]
    ) -> None:
        self.set_form_text(index, tuple(str(v) if v is not None else "" for v in values))

    def get_form_text(self, index: int) -> tuple[str, ...]:
        self.expect_edit_mode()
        return tuple(inp.input_value() for inp in self._form_inputs(index))

    def set_form_text(self, index: int, values: tuple[str, ...]) -> None:
        self.expect_edit_mode()
        for inp, val in zip(self._form_inputs(index), values, strict=False):
            inp.fill(val)

    def expect_form_error(self, error: str) -> None:
        expect(self.page.get_by_text(error)).to_be_visible()

    def _form_inputs(self, index: int) -> list[Locator]:
        return [
            inputs_in_row
            for row in self.page.locator("table tr").all()
            for inputs_in_row in [row.locator("input").all()]
            if len(inputs_in_row) == 4
        ][index]

    def set_row(self, index: int) -> Locator:
        """Return the row holding the fields of the set at `index`."""
        return self._form_inputs(index)[0].locator("xpath=ancestor::tr[1]")

    def first_field(self, index: int) -> Locator:
        return self._form_inputs(index)[0]

    def set_action(self, index: int) -> Locator:
        return self.set_row(index).get_by_test_id("set-action")

    def field(self, index: int, label: str) -> Locator:
        """Return the input field labeled `label` of the set at `index`."""
        return self.set_row(index).get_by_label(label, exact=True)

    def focus_field(self, index: int, label: str) -> None:
        self.field(index, label).focus()

    def blur_field(self, index: int, label: str) -> None:
        self.field(index, label).blur()

    def press_tab_in_field(self, index: int, label: str) -> None:
        self.field(index, label).press("Tab")

    def expect_field_focused(self, index: int, label: str) -> None:
        expect(self.field(index, label)).to_be_focused()

    def stepper(self, index: int, label: str, direction: Literal["up", "down"]) -> Locator:
        """Return the up or down button of the field labeled `label` of the set at `index`."""
        cell = self.field(index, label).locator("xpath=ancestor::td[1]")
        return cell.get_by_test_id(f"step-{direction}")

    def step(self, index: int, label: str, direction: Literal["up", "down"]) -> None:
        self.stepper(index, label, direction).click()

    def tap_disabled_stepper(
        self, index: int, label: str, direction: Literal["up", "down"]
    ) -> None:
        # Playwright waits for an element marked by `aria-disabled` to become enabled.
        self.stepper(index, label, direction).click(force=True)

    def get_up_stepper_gap(self, index: int, label: str) -> float:
        """Return the distance between the up button of a field and the top of the field."""
        field = self.field(index, label).bounding_box()
        stepper = self.stepper(index, label, "up").bounding_box()
        assert field is not None
        assert stepper is not None
        return field["y"] - (stepper["y"] + stepper["height"])

    def get_set_row_height(self, index: int) -> float:
        box = self.set_row(index).bounding_box()
        assert box is not None
        return box["height"]

    def expect_steppers(self, index: int, label: str, *, visible: bool) -> None:
        for direction in ("up", "down"):
            stepper = expect(self.stepper(index, label, direction))
            if visible:
                stepper.to_be_visible()
            else:
                stepper.to_be_hidden()

    def expect_stepper_disabled(
        self, index: int, label: str, direction: Literal["up", "down"], *, disabled: bool
    ) -> None:
        stepper = expect(self.stepper(index, label, direction))
        if disabled:
            stepper.to_have_attribute("aria-disabled", "true")
        else:
            stepper.not_to_have_attribute("aria-disabled", "true")

    def insert_set_value(self, button_index: int = 0) -> None:
        """Insert the values of a button below the current set, such as its target."""
        self.page.get_by_test_id("set-value").nth(button_index).click()

    def record_target(self, index: int) -> Locator:
        """Return the value needed for a recent record below a field of the set at `index`."""
        return self.set_row(index).get_by_test_id("record-target")

    def get_set_numbers(self, count: int) -> list[str]:
        expect(self.page.get_by_test_id("set-number").nth(count - 1)).to_be_visible()
        return [
            element.inner_text().strip()
            for element in self.page.get_by_test_id("set-number").all()[:count]
        ]

    def expect_set_count(self, count: int) -> None:
        expect(self.page.get_by_test_id("set-number")).to_have_count(count)

    def get_set_sides(self) -> list[str]:
        return [
            get_text(number.get_by_test_id("set-side"))
            if number.get_by_test_id("set-side").count()
            else ""
            for number in self.page.get_by_test_id("set-number").all()
        ]

    def countdown_seconds(self) -> int:
        text = self.countdown.inner_text().strip()
        return int(text.removesuffix(" s"))

    def start_pause_countdown(self) -> None:
        self.countdown.click()

    def expect_countdown_seconds(self, seconds: int) -> None:
        expect(self.countdown).to_have_text(f"{seconds} s")

    def expect_countdown(self) -> None:
        expect(self.countdown).to_be_visible()

    @property
    def countdown(self) -> Locator:
        return self.page.get_by_test_id("countdown")

    def click_set_tempo_bar(self, index: int = 0) -> None:
        self.page.get_by_test_id("set-tempo-bar").nth(index).click()

    def expect_set_tempo_bar(self) -> None:
        expect(self.page.get_by_test_id("set-tempo-bar")).to_be_visible()

    def expect_no_set_tempo_bar(self) -> None:
        expect(self.page.get_by_test_id("set-tempo-bar")).to_have_count(0)

    def expect_no_countdown(self) -> None:
        expect(self.countdown).to_have_count(0)

    def get_phase_bar_fills(self) -> list[float]:
        return phase_bar_fills(self.page)

    def expect_phase_bar_fill_to_exceed(self, index: int, width: float) -> None:
        fill = self.page.get_by_test_id("phase-bar-fill").nth(index).element_handle()
        self.page.wait_for_function(
            "([fill, width]) => fill.getBoundingClientRect().width > width", arg=[fill, width]
        )

    def record_frames(self) -> None:
        """Record the countdown and the fill of its first phase on every frame."""
        self.page.evaluate(
            """() => {
                window.__frames = [];
                const record = () => {
                    const countdown = document.querySelector("[data-testid=countdown]");
                    const fill = document.querySelector("[data-testid=phase-bar-fill]");
                    window.__frames.push([
                        countdown ? countdown.innerText.split("\\n")[0] : "",
                        fill ? fill.getBoundingClientRect().width : 0,
                    ]);
                    requestAnimationFrame(record);
                };
                requestAnimationFrame(record);
            }"""
        )

    def expect_recorded_countdowns(self, seconds: list[int]) -> None:
        """Wait until the recorded frames show the countdown at `seconds` in direct succession."""
        self.page.wait_for_function(
            """(expected) => window.__frames
                .map(([text]) => text)
                .filter((text, i, texts) => text !== "" && text !== texts[i - 1])
                .join()
                .includes(expected.join())""",
            arg=[f"{s} s" for s in seconds],
        )

    def get_recorded_frames(self) -> list[tuple[str, float]]:
        return [(text, fill) for text, fill in self.page.evaluate("window.__frames")]

    def expect_phase_bar(self, segments: int) -> None:
        bar = self.page.get_by_test_id("phase-bar")
        expect(bar).to_be_visible()
        expect(bar.locator("> div")).to_have_count(segments)

    def expect_countdown_running(self, *, running: bool) -> None:
        expect(self.countdown).to_have_attribute("data-state", "running" if running else "waiting")

    def expect_set_tempo_bar_state(self, state: Literal["stopped", "running", "paused"]) -> None:
        expect(self.page.get_by_test_id("set-tempo-bar")).to_have_attribute("data-state", state)

    def get_set_values(self) -> list[str]:
        return [get_text(value) for value in self.page.get_by_test_id("set-value").all()]

    def get_notes(self) -> str:
        self.expect_edit_mode()
        return self.page.get_by_test_id("session-notes").input_value()

    def set_notes(self, text: str) -> None:
        self.expect_edit_mode()
        self.page.get_by_test_id("session-notes").fill(text)

    def get_displayed_notes(self) -> str:
        self.expect_view_mode()
        return get_text(self.page.get_by_test_id("session-notes-text"))

    def activate_set_action(self, index: int = 0) -> None:
        self.page.get_by_test_id("set-action").nth(index).click()

    def expect_set_action_button_disabled(self, index: int = 0) -> None:
        self.expect_edit_mode()
        expect(self.page.get_by_test_id("set-action").nth(index)).to_be_disabled()

    def expand_set_history(self, index: int = 0) -> None:
        self.page.get_by_test_id("set-history").nth(index).click()

    def get_set_history(self) -> list[list[str]]:
        return [
            [get_text(value) for value in session.get_by_test_id("set-value").all()]
            for session in self.page.get_by_test_id("set-history-session").all()
        ]

    def insert_set_history_value(self, session_index: int, set_index: int) -> None:
        self.page.get_by_test_id("set-history-session").nth(session_index).get_by_test_id(
            "set-value"
        ).nth(set_index).click()

    def count_form_rows(self) -> int:
        return len(self.get_form())

    def end_training_session(self) -> None:
        self.page.get_by_test_id("activity-bar-end-session").click()
        self.dialog.wait_until_open()
        self.page.get_by_test_id("activity-bar-end-session-confirm").click()
        self.dialog.wait_until_closed()

    def cancel_end_training_session(self) -> None:
        self.page.get_by_test_id("activity-bar-end-session").click()
        self.dialog.wait_until_open()
        self.page.get_by_test_id("activity-bar-end-session-cancel").click()
        self.dialog.wait_until_closed()

    def expect_end_training_session_visible(self) -> None:
        expect(self.page.get_by_test_id("activity-bar-end-session")).to_be_visible()

    def expect_end_training_session_hidden(self) -> None:
        expect(self.page.get_by_test_id("activity-bar-end-session")).to_be_hidden()

    def open_exercise_options(self, exercise_idx: int = 0) -> None:
        self.page.get_by_test_id("item-options").nth(exercise_idx).click()
        self.page.get_by_test_id("options-menu").wait_for(state="visible")

    def calculate_1rm(self, exercise_idx: int = 0) -> None:
        self.open_exercise_options(exercise_idx)
        self.page.get_by_test_id("options-1rm").click()
        self.one_rep_max_dialog.wait_until_open()

    def calculate_drop_sets(self, exercise_idx: int = 0) -> None:
        self.open_exercise_options(exercise_idx)
        self.page.get_by_test_id("options-drop-set").click()
        self.drop_set_dialog.wait_until_open()

    def expect_drop_set_option_hidden(self, exercise_idx: int = 0) -> None:
        self.open_exercise_options(exercise_idx)
        expect(self.page.get_by_test_id("options-drop-set")).to_be_hidden()

    def open_replace_exercise_dialog(self, exercise_idx: int = 0) -> None:
        self.open_exercise_options(exercise_idx)
        self.page.get_by_test_id("options-replace-exercise").click()
        self.replace_exercise_dialog.wait_until_open()

    def replace_exercise(self, name: str, exercise_idx: int = 0) -> None:
        self.open_replace_exercise_dialog(exercise_idx)
        self.replace_exercise_dialog.clear_filter()
        self.replace_exercise_dialog.select_exercise(name)
        self.wait_until_idle()

    def add_same_exercise(self, exercise_idx: int = 0) -> None:
        self.open_exercise_options(exercise_idx)
        self.page.get_by_test_id("options-add-same-exercise").click()
        self.wait_until_idle()

    def remove_exercise(self, exercise_idx: int = 0) -> None:
        self.open_exercise_options(exercise_idx)
        self.page.get_by_test_id("options-remove-exercise").click()
        self.wait_until_idle()

    def edit_session_exercise_notes(self, note: str, exercise_idx: int = 0) -> None:
        self.open_session_exercise_notes_dialog(exercise_idx)
        self.session_exercise_notes_dialog.set_note(note)
        self.session_exercise_notes_dialog.save()
        self.wait_until_idle()

    def open_session_exercise_notes_dialog(self, exercise_idx: int = 0) -> None:
        self.open_exercise_options(exercise_idx)
        self.page.get_by_test_id("options-show-session-notes").click()
        self.session_exercise_notes_dialog.wait_until_open()

    def get_session_exercise_measurement(self, exercise_idx: int = 0) -> str:
        return get_text(self.page.get_by_test_id("session-exercise-measurement").nth(exercise_idx))

    def click_session_exercise_measurement(self, exercise_idx: int = 0) -> None:
        self.page.get_by_test_id("session-exercise-measurement").nth(exercise_idx).click()
        self.session_exercise_notes_dialog.wait_until_open()

    def expect_no_session_exercise_measurement(self) -> None:
        expect(self.page.get_by_test_id("session-exercise-measurement")).to_have_count(0)

    def get_session_exercise_notes(self, exercise_idx: int = 0) -> str:
        return (
            self.page.get_by_test_id("session-exercise-notes")
            .nth(exercise_idx)
            .inner_text()
            .strip()
        )

    def click_session_exercise_notes(self, exercise_idx: int = 0) -> None:
        self.page.get_by_test_id("session-exercise-notes").nth(exercise_idx).click()
        self.session_exercise_notes_dialog.wait_until_open()

    def get_exercise_notes(self, exercise_idx: int = 0) -> str:
        return get_text(self.page.get_by_test_id("exercise-notes").nth(exercise_idx))

    def click_exercise_notes(self, exercise_idx: int = 0) -> None:
        self.page.get_by_test_id("exercise-notes").nth(exercise_idx).click()
        self.exercise_notes_dialog.wait_until_open()

    def set_exercise_notes(self, notes: str) -> None:
        self.exercise_notes_dialog.set_notes(notes)
        self.exercise_notes_dialog.save()
        self.wait_until_idle()


class SessionExerciseNotesDialog(Dialog):
    def get_note(self) -> str:
        return self.root.get_by_test_id("session-exercise-notes-input").input_value()

    def set_note(self, note: str) -> None:
        self.root.get_by_test_id("session-exercise-notes-input").fill(note)

    def get_previous_notes(self) -> list[str]:
        return [
            element.inner_text().strip()
            for element in self.root.get_by_test_id("previous-session-exercise-note").all()
        ]

    def reuse_previous_note(self, idx: int = 0) -> None:
        self.root.get_by_test_id("session-exercise-notes-reuse").nth(idx).click()

    def measurement_input(self, field: str = "measurement") -> Locator:
        """Return the field "measurement", "left" or "right"."""
        return self.root.get_by_test_id(f"session-exercise-measurement-input-{field}")

    def get_measurement(self, field: str = "measurement") -> str:
        return self.measurement_input(field).input_value()

    def set_measurement(self, value: str, field: str = "measurement") -> None:
        self.measurement_input(field).fill(value)

    def type_measurement(self, text: str, field: str = "measurement") -> None:
        """Replace the value key by key, as `fill` refuses text a number field rejects."""
        self.measurement_input(field).select_text()
        self.measurement_input(field).press_sequentially(text)

    def get_previous_measurements(self) -> list[str]:
        return [
            element.inner_text().strip()
            for element in self.root.get_by_test_id("previous-session-exercise-measurement").all()
        ]

    def reuse_previous_measurement(self, idx: int = 0) -> None:
        self.root.get_by_test_id("session-exercise-measurement-reuse").nth(idx).click()

    def expect_save_disabled(self) -> None:
        expect(self.root.get_by_test_id("dialog-save")).to_be_disabled()


class ExerciseNotesDialog(Dialog):
    def countdown_seconds(self) -> int:
        text = self.countdown.inner_text().strip()
        return int(text.removesuffix(" s"))

    def start_pause_countdown(self) -> None:
        self.countdown.click()

    def expect_countdown_seconds(self, seconds: int) -> None:
        expect(self.countdown).to_have_text(f"{seconds} s")

    def expect_countdown(self) -> None:
        expect(self.countdown).to_be_visible()

    @property
    def countdown(self) -> Locator:
        return self.page.get_by_test_id("countdown")

    def get_notes(self) -> str:
        return self.root.get_by_test_id("exercise-notes-input").input_value()

    def set_notes(self, notes: str) -> None:
        self.root.get_by_test_id("exercise-notes-input").fill(notes)


class OneRepMaxCalculatorDialog(Dialog):
    def get_weight(self) -> str:
        return self.root.get_by_test_id("1rm-weight").input_value()

    def get_reps(self) -> str:
        return self.root.get_by_test_id("1rm-reps").input_value()

    def set_weight(self, weight: float) -> None:
        self.root.get_by_test_id("1rm-weight").fill(str(weight))

    def set_reps(self, reps: int) -> None:
        self.root.get_by_test_id("1rm-reps").fill(str(reps))

    def get_table_row(self, percentage: int) -> tuple[str, str]:
        """Return (reps, weight) for a given percentage row."""
        rows = self.root.locator("table tbody tr").all()
        for row in rows:
            cells = row.locator("td").all()
            if cells[0].inner_text().strip() == str(percentage):
                return (
                    cells[1].inner_text().strip(),
                    cells[2].inner_text().strip(),
                )
        msg = f"Row for {percentage}% not found"
        raise ValueError(msg)


class DropSetCalculatorDialog(Dialog):
    def get_start_weight(self) -> str:
        return self.root.get_by_test_id("drop-set-start-weight").input_value()

    def get_drop_percentage(self) -> str:
        return self.root.get_by_test_id("drop-set-drop-percentage").input_value()

    def get_increment(self) -> str:
        return self.root.get_by_test_id("drop-set-increment").input_value()

    def set_start_weight(self, weight: float) -> None:
        self.root.get_by_test_id("drop-set-start-weight").fill(str(weight))

    def set_drop_percentage(self, percentage: float) -> None:
        self.root.get_by_test_id("drop-set-drop-percentage").fill(str(percentage))

    def set_increment(self, increment: str) -> None:
        self.root.get_by_test_id("drop-set-increment").select_option(increment)

    def has_fill(self) -> bool:
        return self.root.get_by_test_id("drop-set-fill").count() > 0

    def fill_sets(self) -> None:
        self.root.get_by_test_id("drop-set-fill").click()
        self.wait_until_closed()

    def get_rows(self) -> list[tuple[str, str, str]]:
        """Return (nominal_pct, actual_pct, weight) for all rows."""
        rows = self.root.locator("table tbody tr").all()
        result = []
        for row in rows:
            cells = row.locator("td").all()
            result.append(
                (
                    cells[0].inner_text().strip(),
                    cells[1].inner_text().strip(),
                    cells[2].inner_text().strip(),
                )
            )
        return result
