from __future__ import annotations

import os
import re
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from shutil import copytree
from subprocess import PIPE, STDOUT, run
from tempfile import TemporaryDirectory

import brotli
import pytest
from playwright.sync_api import (
    Browser,
    Dialog,
    Page,
    Request,
    Route,
    TimeoutError as PlaywrightTimeoutError,
    ViewportSize,
    expect,
)

import tests.utils
from valens import app, models
from valens.config import create_config_file

from .const import (
    BASE_URL,
    CURRENT_WORKOUT_EXERCISES,
    PORT,
    PREVIOUS_WORKOUT_EXERCISES,
    TODAY,
    UPDATE_BASE_URL,
    UPDATE_PORT,
    USER,
    USERNAMES,
    VALENS,
)
from .io import run_server
from .pages import (
    AboutDialog,
    AdminDialog,
    BasePage,
    BodyFatPage,
    BodyWeightPage,
    CatalogPage,
    DropSetCalculatorDialog,
    ExercisePage,
    ExercisesPage,
    FfmiPage,
    HomePage,
    LoginPage,
    MenstrualCyclePage,
    MetronomeTimerStopwatchDialog,
    NotFoundPage,
    OneRepMaxCalculatorDialog,
    ProfileDialog,
    RoutinePage,
    RoutineRest,
    RoutineSet,
    RoutinesPage,
    SchedulePage,
    SettingsDialog,
    TrainingSessionPage,
    TrainingSessionsPage,
    UpdateDialog,
)


@pytest.fixture(autouse=True)
def backend_server() -> Generator[Path, None, None]:
    """Start the backend server with a fresh database for each test."""

    with TemporaryDirectory() as tmp_dir:
        data_dir = Path(tmp_dir)
        db_file = data_dir / "test.db"
        config = create_config_file(data_dir, db_file)

        with app.app_context():
            app.config["DATABASE"] = f"sqlite:///{db_file}"
            app.config["SECRET_KEY"] = b"TEST_KEY"
            tests.utils.init_db_data(today=TODAY)

        with run_server(
            f"{VALENS} run --port {PORT}", {"VALENS_CONFIG": str(config), **os.environ}
        ):
            yield config


def login(page: Page, base_url: str | None = None) -> None:
    login_page = LoginPage(page, base_url)
    login_page.goto()
    login_page.login(USERNAMES[0])


def test_login(page: Page) -> None:
    login_page = LoginPage(page)
    login_page.goto()

    login_page.login(USERNAMES[0])

    p = HomePage(page)
    p.expect_page()
    p.navbar.expect_synchronization_to_be_finished()
    p.expect_loading_to_be_finished()


def test_splash_screen(browser: Browser) -> None:
    # Block the service worker so that the aborted WebAssembly module is not served from its cache
    context = browser.new_context(service_workers="block")
    try:
        page = context.new_page()
        p = LoginPage(page)

        page.route(WASM_MODULE_URL, lambda route: route.abort())
        page.goto(BASE_URL, wait_until="commit")
        p.expect_splash_screen()

        page.unroute(WASM_MODULE_URL)
        page.reload()
        p.expect_page()
        p.expect_no_splash_screen()
    finally:
        context.close()


def test_splash_screen_theme(browser: Browser) -> None:
    # Block the service worker so that the aborted WebAssembly module is not served from its cache
    context = browser.new_context(service_workers="block", color_scheme="light")
    try:
        page = context.new_page()
        p = LoginPage(page)
        page.add_init_script('localStorage.setItem("settings", \'{"theme":"Dark"}\')')

        page.route(WASM_MODULE_URL, lambda route: route.abort())
        page.goto(BASE_URL, wait_until="commit")
        p.expect_splash_screen()
        p.expect_dark_theme()
    finally:
        context.close()


def test_synchronization_indicator(browser: Browser) -> None:
    # Block the service worker so `page.route` can intercept the API requests it would
    # otherwise handle out of the page's reach
    context = browser.new_context(service_workers="block")
    try:
        page = context.new_page()
        login(page)

        p = HomePage(page)
        p.expect_page()
        p.navbar.expect_synchronization_to_be_finished()

        held: list[Route] = []
        released = False

        def hold_reads(route: Route) -> None:
            # Hold the read requests to keep the triggered synchronization in progress
            if route.request.method == "GET" and not released:
                held.append(route)
            else:
                route.continue_()

        page.route("**/api/**", hold_reads)

        p.navbar.refresh_data()

        p.navbar.expect_synchronization_in_progress()

        released = True
        for route in held:
            route.continue_()

        p.navbar.expect_synchronization_to_be_finished()
    finally:
        context.close()


def test_logout(page: Page) -> None:
    login(page)

    home_page = HomePage(page)
    home_page.expect_page()
    home_page.navbar.logout()

    LoginPage(page).expect_page()


def test_login_with_enter_key(page: Page) -> None:
    login_page = LoginPage(page)
    login_page.goto()

    login_page.login_with_enter(USERNAMES[0])

    HomePage(page).expect_page()


def test_login_invalid_username(page: Page) -> None:
    login_page = LoginPage(page)
    login_page.goto()

    login_page.submit_username("unknown_user")

    expect(login_page.error_message).to_be_visible()
    expect(login_page.error_message).to_have_text("User not found")


def test_login_username_too_long(page: Page) -> None:
    login_page = LoginPage(page)
    login_page.goto()

    login_page.submit_username("a" * 65)

    # Error messages are written as fragments and capitalized where shown on their own
    expect(login_page.error_message).to_have_text("Name must be 64 characters or fewer (65 > 64)")


def test_login_error_reset_on_input(page: Page) -> None:
    login_page = LoginPage(page)
    login_page.goto()

    login_page.submit_username("")
    expect(login_page.error_message).to_be_visible()

    login_page.type_username("a")
    expect(login_page.error_message).not_to_be_visible()


def test_login_redirect_if_authenticated(page: Page) -> None:
    login(page)

    LoginPage(page).goto(expect_page=False)

    HomePage(page).expect_page()


def test_home_links(page: Page) -> None:
    login(page)

    home_page = HomePage(page)
    home_page.expect_page()

    home_page.go_to_training_sessions()
    training_sessions_page = TrainingSessionsPage(page)
    training_sessions_page.expect_page()
    training_sessions_page.navbar.go_back()
    home_page.expect_page()

    home_page.go_to_schedule()
    schedule_page = SchedulePage(page)
    schedule_page.expect_page()
    schedule_page.navbar.go_back()
    home_page.expect_page()

    home_page.go_to_routines()
    routine_page = RoutinesPage(page)
    routine_page.expect_page()
    routine_page.navbar.go_back()
    home_page.expect_page()

    home_page.go_to_exercises()
    exercises_page = ExercisesPage(page)
    exercises_page.expect_page()
    exercises_page.navbar.go_back()
    home_page.expect_page()

    home_page.go_to_body_weight()
    body_weight_page = BodyWeightPage(page)
    body_weight_page.expect_page()
    body_weight_page.navbar.go_back()
    home_page.expect_page()

    home_page.go_to_body_fat()
    body_fat_page = BodyFatPage(page)
    body_fat_page.expect_page()
    body_fat_page.navbar.go_back()
    home_page.expect_page()

    home_page.go_to_ffmi()
    ffmi_page = FfmiPage(page)
    ffmi_page.expect_page()
    ffmi_page.navbar.go_back()
    home_page.expect_page()

    home_page.go_to_menstrual_cycle()
    menstrual_cycle_page = MenstrualCyclePage(page)
    menstrual_cycle_page.expect_page()
    menstrual_cycle_page.navbar.go_back()
    home_page.expect_page()


# The narrowest viewport of current phones, where the layout has the least room
NARROW_VIEWPORT = ViewportSize(width=360, height=780)


def goto_training_session_form(page: Page) -> BasePage:
    p = TrainingSessionPage(page, USER.workouts[-1].id)
    p.goto()
    p.edit()
    return p


def goto_training_charts(page: Page) -> BasePage:
    p = TrainingSessionsPage(page)
    p.goto()
    p.select_tab("charts")
    p.select_muscle("Hamstrings")
    return p


def goto_routine_activity_edit_dialog(page: Page) -> BasePage:
    p = RoutinePage(page, USER.routines[-1].id)
    p.goto()
    p.open_activity_edit_dialog(0, 0)
    return p


def goto_page(create: Callable[[Page], BasePage]) -> Callable[[Page], BasePage]:
    def goto(page: Page) -> BasePage:
        p = create(page)
        p.goto()
        return p

    return goto


def goto_tab(create: Callable[[Page], BasePage], tab: str) -> Callable[[Page], BasePage]:
    def goto(page: Page) -> BasePage:
        p = create(page)
        p.goto()
        p.select_tab(tab)
        return p

    return goto


NARROW_SCREEN_PAGES: list[tuple[str, Callable[[Page], BasePage]]] = [
    ("home", goto_page(HomePage)),
    ("training_sessions", goto_page(TrainingSessionsPage)),
    ("training_charts", goto_training_charts),
    ("training_session", goto_page(lambda page: TrainingSessionPage(page, USER.workouts[-1].id))),
    ("training_session_form", goto_training_session_form),
    ("schedule", goto_page(SchedulePage)),
    ("routines", goto_page(RoutinesPage)),
    ("routine", goto_page(lambda page: RoutinePage(page, USER.routines[-1].id))),
    (
        "routine_sessions",
        goto_tab(lambda page: RoutinePage(page, USER.routines[-1].id), "sessions"),
    ),
    ("routine_activity_edit_dialog", goto_routine_activity_edit_dialog),
    ("exercises", goto_page(ExercisesPage)),
    ("exercise", goto_page(lambda page: ExercisePage(page, USER.exercises[0].id))),
    (
        "exercise_sessions",
        goto_tab(lambda page: ExercisePage(page, USER.exercises[0].id), "sessions"),
    ),
    (
        "exercise_routines",
        goto_tab(lambda page: ExercisePage(page, USER.exercises[0].id), "routines"),
    ),
    ("exercise_charts", goto_tab(lambda page: ExercisePage(page, USER.exercises[0].id), "charts")),
    ("catalog", goto_page(lambda page: CatalogPage(page, "Barbell Bench Press"))),
    ("body_weight", goto_page(BodyWeightPage)),
    ("body_fat", goto_page(BodyFatPage)),
    ("menstrual_cycle", goto_page(MenstrualCyclePage)),
    ("ffmi", goto_page(FfmiPage)),
]


def test_no_horizontal_overflow_on_a_narrow_screen(page: Page) -> None:
    page.set_viewport_size(NARROW_VIEWPORT)

    login_page = LoginPage(page)
    login_page.goto()
    expect_no_horizontal_overflow(login_page, "login")

    login(page)

    for name, goto in NARROW_SCREEN_PAGES:
        p = goto(page)
        p.wait_until_idle()
        expect_no_horizontal_overflow(p, name)


def expect_no_horizontal_overflow(p: BasePage, name: str) -> None:
    try:
        p.expect_no_horizontal_overflow()
    except PlaywrightTimeoutError:
        pytest.fail(f"{name} is {p.horizontal_overflow} px wider than the screen")


def test_long_page_title_scrolls(page: Page) -> None:
    page.set_viewport_size(NARROW_VIEWPORT)
    name = routine_names_by_last_use()[0]
    routine = next(r for r in USER.routines if r.name == name)
    long_name = "Full body strength and conditioning for the off season"

    login(page)
    routines_page = RoutinesPage(page)
    routines_page.goto()
    routines_page.rename_item(0)
    routines_page.dialog.set_name(long_name)
    routines_page.dialog.save()

    p = RoutinePage(page, routine.id)
    p.goto()
    expect(p.page_title).to_have_text(long_name)
    p.navbar.expect_title_clipped(start=False, end=True)

    p.navbar.scroll_title_to_end()
    p.navbar.expect_title_clipped(start=True, end=False)


def test_training_session_title_links_to_the_routine(page: Page) -> None:
    routine = USER.routines[0]
    workout = next(w for w in USER.workouts if w.routine_id == routine.id)

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    expect(p.page_title).to_have_text(f"{workout.date} · {routine.name}")

    p.navbar.follow_title_link()

    routine_page = RoutinePage(page, routine.id)
    routine_page.expect_page()
    expect(routine_page.page_title).to_have_text(routine.name)


def test_ffmi_requires_height(page: Page) -> None:
    login_page = LoginPage(page)
    login_page.goto()
    login_page.login(USERNAMES[1])

    home_page = HomePage(page)
    home_page.expect_page()
    home_page.expect_ffmi_requires_height()

    ffmi_page = FfmiPage(page)
    ffmi_page.goto()
    ffmi_page.expect_height_missing_message()

    profile_dialog = ProfileDialog(page)
    profile_dialog.open()
    profile_dialog.edit_height("185")

    # The FFMI page reflects the new height without a manual refresh
    ffmi_page.expect_height_provided()

    ffmi_page.navbar.go_back()
    home_page.expect_page()
    # The home page reflects the new height without a manual refresh
    home_page.expect_ffmi_available()


def test_chart_hover_shows_values(page: Page) -> None:
    login(page)

    home_page = HomePage(page)
    home_page.expect_page()
    home_page.go_to_ffmi()

    ffmi_page = FfmiPage(page)
    ffmi_page.expect_page()
    ffmi_page.wait_until_idle()

    expect(ffmi_page.chart_tooltip).to_be_hidden()

    ffmi_page.hover_chart_center()
    expect(ffmi_page.chart_tooltip).to_be_visible()

    ffmi_page.page_title.hover()
    expect(ffmi_page.chart_tooltip).to_be_hidden()


@pytest.mark.chromium_only
def test_chart_touch_shows_values(page: Page) -> None:
    login(page)

    ffmi_page = FfmiPage(page)
    ffmi_page.goto()
    ffmi_page.expect_page()
    ffmi_page.wait_until_idle()

    expect(ffmi_page.chart_tooltip).to_be_hidden()

    ffmi_page.touch_chart_center()
    expect(ffmi_page.chart_tooltip).to_be_visible()

    ffmi_page.release_touch()


def test_chart_resized_on_window_resize(page: Page) -> None:
    login(page)

    ffmi_page = FfmiPage(page)
    ffmi_page.goto()
    ffmi_page.expect_page()
    ffmi_page.wait_until_idle()

    width = ffmi_page.chart_width()

    viewport = page.viewport_size
    assert viewport
    page.set_viewport_size({"width": viewport["width"] // 2, "height": viewport["height"]})

    ffmi_page.expect_chart_width_changed(width)


def test_add_user_with_height(page: Page) -> None:
    login(page)

    admin = AdminDialog(page)
    admin.open()

    admin.add_user("Dave", "182")

    expect(admin.user_row("Dave")).to_be_visible()
    expect(admin.user_row("182")).to_be_visible()
    admin.expect_user_role("Dave", "user")


def test_add_user_with_admin_role(page: Page) -> None:
    login(page)

    admin = AdminDialog(page)
    admin.open()

    admin.add_user("Dave", "182", role="admin")

    expect(admin.user_row("Dave")).to_be_visible()
    admin.expect_user_role("Dave", "admin")


def test_edit_user_role(page: Page) -> None:
    login(page)

    admin = AdminDialog(page)
    admin.open()
    admin.expect_user_role(USERNAMES[1], "user")

    admin.edit_user_role(USERNAMES[1], "admin")

    admin.expect_user_role(USERNAMES[1], "admin")


def test_administration_hidden_for_non_admin(page: Page) -> None:
    login_page = LoginPage(page)
    login_page.goto()
    login_page.login(USERNAMES[1])

    home_page = HomePage(page)
    home_page.expect_page()

    home_page.navbar.expect_no_administration()


def test_administration_shown_for_admin(page: Page) -> None:
    login(page)

    home_page = HomePage(page)
    home_page.expect_page()

    admin = AdminDialog(page)
    admin.open()
    admin.expect_open()


def test_administration_edit_user_name_selection(page: Page) -> None:
    login(page)

    admin = AdminDialog(page)
    admin.open()

    assert admin.get_user_name_selection(USERNAMES[0]) == USERNAMES[0]


def test_administration_nested_dialog_closed_with_escape_key(page: Page) -> None:
    login(page)

    admin = AdminDialog(page)
    admin.open()
    admin.open_edit_user_dialog(USERNAMES[0])

    admin.dialog.close_with_escape()
    admin.expect_open()

    admin.close_with_escape()


def test_role_change_outside_app_without_relogin(page: Page, backend_server: Path) -> None:
    login(page)

    home_page = HomePage(page)
    home_page.expect_page()

    run(
        f"{VALENS} user update {USERNAMES[0]} --role user".split(),
        check=True,
        stdout=PIPE,
        stderr=STDOUT,
        env={"VALENS_CONFIG": str(backend_server), **os.environ},
    )
    home_page.reload()

    home_page.navbar.expect_no_administration()


def test_sign_out_after_user_deleted_outside_app(page: Page, backend_server: Path) -> None:
    login(page)

    home_page = HomePage(page)
    home_page.expect_page()

    run(
        f"{VALENS} user delete {USERNAMES[0]}".split(),
        check=True,
        stdout=PIPE,
        stderr=STDOUT,
        env={"VALENS_CONFIG": str(backend_server), **os.environ},
    )
    home_page.reload()

    LoginPage(page).expect_page()


def test_last_admin_role_change_rejected(page: Page) -> None:
    login(page)

    admin = AdminDialog(page)
    admin.open()
    admin.open_edit_user_dialog(USERNAMES[0])
    admin.select_role("user")
    admin.dialog.click_save()

    admin.notification.expect_error()
    admin.notification.expect_reason("Last administrator cannot be demoted")
    admin.notification.expect_action("Edit user")
    admin.dialog.cancel()

    admin.expect_user_role(USERNAMES[0], "admin")


def test_last_admin_delete_rejected(page: Page) -> None:
    login(page)

    admin = AdminDialog(page)
    admin.open()
    admin.open_delete_user_dialog(USERNAMES[0])
    admin.dialog.click_delete()

    admin.notification.expect_error()
    admin.notification.expect_reason("Last administrator cannot be deleted")
    admin.notification.expect_action("Delete user")
    admin.dialog.no()

    admin.expect_user_role(USERNAMES[0], "admin")


def test_administration_of_demoted_admin(page: Page) -> None:
    login(page)

    admin = AdminDialog(page)
    admin.open()

    # A second administrator is required so that demoting user 1 is permitted
    admin.edit_user_role(USERNAMES[1], "admin")
    admin.edit_user_role(USERNAMES[0], "user")

    admin.expect_not_authorized()

    admin.close()
    admin.navbar.expect_no_administration()


def test_profile_edit_name_and_height(page: Page) -> None:
    login_page = LoginPage(page)
    login_page.goto()
    login_page.login(USERNAMES[1])

    home_page = HomePage(page)
    home_page.expect_page()

    profile = ProfileDialog(page)
    profile.open()
    profile.edit_name("Robert")

    profile.open()
    profile.expect_name("Robert")
    profile.edit_height("185")

    profile.open()
    profile.expect_height("185")


def test_settings_dialog_rpe_survives_a_reload(page: Page) -> None:
    login(page)
    p = HomePage(page)

    settings = SettingsDialog(page)
    settings.open()
    settings.expect_open()

    settings.expect_rpe(enabled=True)
    settings.disable_rpe()
    settings.expect_rpe(enabled=False)
    settings.close()

    p.reload()
    settings.open()

    settings.expect_rpe(enabled=False)


def test_settings_dialog_theme_survives_a_reload(page: Page) -> None:
    login(page)
    p = HomePage(page)

    settings = SettingsDialog(page)
    settings.open()
    settings.choose_theme("Dark")

    p.expect_dark_theme()

    settings.close()
    p.reload()

    p.expect_dark_theme()

    settings.open()
    settings.choose_theme("System")

    p.expect_no_theme()


def test_body_weight_add(page: Page) -> None:
    login(page)
    p = BodyWeightPage(page)
    p.goto()
    p.fab().click()
    p.dialog.wait_until_open()

    date = p.dialog.get_date()
    weight = "123.4"

    p.dialog.cancel()

    assert p.table.get_value(1, 1, 1) != date
    assert p.table.get_value(1, 1, 2) != weight

    p.fab().click()
    p.dialog.wait_until_open()

    p.dialog.set_weight(weight)

    assert p.table.get_value(1, 1, 1) != date
    assert p.table.get_value(1, 1, 2) != weight

    p.dialog.save()

    p.table.expect_value(1, 1, 1, date)
    p.table.expect_value(1, 1, 2, weight)


def test_body_weight_edit(page: Page) -> None:
    date = str(USER.body_weight[-1].date)
    weight = str(USER.body_weight[-1].weight)
    new_weight = "123.4"

    login(page)
    p = BodyWeightPage(page)
    p.goto()

    p.table.expect_value(1, 1, 1, date)
    p.table.expect_value(1, 1, 2, weight)

    p.edit_item(0)
    p.dialog.set_weight(new_weight)
    p.dialog.cancel()

    p.table.expect_value(1, 1, 1, date)
    p.table.expect_value(1, 1, 2, weight)

    p.edit_item(0)
    p.dialog.set_weight(new_weight)
    p.dialog.save()

    p.table.expect_value(1, 1, 1, date)
    p.table.expect_value(1, 1, 2, new_weight)


def test_body_weight_delete(page: Page) -> None:
    date_1 = str(USER.body_weight[-1].date)
    weight = str(USER.body_weight[-1].weight)
    date_2 = str(USER.body_weight[-2].date)

    login(page)
    p = BodyWeightPage(page)
    p.goto()

    p.table.expect_value(1, 1, 1, date_1)
    p.table.expect_value(1, 1, 2, weight)

    p.delete_item(0)
    p.dialog.no()

    p.table.expect_value(1, 1, 1, date_1)
    p.table.expect_value(1, 1, 2, weight)

    p.delete_item(0)
    p.dialog.delete()

    p.table.expect_value(1, 1, 1, date_2)


def test_body_fat_add(page: Page) -> None:
    login(page)
    p = BodyFatPage(page)
    p.goto()
    p.fab().click()
    p.dialog.wait_until_open()

    p.dialog.cancel()

    current_values = {
        v.date.isoformat(): {
            "tricep": v.tricep or "-",
            "suprailiac": v.suprailiac or "-",
            "thigh": v.thigh or "-",
            "chest": v.chest or "-",
            "abdominal": v.abdominal or "-",
            "subscapular": v.subscapular or "-",
            "midaxillary": v.midaxillary or "-",
        }
        for v in USER.body_fat
    }
    headers = {k.lower().split(" ")[0]: v for k, v in p.table.get_headers().items()}

    for row in range(1, 2):
        row_date = p.table.get_value(1, row, 1)
        for entry, value in current_values[row_date].items():
            assert p.table.get_value(1, row, headers[entry]) == str(value)

    items = (
        "tricep",
        "suprailiac",
        "thigh",
        "chest",
        "abdominal",
        "subscapular",
        "midaxillary",
    )
    values = ("1", "2", "3", "4", "5", "6", "7")

    p.fab().click()
    p.dialog.wait_until_open()
    p.dialog.set_jp7(values)
    p.dialog.save()

    p.table.expect_value(1, 1, 1, TODAY.isoformat())
    for item, value in zip(items, values, strict=False):
        p.table.expect_value(1, 1, headers[item], value)


def test_body_fat_edit(page: Page) -> None:
    body_fat = USER.body_fat[-1]
    date = str(body_fat.date)
    values = (
        str(body_fat.tricep) if body_fat.tricep else "-",
        str(body_fat.suprailiac) if body_fat.suprailiac else "-",
        str(body_fat.thigh) if body_fat.thigh else "-",
        str(body_fat.chest) if body_fat.chest else "-",
        str(body_fat.abdominal) if body_fat.abdominal else "-",
        str(body_fat.subscapular) if body_fat.subscapular else "-",
        str(body_fat.midaxillary) if body_fat.midaxillary else "-",
    )
    new_values = ("1", "2", "3", "4", "5", "6", "7")

    login(page)
    p = BodyFatPage(page)
    p.goto()

    p.table.expect_value(1, 1, 1, date)
    for i, v in enumerate(values, start=4):
        p.table.expect_value(1, 1, i, v)

    p.edit_item(0)
    p.dialog.set_jp7(new_values)
    p.dialog.cancel()

    p.table.expect_value(1, 1, 1, date)
    for i, v in enumerate(values, start=4):
        p.table.expect_value(1, 1, i, v)

    p.edit_item(0)
    p.dialog.set_jp7(new_values)
    p.dialog.save()

    p.table.expect_value(1, 1, 1, date)
    for i, v in enumerate(new_values, start=4):
        p.table.expect_value(1, 1, i, v)


def test_body_fat_delete(page: Page) -> None:
    date_1 = str(USER.body_fat[-1].date)
    date_2 = str(USER.body_fat[-2].date)

    login(page)
    p = BodyFatPage(page)
    p.goto()

    p.table.expect_value(1, 1, 1, date_1)

    p.delete_item(0)
    p.dialog.no()

    p.table.expect_value(1, 1, 1, date_1)

    p.delete_item(0)
    p.dialog.delete()

    p.table.expect_value(1, 1, 1, date_2)


def test_menstrual_cycle_add(page: Page) -> None:
    login(page)
    p = MenstrualCyclePage(page)
    p.goto()
    p.fab().click()
    p.dialog.wait_until_open()

    date = p.dialog.get_date()
    intensity = "4"

    p.dialog.cancel()

    assert p.table.get_value(1, 1, 1) != date
    assert p.table.get_value(1, 1, 2) != intensity

    p.fab().click()
    p.dialog.wait_until_open()

    p.dialog.set_intensity(intensity)

    assert p.table.get_value(1, 1, 1) != date
    assert p.table.get_value(1, 1, 2) != intensity

    p.dialog.save()

    p.table.expect_value(1, 1, 1, date)
    p.table.expect_value(1, 1, 2, intensity)


def test_menstrual_cycle_edit(page: Page) -> None:
    period = USER.period[-1]
    date = str(period.date)
    intensity = str(period.intensity)
    new_intensity = "4"

    assert intensity != new_intensity

    login(page)
    p = MenstrualCyclePage(page)
    p.goto()

    p.table.expect_value(1, 1, 1, date)
    p.table.expect_value(1, 1, 2, intensity)

    p.edit_item(0)
    p.dialog.set_intensity(new_intensity)
    p.dialog.cancel()

    p.table.expect_value(1, 1, 1, date)
    p.table.expect_value(1, 1, 2, intensity)

    p.edit_item(0)
    p.dialog.set_intensity(new_intensity)
    p.dialog.save()

    p.table.expect_value(1, 1, 1, date)
    p.table.expect_value(1, 1, 2, new_intensity)


def test_menstrual_cycle_delete(page: Page) -> None:
    period = USER.period[-1]
    date_1 = str(period.date)
    intensity = str(period.intensity)
    date_2 = str(USER.period[-2].date)

    login(page)
    p = MenstrualCyclePage(page)
    p.goto()

    p.table.expect_value(1, 1, 1, date_1)
    p.table.expect_value(1, 1, 2, intensity)

    p.delete_item(0)
    p.dialog.no()

    p.table.expect_value(1, 1, 1, date_1)
    p.table.expect_value(1, 1, 2, intensity)

    p.delete_item(0)
    p.dialog.delete()

    p.table.expect_value(1, 1, 1, date_2)


def test_training_sessions_add(page: Page) -> None:
    routine = USER.routines[-1].name

    login(page)
    training_sessions_page = TrainingSessionsPage(page)
    training_sessions_page.goto()
    training_sessions_page.fab().click()
    training_sessions_page.dialog.wait_until_open()
    date = training_sessions_page.dialog.get_date()
    training_sessions_page.dialog.cancel()

    assert training_sessions_page.get_item(0) != f"{date} · {routine}"

    training_sessions_page.add_training_session(routine)

    session_page = TrainingSessionPage(page, 0)
    session_page.expect_page()

    session_page.navbar.go_back()

    training_sessions_page.expect_page()
    training_sessions_page.expect_item(0, date, routine)


def stretching_workout() -> models.Workout:
    routine_id = next(r.id for r in USER.routines if r.name == "Stretching")
    workout = next(w for w in USER.workouts if w.routine_id == routine_id)
    assert all(
        isinstance(s, models.WorkoutSet) and s.exercise.name == "Exercise 7"
        for s in workout.elements
    ), "test data must contain a session of only a stretch-only exercise"
    return workout


def test_training_sessions_stretching_session(page: Page) -> None:
    workout = stretching_workout()
    index = sorted((w.date for w in USER.workouts), reverse=True).index(workout.date)

    login(page)
    p = TrainingSessionsPage(page)
    p.goto()

    p.expect_item(index, str(workout.date), "Stretching")
    p.expect_summary(index, "Load 2 · Set volume 0")


def test_exercise_stretch_sets(page: Page) -> None:
    workout = stretching_workout()
    exercise = next(s.exercise for s in workout.elements if isinstance(s, models.WorkoutSet))

    login(page)
    p = ExercisePage(page, exercise.id)
    p.goto()

    p.select_tab("charts")
    p.expect_chart_label("Stretch sets")


def test_training_session_stretch_per_muscle(page: Page) -> None:
    workout = stretching_workout()

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()

    p.expect_stretch_per_muscle("Hamstrings", "2", "2.5")


def test_training_sessions_muscle_charts(page: Page) -> None:
    login(page)
    p = TrainingSessionsPage(page)
    p.goto()

    p.select_tab("charts")
    p.expect_chart_label("Short-term load")

    p.select_muscle("Pecs")

    p.expect_muscle_description("Chest")
    p.expect_chart_label("7-day set volume")
    p.expect_no_chart_label("7-day stretch sets")
    p.expect_no_chart_label("Short-term load")

    p.select_muscle("Hamstrings")

    p.expect_muscle_description("Back of thighs")
    p.expect_chart_label("7-day stretch sets")
    p.expect_chart_label("7-day time under stretch (min)")
    p.expect_no_chart_label("Short-term load")


def test_training_sessions_tab_and_muscle_survive_a_reload(page: Page) -> None:
    login(page)
    p = TrainingSessionsPage(page)
    p.goto()
    p.select_tab("charts")
    p.select_muscle("Hamstrings")

    p.reload()

    p.expect_tab("charts")
    p.expect_muscle("Hamstrings")


def test_training_sessions_add_dialog_on_the_charts_tab(page: Page) -> None:
    login(page)
    p = TrainingSessionsPage(page)
    p.goto()
    p.select_tab("charts")
    p.select_muscle("Hamstrings")

    p.fab().click()

    p.expect_tab("sessions")
    p.dialog.cancel()

    p.expect_tab("sessions")
    p.select_tab("charts")
    p.expect_muscle("Hamstrings")


def test_training_sessions_delete(page: Page) -> None:
    workout = USER.workouts[-1]
    date_1 = str(workout.date)
    routine = (
        next(r.name for r in USER.routines if r.id == workout.routine_id)
        if workout.routine_id
        else None
    )
    date_2 = str(USER.workouts[-2].date)
    routine_2 = (
        next(r.name for r in USER.routines if r.id == USER.workouts[-2].routine_id)
        if USER.workouts[-2].routine_id
        else None
    )

    login(page)
    p = TrainingSessionsPage(page)
    p.goto()

    p.expect_item(0, date_1, routine)

    p.delete_item(0)
    p.dialog.no()

    p.expect_item(0, date_1, routine)

    p.delete_item(0)
    p.dialog.delete()

    p.expect_item(0, date_2, routine_2)


def test_training_session_change_entries(page: Page) -> None:
    workout = USER.workouts[-1]
    sets = [
        (
            s.reps,
            s.time,
            s.weight,
            s.rpe,
        )
        for s in workout.elements
        if isinstance(s, models.WorkoutSet)
    ]
    new_values = (1, 2, 3, 4)

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    assert p.get_form() == sets

    p.set_form(0, new_values)
    assert p.get_form() == [new_values, *sets[1:]]

    p.reload()

    p.expect_page()
    p.edit()
    assert p.get_form() == sets

    p.set_form(0, new_values)
    assert p.get_form() == [new_values, *sets[1:]]

    p.save()
    p.goto()
    p.edit()

    assert p.get_form() == [new_values, *sets[1:]]


def test_training_session_recent_session_values(page: Page) -> None:
    workout = USER.workouts[-1]
    exercise_name = next(
        e.exercise.name for e in workout.elements if isinstance(e, models.WorkoutSet)
    )

    def recorded_sets(w: models.Workout) -> list[models.WorkoutSet]:
        return [
            e
            for e in w.elements
            if isinstance(e, models.WorkoutSet)
            and e.exercise.name == exercise_name
            and (
                e.reps is not None
                or e.time is not None
                or e.weight is not None
                or e.rpe is not None
            )
        ]

    recent_sets = [
        recorded_sets(w)
        for w in sorted(USER.workouts, key=lambda w: (w.date, w.id), reverse=True)
        if w.date < workout.date and w.routine_id == workout.routine_id and recorded_sets(w)
    ][:RECENT_SESSIONS]

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.set_form_text(0, ("", "", "", ""))
    p.expand_set_history()

    assert p.get_set_history() == [[str(s.reps) for s in sets] for sets in recent_sets]

    p.insert_set_history_value(0, 1)

    assert p.get_form()[0] == (recent_sets[0][1].reps, None, None, None)


def start_routine_session(page: Page, routine: models.Routine) -> TrainingSessionPage:
    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)
    p = TrainingSessionPage(page, 0)
    p.expect_page()
    return p


def test_training_session_steppers_follow_the_focus(page: Page) -> None:
    workout = USER.workouts[-1]

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()
    p.set_form_text(0, ("5",))
    p.blur_field(0, "Reps")

    p.expect_steppers(0, "Reps", visible=False)
    p.focus_field(0, "Reps")
    p.expect_steppers(0, "Reps", visible=True)
    p.expect_steppers(0, "Weight (kg)", visible=False)

    p.step(0, "Reps", "up")
    p.step(0, "Reps", "up")

    p.expect_field_focused(0, "Reps")
    p.expect_steppers(0, "Reps", visible=True)
    assert p.get_form_text(0)[0] == "7"

    p.blur_field(0, "Reps")
    p.expect_steppers(0, "Reps", visible=False)


def test_training_session_down_stepper_of_an_empty_field_is_disabled(page: Page) -> None:
    workout = USER.workouts[-1]

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()
    p.set_form_text(0, ("", "", "", ""))
    p.focus_field(0, "RPE")

    p.expect_stepper_disabled(0, "RPE", "down", disabled=True)
    p.expect_stepper_disabled(0, "RPE", "up", disabled=False)

    p.tap_disabled_stepper(0, "RPE", "down")

    p.expect_field_focused(0, "RPE")
    p.expect_steppers(0, "RPE", visible=True)
    assert p.get_form_text(0)[3] == ""


def test_training_session_down_stepper_in_another_section_takes_a_tap(page: Page) -> None:
    login(page)
    p = start_routine_session(page, USER.routines[0])

    # The sets of the later sections are dimmed while the first set is current
    p.set_form_text(3, ("5",))
    p.focus_field(3, "Reps")
    p.step(3, "Reps", "down")

    assert p.get_form_text(3)[0] == "4"


def test_training_session_up_stepper_adjoins_the_field_with_scroll_snapping(page: Page) -> None:
    login(page)

    settings = SettingsDialog(page)
    settings.open()
    settings.enable_scroll_snapping()
    settings.close()

    p = start_routine_session(page, USER.routines[0])
    p.focus_field(0, "Reps")

    assert abs(p.get_up_stepper_gap(0, "Reps")) < 1


def test_training_session_steppers_keep_the_height_of_the_set(page: Page) -> None:
    login(page)
    p = start_routine_session(page, USER.routines[0])
    height = p.get_set_row_height(0)

    p.focus_field(0, "Reps")
    p.expect_steppers(0, "Reps", visible=True)

    assert p.get_set_row_height(0) == height


def test_training_session_tab_skips_the_steppers(page: Page) -> None:
    workout = USER.workouts[-1]

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()
    p.focus_field(0, "Reps")
    p.expect_steppers(0, "Reps", visible=True)

    p.press_tab_in_field(0, "Reps")

    p.expect_field_focused(0, "Time (s)")


def test_training_session_countdown_stepped_to_empty_shows_no_steppers(page: Page) -> None:
    routine = USER.routines[1]

    login(page)

    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_automatic(0, 0, automatic=False)
    r.set_reps(0, 0, "2")
    r.set_tempo(0, 0, "1")
    r.set_recording(0, 0)
    r.wait_until_idle()

    p = start_routine_session(page, routine)
    p.expect_countdown()

    # The target fills the fields, of which only the reps keep a value
    p.insert_set_value()
    p.set_form_text(0, ("1", "", "", ""))
    p.focus_field(0, "Reps")
    p.step(0, "Reps", "down")

    p.expect_countdown()

    p.insert_set_value()

    p.expect_steppers(0, "Reps", visible=False)


def test_training_session_step_a_value_of_a_recent_session(page: Page) -> None:
    workout = USER.workouts[-1]

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.set_form_text(0, ("", "", "", ""))
    p.expand_set_history()
    p.insert_set_history_value(0, 1)
    inserted = p.get_form()[0][0]
    assert inserted is not None

    p.focus_field(0, "Reps")
    p.step(0, "Reps", "up")
    p.activate_set_action(0)
    p.wait_until_idle()

    p.reload()
    p.view()

    assert p.get_sets()[0][0] == inserted + 1


def test_training_session_step_the_weight_by_the_increment_of_the_equipment(page: Page) -> None:
    workout = USER.workouts[0]

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    # The first set is of an exercise without equipment, the second of a barbell and dumbbell one
    for index in (0, 1):
        p.set_form_text(index, ("8", "4", "20"))
        p.focus_field(index, "Weight (kg)")
        p.step(index, "Weight (kg)", "up")
    assert p.get_form_text(0)[2] == "22.5"
    assert p.get_form_text(1)[2] == "22"

    p.activate_set_action(1)
    p.wait_until_idle()

    p.reload()
    p.view()

    assert [weight for _, _, weight, _ in p.get_sets()[:2]] == [22.5, 22.0]


def test_training_session_step_the_time_by_the_reps_of_the_set(page: Page) -> None:
    workout = USER.workouts[-1]

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.set_form_text(0, ("10", "30"))
    p.focus_field(0, "Time (s)")
    p.step(0, "Time (s)", "up")
    assert p.get_form_text(0)[1] == "31"

    p.set_form_text(0, ("",))
    p.focus_field(0, "Time (s)")
    p.step(0, "Time (s)", "up")
    assert p.get_form_text(0)[1] == "36"


def test_training_session_unsaved_changes_stay(page: Page) -> None:
    workout = USER.workouts[-1]
    new_values = (1, 2, 3, 4)

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()
    sets = p.get_form()
    p.set_form(0, new_values)

    p.navbar.go_back()

    p.unsaved_changes_dialog.wait_until_open()
    p.unsaved_changes_dialog.stay()

    p.expect_page()
    assert p.get_form() == [new_values, *sets[1:]]


def test_training_session_unsaved_changes_leave(page: Page) -> None:
    workout = USER.workouts[-1]
    new_values = (1, 2, 3, 4)

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()
    sets = p.get_form()
    p.set_form(0, new_values)

    p.navbar.go_back()

    p.unsaved_changes_dialog.wait_until_open()
    p.unsaved_changes_dialog.leave()

    TrainingSessionsPage(page).expect_page()

    p.goto()
    p.edit()
    assert p.get_form() == sets


def test_training_session_no_unsaved_changes_warning(page: Page) -> None:
    workout = USER.workouts[-1]
    new_values = (1, 2, 3, 4)

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.navbar.go_back()
    TrainingSessionsPage(page).expect_page()
    p.unsaved_changes_dialog.expect_closed()

    p.goto()
    p.edit()
    p.set_form(0, new_values)
    p.save()

    p.navbar.go_back()
    TrainingSessionsPage(page).expect_page()
    p.unsaved_changes_dialog.expect_closed()

    p.goto()
    p.edit()
    original = p.get_form_text(0)
    p.set_form(0, (5, 6, 7, 8))
    p.set_form_text(0, original)

    p.navbar.go_back()
    TrainingSessionsPage(page).expect_page()
    p.unsaved_changes_dialog.expect_closed()


# Firefox does not surface `beforeunload` dialogs when driven by Playwright.
@pytest.mark.firefox_incompatible
def test_training_session_unsaved_changes_before_unload(page: Page) -> None:
    workout = USER.workouts[-1]
    new_values = (1, 2, 3, 4)
    dialogs: list[str] = []

    def handle_dialog(dialog: Dialog) -> None:
        dialogs.append(dialog.type)
        dialog.accept()

    # The handler is registered on the page instead of the fixture, because the default handling of
    # Playwright is required by tests which reload a page with unsaved changes.
    page.on("dialog", handle_dialog)

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.reload()
    p.expect_page()
    assert dialogs == []

    p.edit()
    p.set_form(0, new_values)

    p.reload()
    assert dialogs == ["beforeunload"]


def test_training_session_input_modes(page: Page) -> None:
    workout = USER.workouts[-1]

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    assert p.get_form_input_modes() == ["numeric", "numeric", "decimal", "decimal"]


def test_training_session_change_notes(page: Page) -> None:
    workout = USER.workouts[0]
    sets = [
        (
            s.reps,
            s.time,
            s.weight,
            s.rpe,
        )
        for s in workout.elements
        if isinstance(s, models.WorkoutSet)
    ]
    notes = workout.notes if workout.notes is not None else ""
    new_notes = "Test"

    assert notes != new_notes

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    assert p.get_form() == sets
    assert p.get_notes() == notes

    p.set_notes(new_notes)
    assert p.get_notes() == new_notes

    p.reload()
    p.expect_page()
    p.edit()
    assert p.get_notes() == notes

    p.set_notes(new_notes)
    assert p.get_notes() == new_notes

    p.save()
    p.goto()
    p.edit()

    assert p.get_notes() == new_notes


def test_training_session_notes_line_breaks(page: Page) -> None:
    workout = USER.workouts[0]
    notes = "First line\nSecond line"

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.set_notes(notes)
    p.save()
    p.view()

    assert p.get_displayed_notes() == notes


def test_training_session_session_exercise_notes(page: Page) -> None:
    workout = USER.workouts[-2]
    exercise = next(e.exercise for e in workout.elements if isinstance(e, models.WorkoutSet))
    earlier_note = next(
        n.notes for n in USER.workouts[0].exercise_notes if n.exercise_id == exercise.id
    )
    note = "Test note"
    updated_note = "Updated note"

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.edit_session_exercise_notes(note)
    assert p.get_session_exercise_notes() == note

    p.click_session_exercise_notes()
    assert p.session_exercise_notes_dialog.get_note() == note

    p.session_exercise_notes_dialog.set_note(updated_note)
    p.session_exercise_notes_dialog.save()
    assert p.get_session_exercise_notes() == updated_note

    p.click_session_exercise_notes()
    assert any(earlier_note in n for n in p.session_exercise_notes_dialog.get_previous_notes())
    p.session_exercise_notes_dialog.reuse_previous_note()
    assert p.session_exercise_notes_dialog.get_note() == earlier_note
    p.session_exercise_notes_dialog.save()
    assert p.get_session_exercise_notes() == earlier_note

    exercise_page = ExercisePage(page, exercise.id)
    exercise_page.goto()
    exercise_page.select_tab("sessions")
    expect(exercise_page.session_exercise_notes().filter(has_text=earlier_note)).to_have_count(2)


def test_training_session_measurement(page: Page) -> None:
    workout = USER.workouts[-2]
    exercise = next(e.exercise for e in workout.elements if isinstance(e, models.WorkoutSet))

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.open_session_exercise_notes_dialog()
    p.session_exercise_notes_dialog.set_measurement("-12.5")
    p.session_exercise_notes_dialog.save()
    p.wait_until_idle()

    assert p.get_session_exercise_measurement() == "-12.5"

    exercise_page = ExercisePage(page, exercise.id)
    exercise_page.goto()
    exercise_page.select_tab("sessions")
    expect(exercise_page.session_exercise_measurements().filter(has_text="-12.5")).to_have_count(1)
    exercise_page.select_tab("charts")
    exercise_page.expect_chart_label("Measurement")

    p.goto()
    p.edit()
    p.open_session_exercise_notes_dialog()
    p.session_exercise_notes_dialog.set_measurement("")
    p.session_exercise_notes_dialog.save()
    p.wait_until_idle()

    p.expect_no_session_exercise_measurement()


def test_training_session_measurement_and_notes_in_view_mode(page: Page) -> None:
    workout = USER.workouts[-2]

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.open_session_exercise_notes_dialog()
    p.session_exercise_notes_dialog.set_measurement("12.5")
    p.session_exercise_notes_dialog.set_note("Test note")
    p.session_exercise_notes_dialog.save()
    p.wait_until_idle()
    p.view()

    p.click_session_exercise_measurement()
    assert p.session_exercise_notes_dialog.get_measurement() == "12.5"
    p.session_exercise_notes_dialog.set_measurement("10")
    p.session_exercise_notes_dialog.save()
    p.wait_until_idle()

    p.expect_view_mode()
    assert p.get_session_exercise_measurement() == "10"

    p.click_session_exercise_notes()
    assert p.session_exercise_notes_dialog.get_note() == "Test note"
    p.session_exercise_notes_dialog.set_note("Updated note")
    p.session_exercise_notes_dialog.save()
    p.wait_until_idle()

    p.expect_view_mode()
    assert p.get_session_exercise_notes() == "Updated note"


def test_training_session_measurement_keeps_unsaved_set_values(page: Page) -> None:
    workout = USER.workouts[-2]
    new_values: tuple[int | None, int | None, float | None, float | None] = (1, 2, 3, 4)

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    stored_values = p.get_form()[0]
    p.set_form(0, new_values)
    p.open_session_exercise_notes_dialog()
    p.session_exercise_notes_dialog.set_measurement("12.5")
    p.session_exercise_notes_dialog.save()
    p.wait_until_idle()

    assert p.get_form()[0] == new_values

    p.goto()
    p.edit()

    assert p.get_form()[0] == stored_values
    assert p.get_session_exercise_measurement() == "12.5"


def test_training_session_save_keeps_invalid_set_values(page: Page) -> None:
    workout = USER.workouts[-3]

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    stored_values = p.get_form()[0]
    p.set_form_text(0, ("8.5",))
    p.set_form_text(1, ("10",))
    p.save()

    assert p.get_form_text(0)[0] == "8.5"
    p.expect_form_error("Reps must be an integer")

    p.goto()
    p.edit()

    assert p.get_form()[0] == stored_values
    assert p.get_form()[1][0] == 10


def test_training_session_removing_exercise_keeps_invalid_set_values(page: Page) -> None:
    workout = USER.workouts[-3]

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    rows = p.count_form_rows()
    stored_values = p.get_form()[3]
    p.set_form_text(3, ("8.5",))
    p.remove_exercise(0)

    assert p.count_form_rows() == rows - 1
    assert p.get_form_text(2)[0] == "8.5"
    p.expect_form_error("Reps must be an integer")

    p.goto()
    p.edit()

    assert p.get_form()[2] == stored_values


def test_training_session_measurement_per_side(page: Page) -> None:
    workout = USER.workouts[0]

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()
    p.tap_set_marker(1)
    p.tap_set_marker(2)
    p.tap_set_marker(2)
    p.save()
    p.edit()

    p.open_session_exercise_notes_dialog(1)
    p.session_exercise_notes_dialog.set_measurement("12.5", "left")
    p.session_exercise_notes_dialog.set_measurement("10", "right")
    p.session_exercise_notes_dialog.save()
    p.wait_until_idle()

    assert p.get_session_exercise_measurement() == "L 12.5 \u00b7 R 10"


def start_stretching_session(page: Page) -> TrainingSessionPage:
    training_sessions_page = TrainingSessionsPage(page)
    training_sessions_page.goto()
    training_sessions_page.add_training_session("Stretching")
    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.edit()
    return p


def test_training_session_reuse_previous_measurement(page: Page) -> None:
    previous = next(m.value for w in USER.workouts for m in w.exercise_measurements if m.side == 0)

    login(page)
    p = start_stretching_session(page)

    p.open_session_exercise_notes_dialog()
    assert p.session_exercise_notes_dialog.get_previous_measurements()[0] == f"{previous:g}"

    p.session_exercise_notes_dialog.type_measurement("1-")
    p.session_exercise_notes_dialog.reuse_previous_measurement()

    assert p.session_exercise_notes_dialog.get_measurement() == f"{previous:g}"


# WebKit clears a number field whose content it cannot parse.
@pytest.mark.webkit_incompatible
def test_training_session_rejected_measurement(page: Page) -> None:
    login(page)
    p = start_stretching_session(page)

    p.open_session_exercise_notes_dialog()
    p.session_exercise_notes_dialog.set_measurement("3.5")
    p.session_exercise_notes_dialog.save()
    p.wait_until_idle()

    p.open_session_exercise_notes_dialog()
    p.session_exercise_notes_dialog.type_measurement("1-")
    p.session_exercise_notes_dialog.expect_save_disabled()
    p.session_exercise_notes_dialog.cancel()

    assert p.get_session_exercise_measurement() == "3.5"


def test_training_session_exercise_notes(page: Page) -> None:
    workout = USER.workouts[0]
    exercise = next(e.exercise for e in workout.elements if isinstance(e, models.WorkoutSet))
    assert exercise.notes is not None
    session_note = next(n.notes for n in workout.exercise_notes if n.exercise_id == exercise.id)
    notes = "Updated exercise notes"

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    assert p.get_exercise_notes() == exercise.notes
    assert p.get_session_exercise_notes() == session_note

    p.click_exercise_notes()
    p.set_exercise_notes(notes)

    assert p.get_exercise_notes() == notes
    assert p.get_session_exercise_notes() == session_note

    exercise_page = ExercisePage(page, exercise.id)
    exercise_page.goto()

    assert exercise_page.get_notes() == notes


def test_training_session_replace_exercise_filter(page: Page) -> None:
    workout = USER.workouts[0]
    sets = [e for e in workout.elements if isinstance(e, models.WorkoutSet)]
    exercise_with_primary_muscle = str(sets[1].exercise.name)
    all_exercises = {str(e.name) for e in USER.exercises}

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.open_replace_exercise_dialog(1)
    dialog = p.replace_exercise_dialog

    assert dialog.get_filter_tags() == ["Pecs"]
    assert dialog.get_exercises() == [exercise_with_primary_muscle]

    dialog.remove_filter_tag("Pecs")

    assert dialog.get_filter_tags() == []
    assert set(dialog.get_exercises()) == all_exercises

    dialog.close()
    p.open_replace_exercise_dialog(0)

    assert dialog.get_filter_tags() == []
    assert set(dialog.get_exercises()) == all_exercises


def test_training_session_remove_exercise_following_a_repeated_exercise(page: Page) -> None:
    workout = next(w for w in USER.workouts if w.id == 3)

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.remove_exercise(1)

    assert [reps for reps, *_ in p.get_form()] == [9, 8, 7, 6]


def test_training_session_1rm_calculator(page: Page) -> None:
    workout = next(w for w in USER.workouts if w.id == 5)

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.calculate_1rm()

    dialog = p.one_rep_max_dialog
    assert dialog.get_weight() == "100"
    assert dialog.get_reps() == "10"

    reps_100, weight_100 = dialog.get_table_row(100)
    assert reps_100 == "1"
    assert float(weight_100) > 0.0

    dialog.close()
    dialog.wait_until_closed()


def test_training_session_drop_set_calculator_fills_the_sets(page: Page) -> None:
    workout = next(w for w in USER.workouts if w.id == 5)

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    assert p.get_form() == [(10, None, 100.0, None), (8, None, 105.0, None)]

    p.calculate_drop_sets()

    dialog = p.drop_set_dialog
    assert dialog.get_start_weight() == "100"
    assert dialog.has_fill()

    dialog.set_start_weight(60.0)
    dialog.fill_sets()

    assert p.get_form() == [(10, None, 60.0, None), (8, None, 48.0, None)]


def test_training_session_drop_set_calculator_is_unavailable_for_a_single_set(
    page: Page,
) -> None:
    workout = next(w for w in USER.workouts if w.id == 4)

    login(page)
    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.edit()

    p.expect_drop_set_option_hidden()


def test_activity_bar(page: Page) -> None:
    routine = USER.routines[-1].name

    login(page)
    home = HomePage(page)
    home.goto()
    home.activity_bar.expect_hidden()

    # A freshly created session has no stored set yet, so it starts automatically.
    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_end_training_session_visible()
    p.activity_bar.expect_hidden()

    home.goto()
    home.activity_bar.expect_visible()

    body_weight = BodyWeightPage(page)
    body_weight.goto()
    body_weight.activity_bar.expect_visible()

    exercises = ExercisesPage(page)
    exercises.goto()
    exercises.activity_bar.expect_visible()
    exercises.activity_bar.resume()

    p.expect_page()
    p.expect_end_training_session_visible()
    p.cancel_end_training_session()
    p.expect_end_training_session_visible()
    p.end_training_session()
    p.expect_end_training_session_hidden()
    p.expect_view_mode()

    home.goto()
    home.activity_bar.expect_hidden()
    body_weight.goto()
    body_weight.activity_bar.expect_hidden()


def test_delete_in_progress_training_session_clears_activity_bar(page: Page) -> None:
    routine = USER.routines[-1].name

    login(page)
    home = HomePage(page)

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_end_training_session_visible()

    home.goto()
    home.activity_bar.expect_visible()

    # Deleting the in-progress session also ends it, so the activity bar disappears.
    training_sessions.goto()
    training_sessions.activity_bar.expect_visible()
    training_sessions.delete_training_session(0)
    training_sessions.activity_bar.expect_hidden()

    home.goto()
    home.activity_bar.expect_hidden()


def test_remotely_deleted_training_session_clears_activity_bar(page: Page) -> None:
    routine = USER.routines[-1].name

    login(page)
    home = HomePage(page)

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_end_training_session_visible()

    home.goto()
    home.navbar.expect_synchronization_to_be_finished()
    home.activity_bar.expect_visible()

    # Delete the in-progress session through the API, as another device would.
    session_id = max(w["id"] for w in page.request.get(f"{BASE_URL}/api/workouts").json())
    assert page.request.delete(f"{BASE_URL}/api/workouts/{session_id}").ok

    home.navbar.refresh_data()
    home.activity_bar.expect_hidden()

    # Another training session can be started again.
    training_sessions.goto()
    training_sessions.add_training_session(routine)
    p.expect_page()
    p.expect_end_training_session_visible()


def test_ended_session_clears_activity_bar(page: Page) -> None:
    routine = USER.routines[-1].name

    login(page)
    home = HomePage(page)

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_end_training_session_visible()

    home.goto()
    home.navbar.expect_synchronization_to_be_finished()
    home.activity_bar.expect_visible()

    # Discard the session cookie, as its expiration would.
    page.context.clear_cookies()
    home.navbar.refresh_data()

    login_page = LoginPage(page)
    login_page.expect_page()
    login_page.login(USERNAMES[0])

    home.expect_page()
    home.activity_bar.expect_hidden()


def test_training_session_in_progress_while_editing_other(page: Page) -> None:
    routine = USER.routines[-1].name
    other = USER.workouts[-1]

    login(page)
    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine)

    ongoing = TrainingSessionPage(page, 0)
    ongoing.expect_page()
    ongoing.expect_end_training_session_visible()

    # While another session is in progress, a different session stays editable but
    # shows the banner instead of an active focus.
    other_page = TrainingSessionPage(page, other.id)
    other_page.goto()
    other_page.edit()
    other_page.expect_end_training_session_hidden()
    other_page.activity_bar.expect_visible()

    other_page.set_form(0, (5, 6, 7.5, 8))
    other_page.save()

    other_page.activity_bar.resume()
    ongoing.expect_page()
    ongoing.expect_end_training_session_visible()


def test_training_session_opened_while_other_in_progress_cannot_be_started(page: Page) -> None:
    routine = USER.routines[0].name

    login(page)
    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine)

    # The first session owns the active focus, so its time-based sets show a timer
    # rather than input fields.
    ongoing = TrainingSessionPage(page, 0)
    ongoing.expect_page()
    ongoing.expect_end_training_session_visible()
    rows_with_timer = ongoing.count_form_rows()

    # A session opened while another one is in progress cannot be started: its set
    # action buttons are disabled and its time-based sets fall back to input fields,
    # appearing as additional rows.
    training_sessions.goto()
    training_sessions.add_training_session(routine)

    other_page = TrainingSessionPage(page, 0)
    other_page.expect_page()
    other_page.activity_bar.expect_visible()
    other_page.expect_set_action_button_disabled()
    assert other_page.count_form_rows() > rows_with_timer


def test_training_session_numbering_of_time_based_sets(page: Page) -> None:
    routine = USER.routines[1]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise = str(routine.sections[0].parts[0].exercise.name)
    # An exercise that is not unilateral is added as a single set per round.
    other_exercise = next(
        str(e.name) for e in USER.exercises if str(e.name) != exercise and e.laterality != 2
    )

    login(page)

    # A second exercise in the same section turns it into a compound set, in which the
    # exercises are numbered.
    r = RoutinePage(page, routine.id)
    r.goto()
    r.remove(0, 1)
    r.add_exercise(0, other_exercise)
    r.set_tempo(0, 1, "20")
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()

    assert p.get_set_numbers(4) == ["①", "②", "①", "②"]


def test_training_session_of_a_per_side_activity(page: Page) -> None:
    routine = USER.routines[0]

    login(page)

    # The first activity of the second section is the only one of a unilateral exercise that is
    # not nested in a further section.
    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_sides(1, 0, "Per side")
    r.wait_until_idle()

    assert r.get_sides_markers() == ["per side"]

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()

    p.expect_set_count(12)
    assert p.get_set_sides() == ["", *["L", "R", "\u2013", "\u2013"] * 2, "", "", ""]


def test_training_session_of_an_alternating_activity(page: Page) -> None:
    routine = USER.routines[0]

    login(page)

    # The first activity is of an exercise without a laterality, which is performed like a
    # bilateral one.
    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_sides(0, 0, "Alternating")
    r.wait_until_idle()

    assert r.get_sides_markers() == ["alternating"]

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()

    p.expect_set_count(10)
    assert p.get_set_sides()[0] == "L+R"


def test_training_session_side_of_a_recorded_set(page: Page) -> None:
    workout = USER.workouts[0]
    exercise = next(e for e in USER.exercises if e.laterality == 2)
    set_count = len(workout.elements)

    login(page)

    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.expect_page()
    p.view()
    sets = p.get_sets()
    p.edit()

    # A side-less set of a unilateral exercise shows a placeholder, which cycles through the sides.
    p.expect_set_count(set_count)
    assert p.get_set_sides() == ["", "\u2013", "\u2013"]
    p.tap_set_marker(1)
    p.tap_set_marker(2)
    p.tap_set_marker(2)
    assert p.get_set_sides() == ["", "L", "R"]
    p.tap_set_marker(2)
    assert p.get_set_sides() == ["", "L", "L+R"]
    for _ in range(3):
        p.tap_set_marker(2)
    assert p.get_set_sides() == ["", "L", "R"]
    p.save()
    p.view()

    assert p.get_sets() == sets
    assert len(p.get_side_rows()) == 1

    exercise_page = ExercisePage(page, exercise.id)
    exercise_page.goto()
    exercise_page.expect_page()
    exercise_page.select_tab("sessions")

    rows = exercise_page.get_set_history_sides()
    assert rows[0] == ["", "Left", "Right", ""]
    assert len(rows[1]) == 4


def test_training_session_personal_record(page: Page) -> None:
    workout = next(w for w in USER.workouts if w.id == 4)
    first_set = workout.elements[0]
    assert isinstance(first_set, models.WorkoutSet)
    assert first_set.reps is not None
    reps = first_set.reps + 1

    login(page)

    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.expect_page()
    p.edit()

    expect(p.personal_record()).to_have_count(1)

    p.set_form(0, (reps, first_set.time, None, first_set.rpe))
    p.save()
    p.view()

    expect(p.personal_record()).to_have_count(1)
    expect(p.recent_personal_record()).to_have_count(0)

    exercise_page = ExercisePage(page, first_set.exercise.id)
    exercise_page.goto()
    exercise_page.expect_page()

    assert exercise_page.get_personal_records() == [
        ["", "All-time", "6 months"],
        ["Reps", str(reps), str(reps)],
    ]
    assert exercise_page.get_personal_record_dates() == [workout.date.isoformat()] * 2

    exercise_page.select_tab("sessions")

    expect(exercise_page.personal_record()).to_have_count(1)


def test_training_session_record_target(page: Page) -> None:
    login(page)

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session("R1")

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_edit_mode()
    p.replace_exercise("Exercise 6")

    expect(p.record_target(0)).to_have_text("7")

    p.set_form_text(0, ("", "", "100"))

    expect(p.record_target(0)).to_have_text("11")

    row = p.set_row(0).bounding_box()
    assert row

    p.set_form_text(0, ("11", "", "100"))

    expect(p.record_target(0)).to_have_count(0)
    expect(p.set_action(0)).to_be_visible()
    row_after = p.set_row(0).bounding_box()
    field = p.first_field(0).bounding_box()
    action = p.set_action(0).bounding_box()
    assert row_after
    assert field
    assert action
    assert row_after["height"] == row["height"]
    assert abs((field["y"] + field["height"] / 2) - (action["y"] + action["height"] / 2)) <= 1


def test_training_session_record_target_keeps_its_space_without_a_target(page: Page) -> None:
    login(page)

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session("R1")

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_edit_mode()
    p.replace_exercise("Exercise 3")

    expect(p.record_target(0).first).to_be_visible()

    row = p.set_row(0).bounding_box()
    assert row

    p.set_form_text(0, ("", "", "10"))

    expect(p.record_target(0)).to_have_count(0)
    row_after = p.set_row(0).bounding_box()
    assert row_after
    assert row_after["height"] == row["height"]


def test_training_session_offered_values_follow_the_side_on_screen(page: Page) -> None:
    workout = USER.workouts[0]

    login(page)

    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.expect_page()
    p.edit()
    p.tap_set_marker(1)
    p.tap_set_marker(2)
    p.tap_set_marker(2)
    assert p.get_set_sides() == ["", "L", "R"]
    p.save()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(
        next(r.name for r in USER.routines if r.id == workout.routine_id)
    )

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.activate_set_action(1)

    # A side-less set is offered the left set of the earlier session.
    assert p.get_set_values() == ["9 @ 8.5 (4 s)"]
    p.tap_set_marker(1)
    p.tap_set_marker(1)

    assert p.get_set_values() == ["60 s @ 9"]


def test_training_session_replace_exercise_by_a_unilateral_exercise(page: Page) -> None:
    workout = USER.workouts[0]
    exercise = next(e for e in USER.exercises if e.laterality == 2)

    login(page)

    p = TrainingSessionPage(page, workout.id)
    p.goto()
    p.expect_page()
    p.view()
    replaced_set = p.get_sets()[0]
    p.edit()

    # The side-less set of the replaced exercise becomes a pair whose sides take its values.
    p.replace_exercise(str(exercise.name))
    p.expect_set_count(4)
    assert p.get_set_sides() == ["L", "R", "\u2013", "\u2013"]
    p.view()

    assert p.get_sets()[:2] == [replaced_set, replaced_set]
    assert len(p.get_side_rows()) == 1


def test_training_session_countdown_advances_the_focus(page: Page) -> None:
    routine = USER.routines[1]

    login(page)

    # Both elements of this routine are automatic, so their countdowns start and advance on
    # their own. The section has several rounds, so the set is reached again after the rest.
    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_tempo(0, 0, "1")
    r.set_rest_time(0, 1, "2")
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.record_frames()

    p.expect_recorded_countdowns([1, 2, 1])


def test_training_session_guide_stays_on_a_moved_element(page: Page) -> None:
    routine = USER.routines[1]

    page.clock.install(time=datetime.now(UTC))
    login(page)

    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_tempo(0, 0, "1")
    r.set_rest_time(0, 1, "30")
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()

    # The countdown of the set is shorter, so this is the rest
    p.expect_countdown_seconds(29)
    page.clock.pause_at(datetime.now(UTC) + timedelta(seconds=1))
    seconds = p.countdown_seconds()

    # The added set precedes the rest, which stays current and keeps its time
    p.add_same_exercise()
    p.expect_countdown_seconds(seconds)


def test_training_session_rest_shows_its_elapsed_time(page: Page) -> None:
    routine = USER.routines[1]

    login(page)

    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_tempo(0, 0, "1")
    r.set_rest_time(0, 1, "5")
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()

    # The countdown of the set is shorter, so this is the rest
    p.expect_countdown_seconds(4)
    p.expect_phase_bar(1)

    before = p.get_phase_bar_fills()[0]
    page.wait_for_timeout(1000)
    assert p.get_phase_bar_fills()[0] > before


def test_training_session_rest_bar_starts_empty_after_a_set(page: Page) -> None:
    routine = USER.routines[1]

    login(page)

    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_tempo(0, 0, "3")
    r.set_rest_time(0, 1, "6")
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_countdown_seconds(3)
    p.record_frames()
    p.expect_countdown_seconds(6)

    # The first frame of the rest does not show the time of the set, apart from a subpixel of
    # its own
    rest_fills = [fill for text, fill in p.get_recorded_frames() if text == "6 s"]
    assert rest_fills[0] < 1


def test_training_session_set_countdown_records_the_target_time(page: Page) -> None:
    routine = USER.routines[1]

    login(page)

    # The set of this routine is automatic, so its countdown starts on its own
    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_tempo(0, 0, "2")
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_countdown()

    # The countdown starts after the same short delay as the first beep
    page.wait_for_timeout(3000)
    p.wait_until_idle()

    p.reload()
    p.view()

    assert p.get_sets()[0][1] == 2


def test_training_session_hold_with_input_fields_plays_its_tempo_bar(page: Page) -> None:
    routine = USER.routines[1]

    login(page)

    # The first set of this routine is an automatic hold
    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_recording(0, 0, countdown=False)
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_set_tempo_bar_state("running")
    p.expect_no_countdown()

    p.set_form_text(0, ("", "15"))
    p.activate_set_action(0)
    p.wait_until_idle()
    p.reload()
    p.view()

    assert p.get_sets()[0][:2] == (None, 15)


def test_training_session_notes_saved_after_a_countdown_keep_the_recorded_set(
    page: Page,
) -> None:
    routine = USER.routines[1]

    login(page)

    # The set of this routine is automatic, so its countdown starts on its own
    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_tempo(0, 0, "2")
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_countdown()
    p.open_session_exercise_notes_dialog()

    # The countdown runs out and records the set while the dialog is open
    page.wait_for_timeout(3000)
    p.wait_until_idle()
    p.session_exercise_notes_dialog.set_note("Note")
    p.session_exercise_notes_dialog.save()
    p.wait_until_idle()

    p.reload()
    p.view()

    assert p.get_sets()[0][1] == 2
    assert p.get_session_exercise_notes() == "Note"


def test_training_session_tempo_guides_a_set_with_input_fields(page: Page) -> None:
    routine = USER.routines[1]

    login(page)

    # The set of this routine prescribes repetitions, so it keeps its input fields
    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_automatic(0, 0, automatic=False)
    r.set_reps(0, 0, "8")
    r.set_tempo(0, 0, "3", "1", "1", "0")
    r.wait_until_idle()

    assert r.get_sections()[0].get_set_at(0).tempo == "3·1·1·0"

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()

    assert any("3·1·1·0" in value for value in p.get_set_values())

    p.expect_set_tempo_bar()
    p.expect_phase_bar(4)
    p.click_set_tempo_bar()
    p.expect_set_tempo_bar_state("running")
    p.click_set_tempo_bar()
    p.expect_set_tempo_bar_state("paused")

    # The bar of a set is reset when another element becomes current
    p.activate_set_action(1)
    p.activate_set_action(0)
    p.expect_set_tempo_bar_state("stopped")
    assert p.get_phase_bar_fills() == [0.0, 0.0, 0.0, 0.0]

    # The bar of a running set advances through the phases
    p.click_set_tempo_bar()
    page.wait_for_timeout(1000)
    assert p.get_phase_bar_fills()[0] > 0

    p.set_form_text(0, ("8",))
    assert p.get_form_text(0)[0] == "8"


def test_training_session_automatic_tempo_set_records_the_prescribed_values(
    page: Page,
) -> None:
    routine = USER.routines[1]

    login(page)

    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_reps(0, 0, "2")
    r.set_tempo(0, 0, "1")
    r.set_recording(0, 0)
    r.set_weight(0, 0, "20")
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_countdown()
    p.expect_phase_bar(1)

    page.wait_for_timeout(3000)
    p.wait_until_idle()

    p.reload()
    p.view()

    assert p.get_sets()[0] == (2, 1, 20.0, None)


def test_training_session_automatic_set_with_input_fields_starts_its_tempo_bar(
    page: Page,
) -> None:
    routine = USER.routines[1]

    login(page)

    # The set of this routine is automatic and keeps its input fields
    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_reps(0, 0, "2")
    r.set_tempo(0, 0, "1")
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_set_tempo_bar_state("running")

    p.set_form_text(0, ("2",))
    p.activate_set_action(0)
    p.wait_until_idle()
    p.expect_no_set_tempo_bar()


def test_training_session_manual_countdown_of_a_set_with_reps_waits_for_a_tap(
    page: Page,
) -> None:
    routine = USER.routines[1]

    login(page)

    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_automatic(0, 0, automatic=False)
    r.set_reps(0, 0, "2")
    r.set_tempo(0, 0, "1")
    r.set_recording(0, 0)
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_countdown()

    # Without a tap the countdown does not start
    page.wait_for_timeout(1500)
    p.expect_countdown_running(running=False)
    assert p.get_phase_bar_fills()[0] == 0

    p.start_pause_countdown()

    # The countdown records the target and moves on to the rest that follows
    p.expect_countdown_seconds(9)
    p.wait_until_idle()
    p.reload()
    p.view()

    assert p.get_sets()[0][:2] == (2, 1)


def test_training_session_countdown_holds_its_position_while_paused(page: Page) -> None:
    routine = USER.routines[1]

    login(page)

    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_reps(0, 0, "5")
    r.set_tempo(0, 0, "3", "1", "1", "0")
    r.set_recording(0, 0)
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_countdown()

    page.wait_for_timeout(1500)
    running = p.get_phase_bar_fills()[0]
    p.start_pause_countdown()
    page.wait_for_timeout(200)
    paused = p.get_phase_bar_fills()[0]

    # Holding the countdown neither rewinds the phase nor lets it run on
    assert paused >= running
    page.wait_for_timeout(500)
    assert p.get_phase_bar_fills()[0] == paused

    p.start_pause_countdown()
    p.expect_phase_bar_fill_to_exceed(0, paused)


def test_training_session_countdown_survives_a_reload(page: Page) -> None:
    routine = USER.routines[1]

    login(page)

    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_rest_time(0, 1, "60")
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_countdown()

    before = p.countdown_seconds()
    page.wait_for_timeout(1500)
    before_fill = p.get_phase_bar_fills()[0]
    p.reload()
    p.expect_countdown()

    after = p.countdown_seconds()
    assert 0 < after < before

    # The phase of the tempo is restored where it stood, not at its start
    assert p.get_phase_bar_fills()[0] >= before_fill


def test_training_session_paused_countdown_survives_a_reload(page: Page) -> None:
    routine = USER.routines[1]

    login(page)

    r = RoutinePage(page, routine.id)
    r.goto()
    r.set_tempo(0, 0, "60")
    r.wait_until_idle()

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.expect_countdown()

    # The countdown starts after the same short delay as the first beep
    page.wait_for_timeout(1000)
    p.start_pause_countdown()
    paused = p.countdown_seconds()
    page.wait_for_timeout(1500)
    p.reload()

    p.expect_countdown_seconds(paused)


def test_training_session_in_progress_survives_a_reload_on_another_page(page: Page) -> None:
    routine = USER.routines[1]

    login(page)

    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine.name)

    p = TrainingSessionPage(page, 0)
    p.expect_page()

    home = HomePage(page)
    home.goto()
    home.activity_bar.expect_visible()

    home.reload()

    home.activity_bar.expect_visible()
    home.activity_bar.resume()
    p.expect_page()


def routine_names_by_last_use() -> list[str]:
    """Return the names of the routines in the order of the routines page."""

    def last_use(routine: models.Routine) -> tuple[bool, date | int]:
        dates = [w.date for w in USER.workouts if w.routine_id == routine.id]
        return (True, max(dates)) if dates else (False, routine.id)

    return [r.name for r in sorted(USER.routines, key=last_use, reverse=True)]


def test_routines_add(page: Page) -> None:
    first_unused = len({w.routine_id for w in USER.workouts if w.routine_id})
    name = routine_names_by_last_use()[first_unused]
    new_name = "New Routine"

    assert name != new_name

    login(page)
    p = RoutinesPage(page)
    p.goto()
    p.fab().click()
    p.dialog.wait_until_open()

    expect(p.dialog.name_error).to_be_hidden()

    p.dialog.set_name(new_name)
    p.dialog.set_name("")

    expect(p.dialog.name_error).to_be_visible()

    p.dialog.cancel()

    p.table.expect_value(1, first_unused + 1, 1, name)

    p.fab().click()
    p.dialog.wait_until_open()

    p.dialog.set_name(new_name)
    p.dialog.save()

    p.table.expect_value(1, first_unused + 1, 1, new_name)


def test_routines_add_with_enter_key(page: Page) -> None:
    first_unused = len({w.routine_id for w in USER.workouts if w.routine_id})
    new_name = "New Routine"

    login(page)
    p = RoutinesPage(page)
    p.goto()
    p.fab().click()
    p.dialog.wait_until_open()

    p.dialog.press_enter_in_name()

    expect(p.dialog.root).to_be_visible()

    p.dialog.set_name(new_name)
    p.dialog.save_with_enter()

    p.table.expect_value(1, first_unused + 1, 1, new_name)


def test_routines_add_dialog_closed_with_escape_key(page: Page) -> None:
    first_unused = len({w.routine_id for w in USER.workouts if w.routine_id})
    name = routine_names_by_last_use()[first_unused]

    login(page)
    p = RoutinesPage(page)
    p.goto()
    p.fab().click()
    p.dialog.wait_until_open()

    p.dialog.set_name("New Routine")
    p.dialog.close_with_escape()

    p.table.expect_value(1, first_unused + 1, 1, name)


def test_routines_options_menu_closed_with_escape_key(page: Page) -> None:
    login(page)
    p = RoutinesPage(page)
    p.goto()

    p.open_item_options(0)
    p.close_options_menu_with_escape()


def test_routines_import_from_text(page: Page) -> None:
    routine = USER.routines[0]
    exercise = USER.exercises[0].name
    copy_name = f"{routine.name} (2)"

    login(page)
    p = RoutinesPage(page)
    p.goto()
    p.open_import_dialog()

    p.import_dialog.set_text("Schedule\n\nMonday\n- A")
    p.import_dialog.read_text()

    p.import_dialog.expect_errors(["Line 1: schedule can only be imported on the schedule page"])

    text = (
        f"Routine \u2014 {routine.name}\n\n[A] 2 sets\n  A1 \u2014 {exercise} \u2014 5\n"
        "  A2 \u2014 Mystery Move \u2014 8\n\n"
        "Routine \u2014 Imported\n\n[A] 1 set\n  A1 \u2014 Mystery Move \u2014 10"
    )
    p.import_dialog.set_text(text)
    p.import_dialog.read_text()
    p.import_dialog.go_back()

    p.import_dialog.expect_text(text)

    p.import_dialog.read_text()

    p.import_dialog.expect_routines([routine.name, "Imported"])
    p.import_dialog.expect_added_lines(0, ["A2 \u2014 Mystery Move \u2014 8"])
    p.import_dialog.expect_unknown_exercises(1)
    p.import_dialog.expect_exercise_choices(["Create new exercise"])

    p.import_dialog.choose_catalog_exercise(0, "Squat")

    p.import_dialog.expect_exercise_choices(["Create from catalog: Squat"])

    p.import_dialog.create_copy(0)

    p.import_dialog.expect_copy_name(0, copy_name)

    p.import_dialog.save()

    routine_page = RoutinePage(page, p.get_routine_id("Imported"))
    routine_page.goto()

    assert "A1 \u2014 Squat \u2014 10" in routine_page.show_as_text()

    p.goto()
    routine_page = RoutinePage(page, p.get_routine_id(copy_name))
    routine_page.goto()

    text = routine_page.show_as_text()
    assert f"A1 \u2014 {exercise} \u2014 5" in text
    assert "A2 \u2014 Squat \u2014 8" in text


def test_routines_edit(page: Page) -> None:
    name = routine_names_by_last_use()[0]
    new_name = "Changed Routine"

    assert name != new_name

    login(page)
    p = RoutinesPage(page)
    p.goto()

    p.table.expect_value(1, 1, 1, name)

    p.rename_item(0)
    p.dialog.set_name(new_name)
    p.dialog.cancel()

    p.table.expect_value(1, 1, 1, name)

    p.rename_item(0)
    p.dialog.set_name(new_name)
    p.dialog.save()

    p.table.expect_value(1, 1, 1, new_name)


def test_routines_start_training_session(page: Page) -> None:
    name = routine_names_by_last_use()[0]

    login(page)
    p = RoutinesPage(page)
    p.goto()

    p.start_training_session_of_item(0)

    session_page = TrainingSessionPage(page, 0)
    session_page.expect_page()
    expect(session_page.page_title).to_have_text(f"{TODAY} · {name}")


def test_routines_delete(page: Page) -> None:
    name_2, name_1 = routine_names_by_last_use()[:2]

    login(page)
    p = RoutinesPage(page)
    p.goto()

    p.table.expect_value(1, 1, 1, name_2)
    p.table.expect_value(1, 2, 1, name_1)

    p.delete_item(0)
    p.dialog.no()

    p.table.expect_value(1, 1, 1, name_2)
    p.table.expect_value(1, 2, 1, name_1)

    p.delete_item(0)
    p.dialog.delete()

    p.table.expect_value(1, 1, 1, name_1)


def test_routine_start_training_session(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise = str(routine.sections[0].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    p.start_training_session()

    session_page = TrainingSessionPage(page, 0)
    session_page.expect_page()
    expect(session_page.page_title).to_have_text(f"{TODAY} · {routine.name}")
    expect(page.get_by_role("link", name=exercise, exact=True).first).to_be_visible()


def test_routine_edit(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise_1 = str(routine.sections[0].parts[0].exercise.name)
    assert isinstance(routine.sections[1].parts[0], models.RoutineActivity)
    exercise_2 = str(routine.sections[1].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    p.wait_for_link(exercise_1)
    p.wait_for_link(exercise_2)

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_1

    p.set_rounds(0, 8)
    p.replace_exercise(0, 0, exercise_2)
    p.set_reps(0, 0, "10")
    p.set_tempo(0, 0, "4")
    p.set_weight(0, 0, "18")
    p.set_rpe(0, 0, "8")

    sections = p.get_sections()
    section = sections[0]
    assert section.rounds == 8
    assert section.get_set_at(0) == RoutineSet(exercise_2, 10, "4 s", 18.0, 8.0)
    assert section.get_rest_at(1) == RoutineRest(30)

    p.set_rounds(0, 8)
    p.replace_exercise(0, 0, exercise_1)
    p.set_reps(0, 0, "")
    p.set_tempo(0, 0, "60")
    p.set_weight(0, 0, "5.5")
    p.set_rpe(0, 0, "8.5")
    p.set_automatic(0, 0)

    sections = p.get_sections()
    section = sections[0]
    assert section.rounds == 8
    assert section.get_set_at(0) == RoutineSet(exercise_1, None, "60 s", 5.5, 8.5)
    assert section.get_rest_at(1) == RoutineRest(30)


def test_routine_activity_dialog_describes_the_session_behavior(page: Page) -> None:
    routine = USER.routines[0]

    login(page)

    p = RoutinePage(page, routine.id)
    p.goto()
    p.set_reps(0, 0, "5")
    p.set_tempo(0, 0, "3")
    p.wait_until_idle()

    p.open_activity_edit_dialog(0, 0)
    p.expect_activity_description("Plays the tempo from a tap on the bar until the set is recorded")

    p.select_recording(countdown=True)
    p.expect_activity_description("Counts down 15 s after a tap and records the target")


def test_routine_activity_dialog_disables_the_options_that_need_a_tempo(page: Page) -> None:
    routine = USER.routines[0]

    login(page)

    p = RoutinePage(page, routine.id)
    p.goto()
    p.set_reps(0, 0, "5")
    p.set_tempo(0, 0, "3")
    p.set_automatic(0, 0)
    p.set_recording(0, 0)
    p.wait_until_idle()

    p.open_activity_edit_dialog(0, 0)
    p.enter_tempo("")
    p.expect_start(automatic=False, disabled=True)
    p.expect_recording(countdown=False, disabled=True)
    p.expect_activity_hints("Automatic start requires a tempo", "Countdown requires a tempo")

    p.click_start(automatic=True)
    p.expect_start(automatic=False, disabled=True)

    p.enter_tempo("3")
    p.expect_start(automatic=True, disabled=False)
    p.expect_recording(countdown=True, disabled=False)


def test_routine_edit_dialog_selection(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise_1 = str(routine.sections[0].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    p.wait_for_link(exercise_1)

    p.set_rounds(0, 12)
    p.set_reps(0, 0, "10")

    assert p.get_rounds_selection(0) == "12"
    p.dialog.cancel()

    assert p.get_reps_selection(0, 0) == "10"
    p.dialog.cancel()

    assert p.get_rest_time_selection(0, 1) == "30"


def test_routine_create_exercise(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise_1 = str(routine.sections[0].parts[0].exercise.name)
    new_exercise = "New Exercise"

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    p.wait_for_link(exercise_1)
    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_1

    p.replace_with_new_exercise(0, 0, new_exercise)

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == new_exercise


def test_routine_replace_exercise_filter(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[1].parts[0], models.RoutineActivity)
    exercise_with_primary_muscle = str(routine.sections[1].parts[0].exercise.name)
    all_exercises = {str(e.name) for e in USER.exercises}

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    p.wait_for_link(exercise_with_primary_muscle)

    p.open_replace_exercise_dialog(1, 0)
    dialog = p.replace_exercise_dialog

    assert dialog.get_filter_tags() == ["Pecs"]
    assert dialog.get_exercises() == [exercise_with_primary_muscle]

    dialog.remove_filter_tag("Pecs")

    assert dialog.get_filter_tags() == []
    assert set(dialog.get_exercises()) == all_exercises

    dialog.close()
    p.open_replace_exercise_dialog(0, 0)

    assert dialog.get_filter_tags() == []
    assert set(dialog.get_exercises()) == all_exercises


def test_routine_add_section(page: Page) -> None:
    routine = USER.routines[0]
    section_rounds = [str(s.rounds) for s in routine.sections]

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    assert [str(s.rounds) for s in p.get_sections()] == section_rounds

    p.add_section(4)
    p.add_section(3)
    p.add_section(2)
    p.add_section(1)
    p.add_section(0)

    sections = p.get_sections()
    assert len(sections) == 4


def test_routine_add_exercise(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise_1 = str(routine.sections[0].parts[0].exercise.name)
    assert isinstance(routine.sections[1].parts[0], models.RoutineActivity)
    exercise_2 = str(routine.sections[1].parts[0].exercise.name)
    new_exercise = USER.exercises[-1].name

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    p.add_exercise(0, new_exercise)
    p.add_exercise(1, new_exercise)
    p.add_exercise(2, new_exercise)
    p.add_exercise(3, new_exercise)

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_1
    assert sections[0].get_set_at(2).exercise_name == new_exercise
    assert sections[1].get_section_at(2).get_set_at(2).exercise_name == new_exercise
    assert sections[1].get_set_at(0).exercise_name == exercise_2
    assert sections[1].get_set_at(3).exercise_name == new_exercise
    assert sections[2].get_set_at(2).exercise_name == new_exercise


def test_routine_add_rest(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise_1 = str(routine.sections[0].parts[0].exercise.name)
    assert isinstance(routine.sections[1].parts[0], models.RoutineActivity)
    exercise_2 = str(routine.sections[1].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_1
    assert sections[1].get_set_at(0).exercise_name == exercise_2
    assert not sections[0].has_part_at(2)
    assert not sections[1].has_part_at(3)
    assert not sections[1].get_section_at(2).has_part_at(2)
    assert not sections[2].has_part_at(2)

    p.add_rest(0)
    p.add_rest(1)
    p.add_rest(2)
    p.add_rest(3)

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_1
    assert sections[1].get_set_at(0).exercise_name == exercise_2
    assert sections[0].is_rest_at(2)
    assert sections[1].is_rest_at(3)
    assert sections[1].get_section_at(2).is_rest_at(2)
    assert sections[2].is_rest_at(2)


def test_routine_move_section_up(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise_1 = str(routine.sections[0].parts[0].exercise.name)
    assert isinstance(routine.sections[1].parts[0], models.RoutineActivity)
    exercise_2 = str(routine.sections[1].parts[0].exercise.name)
    assert isinstance(routine.sections[2].parts[0], models.RoutineActivity)
    exercise_3 = str(routine.sections[2].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_1
    assert sections[1].get_set_at(0).exercise_name == exercise_2
    assert sections[2].get_set_at(0).exercise_name == exercise_3

    p.move_up(0)

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_2
    assert sections[1].get_set_at(0).exercise_name == exercise_3
    assert sections[2].get_set_at(0).exercise_name == exercise_1

    p.move_up(0)

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_3
    assert sections[1].get_set_at(0).exercise_name == exercise_1
    assert sections[2].get_set_at(0).exercise_name == exercise_2

    p.move_up(0)

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_1
    assert sections[1].get_set_at(0).exercise_name == exercise_2
    assert sections[2].get_set_at(0).exercise_name == exercise_3


def test_routine_move_section_down(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise_1 = str(routine.sections[0].parts[0].exercise.name)
    assert isinstance(routine.sections[1].parts[0], models.RoutineActivity)
    exercise_2 = str(routine.sections[1].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_1
    assert sections[1].get_set_at(0).exercise_name == exercise_2

    p.move_down(1)
    p.move_down(0)

    sections = p.get_sections()
    assert sections[1].get_set_at(0).exercise_name == exercise_1
    assert sections[2].get_set_at(0).exercise_name == exercise_2

    p.move_down(2)
    p.move_down(2)

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_2
    assert sections[1].get_set_at(0).exercise_name == exercise_1


def test_routine_move_nested_section_up(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[1].parts[2], models.RoutineSection)
    assert isinstance(routine.sections[1].parts[2].parts[0], models.RoutineActivity)
    exercise = str(routine.sections[1].parts[2].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    sections = p.get_sections()
    assert sections[1].get_section_at(2).get_set_at(0).exercise_name == exercise

    p.move_up(2)

    sections = p.get_sections()
    assert sections[1].get_section_at(1).get_set_at(0).exercise_name == exercise

    p.move_up(2)

    sections = p.get_sections()
    assert sections[1].get_section_at(0).get_set_at(0).exercise_name == exercise

    p.move_up(2)

    sections = p.get_sections()
    assert sections[1].get_section_at(2).get_set_at(0).exercise_name == exercise


def test_routine_move_nested_section_down(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[1].parts[2], models.RoutineSection)
    assert isinstance(routine.sections[1].parts[2].parts[0], models.RoutineActivity)
    exercise = str(routine.sections[1].parts[2].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    sections = p.get_sections()
    assert sections[1].get_section_at(2).get_set_at(0).exercise_name == exercise

    p.move_down(2)

    sections = p.get_sections()
    assert sections[1].get_section_at(0).get_set_at(0).exercise_name == exercise

    p.move_down(2)

    sections = p.get_sections()
    assert sections[1].get_section_at(1).get_set_at(0).exercise_name == exercise

    p.move_down(2)

    sections = p.get_sections()
    assert sections[1].get_section_at(2).get_set_at(0).exercise_name == exercise


def test_routine_move_exercise_up(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise_1 = str(routine.sections[0].parts[0].exercise.name)
    assert isinstance(routine.sections[1].parts[0], models.RoutineActivity)
    exercise_2 = str(routine.sections[1].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_1
    assert sections[1].get_set_at(0).exercise_name == exercise_2

    p.move_up(0, 0)
    p.move_up(1, 0)

    sections = p.get_sections()
    assert sections[0].get_set_at(1).exercise_name == exercise_1
    assert sections[1].get_set_at(2).exercise_name == exercise_2

    p.move_up(0, 1)
    p.move_up(1, 3)

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_1
    assert sections[1].get_set_at(1).exercise_name == exercise_2


def test_routine_move_exercise_down(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise_1 = str(routine.sections[0].parts[0].exercise.name)
    assert isinstance(routine.sections[1].parts[0], models.RoutineActivity)
    exercise_2 = str(routine.sections[1].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_1
    assert sections[1].get_set_at(0).exercise_name == exercise_2

    p.move_down(0, 0)
    p.move_down(1, 0)

    sections = p.get_sections()
    assert sections[0].get_set_at(1).exercise_name == exercise_1
    assert sections[1].get_set_at(1).exercise_name == exercise_2

    p.move_down(0, 1)
    p.move_down(1, 1)

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise_1
    assert sections[1].get_set_at(2).exercise_name == exercise_2


def test_routine_move_section_by_drag_and_drop(page: Page) -> None:
    routine = USER.routines[0]
    section_rounds = [str(s.rounds) for s in routine.sections]

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    p.drag_section(0, 3)

    assert [str(s.rounds) for s in p.get_sections()] == [
        section_rounds[1],
        section_rounds[2],
        section_rounds[0],
    ]

    p.drag_section(2, 0)

    assert [str(s.rounds) for s in p.get_sections()] == section_rounds

    p.drag_section(0, 2)

    assert [str(s.rounds) for s in p.get_sections()] == [
        section_rounds[1],
        section_rounds[0],
        section_rounds[2],
    ]

    p.drag_section(1, 0)

    assert [str(s.rounds) for s in p.get_sections()] == section_rounds


def test_routine_dragged_section_is_shown_at_pointer(page: Page) -> None:
    routine = USER.routines[0]
    part = routine.sections[0].parts[0]
    assert isinstance(part, models.RoutineActivity)
    exercise = str(part.exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    section = p.top_level_part(0)
    p.start_section_drag(0)

    # The whole section is shown, not just its header
    p.drag_ghost.expect_contains_text(exercise)
    p.drag_ghost.expect_width_of(section)

    p.end_drag()

    assert [str(s.rounds) for s in p.get_sections()] == [str(s.rounds) for s in routine.sections]


def test_routine_move_activity_by_drag_and_drop(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise = str(routine.sections[0].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise
    assert sections[0].is_rest_at(1)

    p.drag_activity(0, 0, 0, 2)

    sections = p.get_sections()
    assert sections[0].is_rest_at(0)
    assert sections[0].get_set_at(1).exercise_name == exercise

    p.drag_activity(0, 1, 1, 0)

    sections = p.get_sections()
    assert len(sections[0].parts) == 1
    assert sections[0].is_rest_at(0)
    assert sections[1].get_set_at(0).exercise_name == exercise

    p.add_section(4)
    p.drag_activity(0, 0, 4, None)

    sections = p.get_sections()
    assert len(sections[0].parts) == 0
    assert sections[3].get_rest_at(0).time == 30

    p.drag_activity_to_section_start(4, 0, 1)

    sections = p.get_sections()
    assert sections[1].get_rest_at(0).time == 30
    assert len(sections[3].parts) == 0


def test_routine_remove_part_by_drag_and_drop(page: Page) -> None:
    routine = USER.routines[0]
    section_rounds = [str(s.rounds) for s in routine.sections]

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    sections = p.get_sections()
    assert len(sections[0].parts) == 2

    p.remove_by_drag(0, 1)

    sections = p.get_sections()
    assert len(sections[0].parts) == 1

    p.remove_by_drag(0)

    assert [str(s.rounds) for s in p.get_sections()] == section_rounds[1:]


def test_routine_remove_section(page: Page) -> None:
    routine = USER.routines[0]
    section_rounds = [str(s.rounds) for s in routine.sections]

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    assert len(p.get_sections()) == len(section_rounds)

    p.remove(0)

    assert [str(s.rounds) for s in p.get_sections()] == section_rounds[1:]

    p.remove(2)

    assert [str(s.rounds) for s in p.get_sections()] == section_rounds[1:2]


def test_routine_remove_activity(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise = str(routine.sections[0].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise
    assert sections[0].is_rest_at(1)
    assert len(sections[0].parts) == 2

    p.remove(0, 1)

    sections = p.get_sections()
    assert sections[0].get_set_at(0).exercise_name == exercise
    assert len(sections[0].parts) == 1

    p.remove(0, 0)

    sections = p.get_sections()
    assert len(sections[0].parts) == 0


def test_routine_notes(page: Page) -> None:
    routine = USER.routines[0]
    assert routine.notes is not None
    notes = "First line\nSecond line"
    updated_notes = "Updated notes"

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    assert p.get_notes() == routine.notes

    p.open_notes_dialog()
    assert p.notes_dialog.get_notes() == routine.notes
    p.set_notes(notes)

    assert p.get_notes() == notes

    p.click_notes()
    p.set_notes(updated_notes)

    p.reload()
    p.expect_page()

    assert p.get_notes() == updated_notes


def test_routine_notes_line_break_with_enter_key(page: Page) -> None:
    routine = USER.routines[0]

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    p.open_notes_dialog()
    p.notes_dialog.set_notes("")
    p.notes_dialog.type_notes("First line\nSecond line")
    p.notes_dialog.save()
    p.wait_until_idle()

    assert p.get_notes() == "First line\nSecond line"


def test_routine_copy_keeps_notes(page: Page) -> None:
    routine = USER.routines[0]
    assert routine.notes is not None
    name = "Copied Routine"

    login(page)
    routines_page = RoutinesPage(page)
    routines_page.goto()

    routines_page.copy_item(0)
    routines_page.dialog.set_name(name)
    routines_page.dialog.save()

    p = RoutinePage(page, routines_page.get_routine_id(name))
    p.goto()

    assert p.get_notes() == routine.notes


def test_routine_show_as_text(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise_1 = str(routine.sections[0].parts[0].exercise.name)
    assert isinstance(routine.sections[1].parts[0], models.RoutineActivity)
    exercise_2 = str(routine.sections[1].parts[0].exercise.name)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    text = p.show_as_text()

    assert text.startswith(f"Routine \u2014 {routine.name}\n")
    assert exercise_1 in text
    assert exercise_2 in text


@pytest.mark.chromium_only
def test_routine_copy_as_text(page: Page) -> None:
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    routine = USER.routines[0]

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    text = p.show_as_text()
    p.text_dialog.copy()

    p.text_dialog.expect_copied()
    assert page.evaluate("navigator.clipboard.readText()").strip() == text


# WebKit does not provide the Notifications API.
@pytest.mark.webkit_incompatible
def test_settings_dialog_with_granted_notification_permission(page: Page) -> None:
    page.context.grant_permissions(["notifications"])

    login(page)

    settings = SettingsDialog(page)
    settings.open()
    settings.expect_open()

    settings.expect_notifications(enabled=False)
    settings.enable_notifications()
    settings.expect_notifications(enabled=True)


# WebKit does not provide the Notifications API.
@pytest.mark.webkit_incompatible
def test_settings_dialog_with_denied_notification_permission(page: Page) -> None:
    page.add_init_script("Object.defineProperty(Notification, 'permission', {get: () => 'denied'})")

    login(page)

    settings = SettingsDialog(page)
    settings.open()
    settings.expect_open()

    settings.expect_notifications(enabled=False)
    settings.expect_notifications_not_allowed()
    settings.expect_notifications_explanation()


def test_routine_tabs(page: Page) -> None:
    routine = USER.routines[0]

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()
    p.expect_tab("routine")
    assert p.get_sections()

    p.select_tab("sessions")
    p.expect_session_items()

    p.select_tab("charts")
    p.expect_chart_label("Set volume")

    p.reload()

    p.expect_tab("charts")
    p.expect_chart_label("Set volume")


def test_routine_delete_training_session(page: Page) -> None:
    routine = USER.routines[0]
    workouts = sorted(
        {w for w in USER.workouts if w.routine_id == routine.id}, key=lambda x: x.date
    )
    workout_1 = str(workouts[-1].date)
    workout_2 = str(workouts[-2].date)

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()
    p.select_tab("sessions")

    p.wait_for_link(workout_1)
    p.wait_for_link(workout_2)

    p.delete_item(0)
    p.dialog.no()

    p.wait_for_link(workout_1)
    p.wait_for_link(workout_2)

    p.delete_item(0)
    p.dialog.delete()

    p.wait_for_link_not_present(workout_1)
    p.wait_for_link(workout_2)


def test_schedule_plan_routine(page: Page) -> None:
    routine = str(USER.routines[-1].name)
    weekday = TODAY.isoweekday()

    login(page)
    p = SchedulePage(page)
    p.goto()

    p.add_slot(weekday, routine)

    p.expect_slots(weekday, [routine])

    home_page = HomePage(page)
    home_page.goto()

    home_page.expect_today_entries([routine])


def test_schedule_show_as_text(page: Page) -> None:
    routine = USER.routines[-1]
    weekday = TODAY.isoweekday()

    login(page)
    p = SchedulePage(page)
    p.goto()

    p.add_slot(weekday, str(routine.name))
    text = p.show_as_text()

    assert text.startswith(f"Schedule\n\n{TODAY:%A}\n- {routine.name}\n")
    assert f"\n\nRoutine \u2014 {routine.name}\n" in text


@pytest.mark.chromium_only
def test_schedule_copy_as_text(page: Page) -> None:
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])

    login(page)
    p = SchedulePage(page)
    p.goto()

    text = p.show_as_text()
    p.text_dialog.copy()

    p.text_dialog.expect_copied()
    assert page.evaluate("navigator.clipboard.readText()").strip() == text


def test_schedule_import_from_text(page: Page) -> None:
    routine_1 = str(USER.routines[0].name)
    routine_2 = str(USER.routines[-1].name)
    rotation = "A/B"

    login(page)
    p = SchedulePage(page)
    p.goto()
    p.open_import_dialog()

    p.import_dialog.set_text(
        f"Schedule\n\nMonday\n- Rotation \u2014 {rotation}\nWednesday\n- {routine_1}\n\n"
        f"Rotation \u2014 {rotation}\n- {routine_1}\n- {routine_2}"
    )
    p.import_dialog.read_text()

    p.import_dialog.expect_slots([rotation, routine_1])

    p.import_dialog.save()

    p.expect_slots(1, [rotation])
    p.expect_slots(3, [routine_1])
    p.expect_rotation(0, rotation, [routine_1, routine_2])


def test_schedule_move_slot_by_drag_and_drop(page: Page) -> None:
    routine_1 = str(USER.routines[0].name)
    routine_2 = str(USER.routines[-1].name)
    weekday = TODAY.isoweekday()
    next_weekday = weekday % 7 + 1

    login(page)
    p = SchedulePage(page)
    p.goto()

    p.add_slot(weekday, routine_1)
    p.add_slot(weekday, routine_2)

    p.drag_slot(weekday, 1, weekday, 0)

    p.expect_slots(weekday, [routine_2, routine_1])

    p.drag_slot(weekday, 0, weekday, 2)

    p.expect_slots(weekday, [routine_1, routine_2])

    p.add_slot(next_weekday, routine_1)
    p.drag_slot(next_weekday, 0, weekday, 1)

    p.expect_slots(weekday, [routine_1, routine_1, routine_2])
    p.expect_slots(next_weekday, [])

    p.drag_slot(weekday, 1, next_weekday)

    p.expect_slots(weekday, [routine_1, routine_2])
    p.expect_slots(next_weekday, [routine_1])


@pytest.mark.chromium_only
def test_schedule_move_slot_by_touch_drag_and_drop(page: Page) -> None:
    routine = str(USER.routines[-1].name)
    weekday = TODAY.isoweekday()
    next_weekday = weekday % 7 + 1

    login(page)
    p = SchedulePage(page)
    p.goto()

    p.add_slot(weekday, routine)

    p.expect_slots(weekday, [routine])

    p.drag_slot_by_touch(weekday, 0, next_weekday)

    p.expect_slots(weekday, [])
    p.expect_slots(next_weekday, [routine])


def test_schedule_remove_slot_by_drag_and_drop(page: Page) -> None:
    routine = str(USER.routines[-1].name)
    weekday = TODAY.isoweekday()

    login(page)
    p = SchedulePage(page)
    p.goto()

    p.add_slot(weekday, routine)

    p.expect_slots(weekday, [routine])

    p.remove_slot(weekday, 0)

    p.expect_slots(weekday, [])


def test_schedule_dragged_slot_is_shown_at_pointer(page: Page) -> None:
    routine = str(USER.routines[-1].name)
    weekday = TODAY.isoweekday()

    login(page)
    p = SchedulePage(page)
    p.goto()

    p.add_slot(weekday, routine)

    slot = p.slot(weekday, 0)
    p.start_slot_drag(weekday, 0)

    p.drag_ghost.expect_text(routine)
    p.drag_ghost.expect_width_of(slot)

    # The copy following the pointer must not be mistaken for another slot
    p.expect_slots(weekday, [routine])

    p.end_drag()

    p.expect_slots(weekday, [routine])


def test_schedule_started_training_session_stays_in_progress(page: Page) -> None:
    routine = str(USER.routines[-1].name)
    weekday = TODAY.isoweekday()

    login(page)
    p = SchedulePage(page)
    p.goto()

    p.add_slot(weekday, routine)

    home_page = HomePage(page)
    home_page.goto()

    home_page.expect_today_entries([routine])
    home_page.expect_today_progress([])

    home_page.start_today_entry(0)
    TrainingSessionPage(page, 0).expect_page()

    home_page.goto()

    home_page.expect_today_entries([routine])
    home_page.expect_today_progress(["0 of 2 sets"])
    home_page.expect_today_completed(0)


def test_today_continue_training_session(page: Page) -> None:
    routine = str(USER.routines[0].name)

    login(page)
    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.set_form(0, (5, None, None, None))
    p.activate_set_action(0)
    p.wait_until_idle()
    p.end_training_session()
    p.expect_end_training_session_hidden()

    home_page = HomePage(page)
    home_page.goto()

    home_page.expect_today_entries([routine])
    home_page.expect_today_progress(["1 of 10 sets"])

    home_page.continue_today_entry(0)

    p.expect_page()
    p.expect_edit_mode()
    p.expect_end_training_session_visible()
    # The focused set without input shows no set action.
    expect(p.set_action(1)).to_have_count(0)
    expect(p.set_action(2)).to_be_visible()


def test_today_view_training_session_while_another_is_ongoing(page: Page) -> None:
    routine_1 = str(USER.routines[0].name)
    routine_2 = str(USER.routines[-1].name)
    weekday = TODAY.isoweekday()

    login(page)
    training_sessions = TrainingSessionsPage(page)
    training_sessions.goto()
    training_sessions.add_training_session(routine_1)

    p = TrainingSessionPage(page, 0)
    p.expect_page()
    p.set_form(0, (5, None, None, None))
    p.activate_set_action(0)
    p.wait_until_idle()
    p.end_training_session()
    p.expect_end_training_session_hidden()

    schedule = SchedulePage(page)
    schedule.goto()
    schedule.add_slot(weekday, routine_2)

    home_page = HomePage(page)
    home_page.goto()
    home_page.start_today_entry(0)
    TrainingSessionPage(page, 1).expect_page()

    home_page.goto()

    home_page.expect_today_entries([routine_2, routine_1])
    home_page.expect_today_actions(continue_count=1, view_count=1)


def test_schedule_rotation(page: Page) -> None:
    # `routine_1` has been trained most recently, so the rotation continues with `routine_2`
    routine_1 = str(USER.routines[0].name)
    routine_2 = str(USER.routines[-1].name)
    rotation = "A/B"
    weekday = TODAY.isoweekday()

    login(page)
    p = SchedulePage(page)
    p.goto()

    p.add_rotation(rotation)
    p.add_rotation_routine(0, routine_1)
    p.add_rotation_routine(0, routine_2)

    p.expect_rotation(0, rotation, [routine_1, routine_2])

    p.add_slot(weekday, rotation)
    p.add_slot(weekday, rotation)

    p.expect_slots(weekday, [rotation, rotation])

    home_page = HomePage(page)
    home_page.goto()

    home_page.expect_today_entries([routine_2, routine_1])
    home_page.expect_today_rotations([rotation, rotation])

    home_page.start_today_entry(0)
    TrainingSessionPage(page, 0).expect_page()

    home_page.goto()

    home_page.expect_today_entries([routine_2, routine_1])
    home_page.expect_today_rotations([rotation, rotation])
    home_page.expect_today_progress(["0 of 2 sets"])


def test_schedule_rotation_rename_and_delete(page: Page) -> None:
    routine = str(USER.routines[0].name)
    weekday = TODAY.isoweekday()

    login(page)
    p = SchedulePage(page)
    p.goto()

    p.add_rotation("A/B")
    p.add_rotation_routine(0, routine)
    p.add_slot(weekday, "A/B")

    p.rename_rotation(0, "Push/Pull")

    p.expect_rotation(0, "Push/Pull", [routine])

    p.delete_rotation(0)

    p.expect_rotations(1)

    p.remove_slot(weekday, 0)

    p.expect_slots(weekday, [])

    p.delete_rotation(0)

    p.expect_rotations(0)


def test_schedule_rotation_reorder_and_remove_routines_by_drag_and_drop(page: Page) -> None:
    routine_1 = str(USER.routines[0].name)
    routine_2 = str(USER.routines[-1].name)
    rotation = "A/B"

    login(page)
    p = SchedulePage(page)
    p.goto()

    p.add_rotation(rotation)
    p.add_rotation_routine(0, routine_1)
    p.add_rotation_routine(0, routine_2)

    p.expect_rotation(0, rotation, [routine_1, routine_2])

    p.drag_rotation_routine(0, 1, 0, 0)

    p.expect_rotation(0, rotation, [routine_2, routine_1])

    p.remove_rotation_routine(0, 0)

    p.expect_rotation(0, rotation, [routine_1])

    p.remove_rotation_routine(0, 0)

    p.expect_rotation(0, rotation, [])

    p.delete_rotation(0)

    p.expect_rotations(0)


def test_schedule_blocked_routine_deletion(page: Page) -> None:
    routine = str(USER.routines[0].name)

    login(page)
    p = SchedulePage(page)
    p.goto()

    p.add_slot(1, routine)

    routines_page = RoutinesPage(page)
    routines_page.goto()

    routines_page.table.expect_value(1, 1, 1, routine)

    routines_page.delete_item(0)
    routines_page.dialog.click_delete()

    routines_page.notification.expect_error()
    routines_page.notification.expect_reason("Routine is used in the schedule")
    routines_page.notification.expect_action("Delete routine")
    routines_page.dialog.no()

    routines_page.table.expect_value(1, 1, 1, routine)


def test_exercises_add(page: Page) -> None:
    exercise = sorted(USER.exercises, key=lambda x: x.name)[1]
    name = exercise.name
    new_name = "A"

    assert new_name != name

    login(page)
    p = ExercisesPage(page)
    p.goto()

    expected_current = {e.name for e in USER.exercises if e.name in CURRENT_WORKOUT_EXERCISES}
    expected_previous = {e.name for e in USER.exercises if e.name in PREVIOUS_WORKOUT_EXERCISES}

    p.table.expect_rows(1, len(expected_current))
    p.table.expect_rows(2, len(expected_previous))

    assert {e[0] for e in p.table.get_body(1)} == expected_current
    assert {e[0] for e in p.table.get_body(2)} == expected_previous

    p.table.expect_value(1, 1, 1, name)

    p.fab().click()
    p.dialog.wait_until_open()

    expect(p.dialog.name_error).to_be_hidden()

    p.dialog.set_name(new_name)
    p.dialog.set_name("")

    expect(p.dialog.name_error).to_be_visible()

    p.dialog.cancel()

    p.add_exercise(new_name)

    p.table.expect_value(1, 1, 1, new_name)

    p.table.expect_rows(1, len(expected_current) + 1)

    assert {e[0] for e in p.table.get_body(1)} == {new_name, *expected_current}
    assert {e[0] for e in p.table.get_body(2)} == expected_previous


def test_exercises_add_from_catalog(page: Page) -> None:
    name = "Barbell Bench Press"

    login(page)
    catalog_page = CatalogPage(page, name)
    catalog_page.goto()
    properties = catalog_page.get_properties()
    muscles = catalog_page.get_muscles()

    assert properties
    assert muscles

    p = ExercisesPage(page)
    p.goto()
    p.search(name)
    p.add_catalog_exercise(0)
    p.open_exercise(name)

    exercise_page = ExercisePage(page)
    exercise_page.expect_page()

    assert exercise_page.get_properties() == properties
    assert exercise_page.get_muscles() == muscles


def test_exercises_add_with_filter(page: Page) -> None:
    name = "Filtered Exercise"
    muscle = "Pecs"

    login(page)
    p = ExercisesPage(page)
    p.goto()

    p.open_filter()
    p.toggle_filter("force", "Push")
    p.filter_muscle(muscle, "Primary", "worked")
    p.apply_filter()

    p.add_exercise(name, "Compound")

    assert {e[0] for e in p.table.get_body(1)} == {name}

    p.open_exercise(name)

    exercise_page = ExercisePage(page)
    exercise_page.expect_page()

    assert exercise_page.get_properties() == ["Push", "Compound"]
    exercise_page.expect_muscle(muscle)


def test_exercises_filter_by_worked_and_stretched_muscle(page: Page) -> None:
    name = "Hybrid Exercise"

    login(page)
    p = ExercisesPage(page)
    p.goto()

    p.open_filter()
    p.filter_muscle("Erector Spinae", "Primary", "worked")
    p.filter_muscle("Hamstrings", "Primary", "stretched")
    p.apply_filter()

    p.add_exercise(name)

    assert {e[0] for e in p.table.get_body(1)} == {name}

    p.open_exercise(name)

    exercise_page = ExercisePage(page)
    exercise_page.expect_page()
    exercise_page.expect_muscle("Erector Spinae")
    exercise_page.expect_stretched_muscle("Hamstrings")


def test_exercises_add_from_catalog_with_filtered_out_exercise(page: Page) -> None:
    name = "Barbell Bench Press"

    login(page)
    p = ExercisesPage(page)
    p.goto()
    p.add_exercise(name)

    p.open_filter()
    p.toggle_filter("force", "Push")
    p.apply_filter()
    p.search(name)

    p.expect_catalog_exercise(name)
    p.expect_no_catalog_exercise_creation()


def test_exercises_search_catalog_by_alias(page: Page) -> None:
    login(page)
    p = ExercisesPage(page)
    p.goto()
    p.search("Dumbbell RDL")

    p.expect_catalog_exercise("Dumbbell Romanian Deadlift")
    p.expect_catalog_exercise_aliases("Dumbbell RDL")


def test_catalog_other_names(page: Page) -> None:
    login(page)
    catalog_page = CatalogPage(page, "Barbell Bench Press")
    catalog_page.goto()

    catalog_page.expect_other_names("Bench Press")


def test_exercises_update_from_catalog(page: Page) -> None:
    name = "Dip"
    variation = "Dip (weighted)"

    login(page)
    catalog_page = CatalogPage(page, name)
    catalog_page.goto()
    properties = catalog_page.get_properties()
    muscles = catalog_page.get_muscles()

    assert properties
    assert muscles

    p = ExercisesPage(page)
    p.goto()
    p.add_exercise(name)
    p.add_exercise(variation)

    p.open_catalog_update()
    p.expect_catalog_updates(name, variation)
    p.expect_catalog_update_selected(name, selected=True)
    p.expect_catalog_update_selected(variation, selected=False)
    p.expect_catalog_update_source(variation, name)
    p.apply_catalog_updates()
    p.expect_catalog_updates(variation)
    p.toggle_catalog_update(variation)
    p.apply_catalog_updates()
    p.expect_catalog_updates()
    p.dialog.close()

    exercise_page = ExercisePage(page)

    for exercise in [name, variation]:
        p.goto()
        p.search(exercise)
        p.open_exercise(exercise)
        exercise_page.expect_page()

        assert exercise_page.get_properties() == properties
        assert exercise_page.get_muscles() == muscles

    exercise_page.toggle_properties("Trap Bar")

    assert exercise_page.get_properties() == [*properties, "Trap Bar"]

    p.goto()
    p.open_catalog_update()
    p.expect_catalog_updates()
    p.select_catalog_update_mode("Replace all values")
    p.expect_catalog_updates(variation)
    p.expect_catalog_update_selected(variation, selected=False)
    p.toggle_catalog_update(variation)
    p.apply_catalog_updates()
    p.confirm_catalog_updates()
    p.expect_catalog_updates()
    p.dialog.close()

    p.search(variation)
    p.open_exercise(variation)
    exercise_page.expect_page()

    assert exercise_page.get_properties() == properties


def test_exercises_update_from_chosen_catalog_exercise(page: Page) -> None:
    name = "Weighted Chin-Up"
    catalog_name = "Chin Up"

    login(page)
    catalog_page = CatalogPage(page, catalog_name)
    catalog_page.goto()
    properties = catalog_page.get_properties()
    muscles = catalog_page.get_muscles()

    assert properties
    assert muscles

    p = ExercisesPage(page)
    p.goto()
    p.add_exercise(name)

    p.open_catalog_update()
    p.expect_catalog_choice(name)
    p.open_catalog_picker(name)
    p.expect_catalog_picker_search(catalog_name)
    p.pick_catalog_exercise(catalog_name)
    p.expect_no_catalog_choice(name)
    p.expect_catalog_updates(name)
    p.expect_catalog_update_source(name, catalog_name)
    p.expect_catalog_update_selected(name, selected=True)
    p.apply_catalog_updates()
    p.expect_catalog_update_selected(name, selected=False)
    p.dialog.close()

    p.search(name)
    p.open_exercise(name)

    exercise_page = ExercisePage(page)
    exercise_page.expect_page()

    assert exercise_page.get_properties() == properties
    assert exercise_page.get_muscles() == muscles


def test_exercises_choosing_a_catalog_exercise_selects_the_update(page: Page) -> None:
    name = "Dip"
    variation = "Dip (weighted)"

    login(page)
    p = ExercisesPage(page)
    p.goto()
    p.add_exercise(name)
    p.add_exercise(variation)

    p.open_catalog_update()
    p.toggle_catalog_update(name)
    p.expect_catalog_update_selected(name, selected=False)
    p.expect_catalog_update_selected(variation, selected=False)
    p.open_catalog_picker(variation)
    p.pick_catalog_exercise("Ring Dip")
    p.expect_catalog_update_source(variation, "Ring Dip")
    p.expect_catalog_update_selected(variation, selected=True)
    p.expect_catalog_update_selected(name, selected=False)


def test_exercises_update_from_catalog_keeps_exercises_to_choose_for(page: Page) -> None:
    name = "Dip"
    unmatched = "Weighted Chin-Up"

    login(page)
    p = ExercisesPage(page)
    p.goto()
    p.add_exercise(name)
    p.add_exercise(unmatched)

    p.open_catalog_update()
    p.expect_catalog_updates(name)
    p.expect_catalog_choice(unmatched)
    p.apply_catalog_updates()
    p.expect_catalog_updates()
    p.expect_catalog_choice(unmatched)


def test_exercise_update_from_catalog_through_options(page: Page) -> None:
    name = "Dip"

    login(page)
    catalog_page = CatalogPage(page, name)
    catalog_page.goto()
    properties = catalog_page.get_properties()
    muscles = catalog_page.get_muscles()

    p = ExercisesPage(page)
    p.goto()
    p.add_exercise(name)
    p.search(name)
    p.open_exercise(name)

    exercise_page = ExercisePage(page)
    exercise_page.expect_page()
    exercise_page.open_catalog_update()
    exercise_page.apply_catalog_updates()
    exercise_page.expect_no_dialog()

    assert exercise_page.get_properties() == properties
    assert exercise_page.get_muscles() == muscles


def test_exercises_filter_by_property(page: Page) -> None:
    exercise = USER.exercises[0]

    assert exercise.force == 1, "test data must contain an exercise with the force Push"

    login(page)
    p = ExercisesPage(page)
    p.goto()

    p.open_filter()
    p.toggle_filter("force", "Push")
    p.apply_filter()

    assert {e[0] for e in p.table.get_body(1)} == {exercise.name}

    p.open_filter()
    p.toggle_filter("force", "Push")
    p.toggle_filter("force", "Not Set")
    p.apply_filter()

    assert {e[0] for e in p.table.get_body(1)} == {
        e.name for e in USER.exercises if e.name in CURRENT_WORKOUT_EXERCISES and not e.force
    }


def test_exercises_filter_persisting(page: Page) -> None:
    exercise = USER.exercises[0]

    assert exercise.force == 1, "test data must contain an exercise with the force Push"

    login(page)
    p = ExercisesPage(page)
    p.goto()

    p.open_filter()
    p.toggle_filter("force", "Push")
    p.apply_filter()

    p.reload()

    assert {e[0] for e in p.table.get_body(1)} == {exercise.name}

    p.open_exercise(exercise.name)
    ExercisePage(page, exercise.id).expect_page()
    page.go_back()
    p.expect_page()
    p.wait_until_idle()

    assert {e[0] for e in p.table.get_body(1)} == {exercise.name}


def test_exercises_filter_by_muscle(page: Page) -> None:
    muscle = "Pecs"
    primary = USER.exercises[0]
    secondary = USER.exercises[1]

    assert primary.muscles[0].stimulus == 100, (
        f"test data must contain an exercise with {muscle} as primary muscle"
    )
    assert secondary.muscles[0].stimulus == 50, (
        f"test data must contain an exercise with {muscle} as secondary muscle"
    )
    assert primary.name in PREVIOUS_WORKOUT_EXERCISES
    assert secondary.name in CURRENT_WORKOUT_EXERCISES

    login(page)
    p = ExercisesPage(page)
    p.goto()

    p.open_filter()
    p.filter_muscle(muscle, "Primary", "worked")
    p.apply_filter()

    assert {e[0] for e in p.table.get_body(1)} == {primary.name}

    p.goto()

    p.open_filter()
    p.filter_muscle(muscle, "Secondary", "worked")
    p.apply_filter()

    assert {e[0] for e in p.table.get_body(1)} == {secondary.name}


def test_exercises_copy(page: Page) -> None:
    new_name = "Copied Exercise"

    login(page)
    p = ExercisesPage(page)
    p.goto()

    p.table.expect_rows(1, len(CURRENT_WORKOUT_EXERCISES))

    current = {e[0] for e in p.table.get_body(1)}
    assert new_name not in current

    p.copy_exercise(0, new_name)

    p.table.expect_rows(1, len(CURRENT_WORKOUT_EXERCISES) + 1)

    assert new_name in {e[0] for e in p.table.get_body(1)}


def test_exercises_copy_keeps_notes(page: Page) -> None:
    exercise = next(e for e in USER.exercises if e.notes)
    new_name = "Copied Exercise"

    login(page)
    p = ExercisesPage(page)
    p.goto()

    p.copy_exercise(sorted(CURRENT_WORKOUT_EXERCISES).index(exercise.name), new_name)
    p.open_exercise(new_name)

    assert ExercisePage(page).get_notes() == exercise.notes


def test_exercises_rename(page: Page) -> None:
    current_name = sorted(CURRENT_WORKOUT_EXERCISES)[0]
    new_name = "Changed Exercise"

    assert current_name != new_name

    login(page)
    p = ExercisesPage(page)
    p.goto()

    p.table.expect_value(1, 1, 1, current_name)

    p.rename_item(0)
    p.dialog.set_name(new_name)
    p.dialog.cancel()

    p.table.expect_value(1, 1, 1, current_name)

    p.rename_item(0)
    p.dialog.set_name(new_name)
    p.dialog.save()

    p.table.expect_value(1, 1, 1, new_name)


def test_exercises_delete(page: Page) -> None:
    current_exercises = sorted(CURRENT_WORKOUT_EXERCISES)
    current_name_1 = current_exercises[0]
    current_name_2 = current_exercises[1]
    current_name_3 = current_exercises[2]

    login(page)
    p = ExercisesPage(page)
    p.goto()

    p.table.expect_value(1, 1, 1, current_name_1)

    p.delete_item(0)
    p.dialog.no()

    p.table.expect_value(1, 1, 1, current_name_1)

    p.delete_item(0)
    p.dialog.delete()

    p.table.expect_value(1, 1, 1, current_name_2)

    p.delete_item(0)
    p.dialog.delete()

    p.table.expect_value(1, 1, 1, current_name_3)

    for _ in current_exercises[3:]:
        p.delete_item(1)
        p.dialog.delete()

    previous_name = sorted(PREVIOUS_WORKOUT_EXERCISES)[0]

    p.table.expect_value(2, 1, 1, previous_name)

    p.delete_item(0)
    p.dialog.no()

    p.table.expect_value(2, 1, 1, previous_name)

    p.delete_item(0)
    p.dialog.delete()

    p.table.expect_rows(1, 1)

    assert p.table.get_body(1) == [[previous_name, ""]]


def test_exercise_tabs(page: Page) -> None:
    exercise = sorted(USER.exercises, key=lambda x: x.name)[1]

    login(page)
    p = ExercisePage(page, exercise.id)
    p.goto()
    p.expect_tab("exercise")
    assert p.get_muscles()

    p.select_tab("sessions")
    p.expect_session_items()

    p.select_tab("charts")
    p.expect_chart_label("Set volume")

    p.reload()

    p.expect_tab("charts")
    p.expect_chart_label("Set volume")


def test_exercise_routines(page: Page) -> None:
    routine = USER.routines[0]
    assert isinstance(routine.sections[0].parts[0], models.RoutineActivity)
    exercise = routine.sections[0].parts[0].exercise

    login(page)
    p = ExercisePage(page, exercise.id)
    p.goto()
    p.select_tab("routines")

    assert [routine.name] in p.table.get_body()

    p.click_routine(routine.name)

    r = RoutinePage(page, routine.id)
    r.expect_page()
    r.expect_tab("routine")


def test_exercise_delete_workout(page: Page) -> None:
    exercise = sorted(USER.exercises, key=lambda x: x.name)[1]
    workouts = sorted({ws.workout for ws in exercise.sets}, key=lambda x: x.date)
    workout_1 = str(workouts[-1].date)
    workout_2 = str(workouts[-2].date)

    login(page)
    p = ExercisePage(page, exercise.id)
    p.goto()
    p.select_tab("sessions")

    p.table.expect_value(1, 1, 1, workout_1)

    p.delete_item(0)
    p.dialog.no()

    p.table.expect_value(1, 1, 1, workout_1)

    p.delete_item(0)
    p.dialog.delete()

    p.table.expect_value(1, 1, 1, workout_2)


def test_exercise_change_muscles(page: Page) -> None:
    exercise = next((e for e in USER.exercises if not e.muscles), None)
    assert exercise is not None, "test data must contain an exercise without muscles"

    login(page)
    p = ExercisePage(page, exercise.id)
    p.goto()

    p.expect_no_muscle("Neck")

    p.cycle_muscle("Neck", "worked")

    p.expect_muscle("Neck")


def test_routine_stretch_per_muscle(page: Page) -> None:
    routine = next(r for r in USER.routines if r.name == "Stretching")

    login(page)
    p = RoutinePage(page, routine.id)
    p.goto()

    p.expect_stretch_per_muscle("Hamstrings", "2", "2")


def test_exercise_change_stretched_muscles(page: Page) -> None:
    exercise = next((e for e in USER.exercises if not e.muscles), None)
    assert exercise is not None, "test data must contain an exercise without muscles"

    login(page)
    p = ExercisePage(page, exercise.id)
    p.goto()

    p.expect_no_stretched_muscle("Hamstrings")

    p.cycle_muscle("Hamstrings", "stretched")

    p.expect_stretched_muscle("Hamstrings")
    p.expect_no_muscle("Hamstrings")


def test_exercise_change_properties(page: Page) -> None:
    exercise = next((e for e in USER.exercises if not e.equipment), None)
    assert exercise is not None, "test data must contain an exercise without properties"

    login(page)
    p = ExercisePage(page, exercise.id)
    p.goto()

    assert p.get_properties() == []

    p.toggle_properties("Push", "Compound", "Barbell", "Dumbbell")
    p.reload()

    assert p.get_properties() == ["Push", "Compound", "Barbell", "Dumbbell"]

    p.toggle_properties("Pull", "Dumbbell")
    p.reload()

    assert p.get_properties() == ["Pull", "Compound", "Barbell"]

    p.toggle_properties("Pull", "Compound", "Barbell")
    p.reload()

    assert p.get_properties() == []


def test_exercise_change_properties_by_clicking_them(page: Page) -> None:
    exercise = next(e for e in USER.exercises if e.equipment)

    login(page)
    p = ExercisePage(page, exercise.id)
    p.goto()

    properties = p.get_properties()
    assert "Kettlebell" not in properties

    p.click_caption("Worked muscles")
    p.toggle_properties_in_dialog("Kettlebell")

    assert p.get_properties() == [*properties, "Kettlebell"]

    p.click_caption("Properties")
    p.toggle_properties_in_dialog("Kettlebell")

    assert p.get_properties() == properties

    p.click_caption("Equipment")
    p.toggle_properties_in_dialog("Kettlebell")

    assert p.get_properties() == [*properties, "Kettlebell"]

    p.muscle_tag(p.get_muscles()[0]).click()

    p.expect_no_dialog()


def test_exercise_change_properties_by_clicking_no_data(page: Page) -> None:
    name = "Exercise Without Data"

    login(page)
    exercises_page = ExercisesPage(page)
    exercises_page.goto()
    exercises_page.add_exercise(name)
    exercises_page.open_exercise(name)

    p = ExercisePage(page)
    p.expect_page()

    p.click_no_data()
    p.toggle_properties_in_dialog("Push")

    assert p.get_properties() == ["Push"]


def test_exercise_notes(page: Page) -> None:
    exercise = next(e for e in USER.exercises if e.notes)
    notes = "First line\nSecond line"
    updated_notes = "Updated notes"

    login(page)
    p = ExercisePage(page, exercise.id)
    p.goto()

    assert p.get_notes() == exercise.notes

    p.open_notes_dialog()
    assert p.notes_dialog.get_notes() == exercise.notes
    p.set_notes(notes)

    assert p.get_notes() == notes

    p.click_notes()
    p.set_notes(updated_notes)

    p.reload()
    p.expect_page()

    assert p.get_notes() == updated_notes


def test_navbar_stopwatch(page: Page) -> None:
    login(page)
    HomePage(page).expect_page()
    dialog = MetronomeTimerStopwatchDialog(page)
    dialog.open()

    dialog.expect_stopwatch_seconds(0)

    dialog.start_pause_stopwatch()
    page.wait_for_timeout(1100)

    assert dialog.stopwatch_seconds() > 0


def test_navbar_stopwatch_pause_holds_the_time(page: Page) -> None:
    login(page)
    HomePage(page).expect_page()
    dialog = MetronomeTimerStopwatchDialog(page)
    dialog.open()

    dialog.start_pause_stopwatch()
    page.wait_for_timeout(1100)
    dialog.start_pause_stopwatch()
    paused = dialog.stopwatch_seconds()
    page.wait_for_timeout(1100)

    assert dialog.stopwatch_seconds() == paused


def test_navbar_stopwatch_reset_while_running_keeps_it_running(page: Page) -> None:
    login(page)
    HomePage(page).expect_page()
    dialog = MetronomeTimerStopwatchDialog(page)
    dialog.open()

    dialog.start_pause_stopwatch()
    page.wait_for_timeout(1100)
    dialog.reset_stopwatch()
    page.wait_for_timeout(1100)

    assert 0 < dialog.stopwatch_seconds() < 2


def test_navbar_stopwatch_click_on_a_stopped_time_resets_it(page: Page) -> None:
    login(page)
    HomePage(page).expect_page()
    dialog = MetronomeTimerStopwatchDialog(page)
    dialog.open()

    dialog.start_pause_stopwatch()
    page.wait_for_timeout(1100)
    dialog.start_pause_stopwatch()
    assert dialog.stopwatch_seconds() > 0

    dialog.click_stopwatch_time()

    dialog.expect_stopwatch_seconds(0)


def test_navbar_timer_counts_past_zero(page: Page) -> None:
    login(page)
    HomePage(page).expect_page()
    dialog = MetronomeTimerStopwatchDialog(page)
    dialog.open()

    dialog.set_timer(2)
    dialog.start_pause_timer()
    page.wait_for_timeout(3500)

    assert dialog.timer_seconds() < 0


def test_navbar_timer_reset_restores_the_configured_time(page: Page) -> None:
    login(page)
    HomePage(page).expect_page()
    dialog = MetronomeTimerStopwatchDialog(page)
    dialog.open()

    dialog.set_timer(5)
    dialog.start_pause_timer()
    page.wait_for_timeout(1500)
    assert dialog.timer_seconds() < 5

    dialog.reset_timer()

    dialog.expect_timer_seconds(5)


def test_navbar_metronome_starts_and_pauses(page: Page) -> None:
    login(page)
    HomePage(page).expect_page()
    dialog = MetronomeTimerStopwatchDialog(page)
    dialog.open()

    dialog.expect_metronome_active(active=False)

    dialog.start_pause_metronome()
    dialog.expect_metronome_active(active=True)

    dialog.start_pause_metronome()
    dialog.expect_metronome_active(active=False)


def test_navbar_metronome_plays_a_tempo(page: Page) -> None:
    login(page)
    HomePage(page).expect_page()
    dialog = MetronomeTimerStopwatchDialog(page)
    dialog.open()

    dialog.set_metronome_tempo("3", "1", "1", "0")
    dialog.expect_metronome_tempo("3", "1", "1", "0")
    dialog.expect_metronome_bar(4)

    dialog.start_pause_metronome()
    dialog.expect_metronome_active(active=True)

    # The bar follows the tempo the metronome plays
    page.wait_for_timeout(1500)
    assert dialog.get_metronome_bar_fills()[0] > 0


def test_navbar_metronome_stops_for_a_tempo_it_cannot_play(page: Page) -> None:
    login(page)
    HomePage(page).expect_page()
    dialog = MetronomeTimerStopwatchDialog(page)
    dialog.open()

    dialog.set_metronome_tempo("3", "1", "1", "0")
    dialog.start_pause_metronome()
    dialog.expect_metronome_active(active=True)

    dialog.set_metronome_tempo("1000")
    dialog.expect_metronome_active(active=False)
    dialog.expect_metronome_playable(playable=False)

    dialog.set_metronome_tempo("3")
    dialog.expect_metronome_playable(playable=True)


def test_navbar_1rm_calculator(page: Page) -> None:
    login(page)
    p = HomePage(page)
    p.expect_page()

    p.navbar.open_1rm_calculator()

    dialog = OneRepMaxCalculatorDialog(page)
    dialog.wait_until_open()

    assert dialog.get_weight() == "100"
    assert dialog.get_reps() == "5"

    reps_100, weight_100 = dialog.get_table_row(100)
    assert reps_100 == "1"
    weight_100_float = float(weight_100)
    assert weight_100_float > 0.0

    dialog.set_weight(80.0)
    dialog.set_reps(10)

    reps_100_new, weight_100_new = dialog.get_table_row(100)
    assert reps_100_new == "1"
    assert float(weight_100_new) != weight_100_float

    dialog.close()
    dialog.wait_until_closed()

    p.navbar.open_1rm_calculator()
    dialog.wait_until_open()
    assert dialog.get_weight() == "80"
    assert dialog.get_reps() == "10"


def test_navbar_drop_set_calculator(page: Page) -> None:
    login(page)
    p = HomePage(page)
    p.expect_page()

    p.navbar.open_drop_set_calculator()

    dialog = DropSetCalculatorDialog(page)
    dialog.wait_until_open()

    assert dialog.get_start_weight() == "100"
    assert dialog.get_drop_percentage() == "20"
    assert dialog.get_increment() == "2"
    assert not dialog.has_fill()

    rows = dialog.get_rows()
    assert rows[0] == ("100.0", "100.0", "100")
    assert rows[1] == ("80.0", "80.0", "80")
    assert rows[2] == ("64.0", "64.0", "64")
    assert rows[3] == ("51.2", "50.0", "50")
    for current, nxt in pairwise(rows):
        assert float(nxt[2]) < float(current[2])

    dialog.set_start_weight(50.0)
    dialog.set_drop_percentage(50)
    dialog.set_increment("5")
    rows_new = dialog.get_rows()
    assert rows_new[0] == ("100.0", "100.0", "50")
    assert rows_new[1] == ("50.0", "50.0", "25")
    assert rows_new[2] == ("25.0", "20.0", "10")

    dialog.close()
    dialog.wait_until_closed()

    p.navbar.open_drop_set_calculator()
    dialog.wait_until_open()
    assert dialog.get_start_weight() == "50"
    assert dialog.get_drop_percentage() == "50"
    assert dialog.get_increment() == "5"


def test_notification_shown_above_dialog(browser: Browser) -> None:
    with failed_exercise_add(browser) as p:
        p.notification.expect_reason("Server unreachable")
        p.notification.expect_action("Add exercise")
        # A missing connection is recoverable, so the failure is shown as a warning, not an error
        p.notification.expect_warning()
        # Dismissing requires the close button to receive the click, which only succeeds if the
        # notification is stacked above the open dialog
        p.notification.dismiss()


def test_notification_auto_dismisses(browser: Browser) -> None:
    with failed_exercise_add(browser) as p:
        p.notification.expect_visible()
        p.notification.expect_auto_dismissed()


def test_notification_progress_pauses_on_hover(browser: Browser) -> None:
    with failed_exercise_add(browser) as p:
        p.notification.expect_visible()
        p.notification.expect_paused_while_hovered()


def test_stacked_notifications_all_auto_dismiss(browser: Browser) -> None:
    with failed_exercise_add(browser) as p:
        p.notification.expect_visible()
        # Trigger a second failed save so a notification stacks on top of the first
        p.dialog.click_save()
        p.notification.expect_stacked(1)
        # Both must auto-dismiss: the top one, then the one that resurfaces beneath it.
        p.notification.expect_auto_dismissed(timeout=20_000)


def test_notification_recorded_in_log(browser: Browser) -> None:
    with failed_exercise_add(browser) as p:
        p.notification.expect_reason("Server unreachable")
        p.dialog.cancel()
        about = AboutDialog(p.page)
        about.open()
        # The shown message generalizes the cause, the log keeps the original error
        about.expect_log_warning("failed to add exercise: no connection")


def test_unreachable_server_shown_instead_of_data(browser: Browser) -> None:
    # Block the service worker so `page.route` can intercept the API request it would
    # otherwise handle out of the page's reach
    context = browser.new_context(service_workers="block")
    try:
        page = context.new_page()
        login(page)

        # Users are read from the server rather than from the local database, so blocking the
        # request leaves the dialog without data to show
        page.route("**/api/users", lambda route: route.abort())

        admin = AdminDialog(page)
        admin.open()

        admin.expect_server_unreachable()
    finally:
        context.close()


def test_failed_synchronization_reported_once(browser: Browser) -> None:
    # Block the service worker so `page.route` can intercept the API requests it would
    # otherwise handle out of the page's reach
    context = browser.new_context(service_workers="block")
    try:
        page = context.new_page()
        login(page)
        p = ExercisesPage(page)
        p.goto()
        # A synchronization still in progress would suppress the manually triggered one
        p.navbar.expect_synchronization_to_be_finished()

        # Fail every read request so all collection synchronizations of the next run fail
        page.route(
            "**/api/**",
            lambda route: route.abort() if route.request.method == "GET" else route.continue_(),
        )

        p.navbar.refresh_data()

        p.notification.expect_reason("Server unreachable")
        p.notification.expect_action("Synchronize")
        # A missing connection is recoverable, so the failure is shown as a warning, not an error
        p.notification.expect_warning()
        # The collections are synchronized in parallel, but all their failures share one report
        p.notification.expect_not_stacked()
    finally:
        context.close()


def test_timed_out_synchronization_reported_as_unreachable(browser: Browser) -> None:
    # Block the service worker so `page.route` can intercept the API requests it would
    # otherwise handle out of the page's reach
    context = browser.new_context(service_workers="block")
    try:
        page = context.new_page()
        login(page)
        p = ExercisesPage(page)
        p.goto()
        # A synchronization still in progress would suppress the manually triggered one
        p.navbar.expect_synchronization_to_be_finished()

        def stall_reads(route: Route) -> None:
            # Leave read requests unanswered so the synchronization runs into its timeout
            if route.request.method != "GET":
                route.continue_()

        page.route("**/api/**", stall_reads)

        p.navbar.refresh_data()

        # Allow for the request timeout of the frontend plus margin
        p.notification.expect_reason("Server unreachable", timeout=15_000)
        p.notification.expect_action("Synchronize")
        p.notification.expect_warning()
    finally:
        context.close()


def test_automatic_synchronization_on_return_to_the_app(browser: Browser) -> None:
    routine = USER.routines[0]

    with page_without_service_worker(browser) as page:
        page.clock.install(time=datetime.now(UTC))
        login(page)
        p = RoutinesPage(page)
        p.goto()
        p.navbar.expect_synchronization_to_be_finished()

        rename_routine_on_another_device(browser, routine.id, "Renamed elsewhere")
        page.clock.set_system_time(datetime.now(UTC) + timedelta(minutes=1, seconds=1))
        p.return_to_app()

        p.expect_routine("Renamed elsewhere")


def test_automatic_synchronization_skipped_within_a_minute(browser: Browser) -> None:
    with page_without_service_worker(browser) as page:
        login(page)
        p = RoutinesPage(page)
        p.goto()
        p.navbar.expect_synchronization_to_be_finished()

        with recorded_api_requests(page) as requests:
            p.return_to_app()
            page.wait_for_timeout(1000)

        assert requests == []


def test_automatic_synchronization_on_restored_connection(browser: Browser) -> None:
    routine = USER.routines[0]

    with page_without_service_worker(browser) as page:
        login(page)
        p = RoutinesPage(page)
        p.goto()
        p.navbar.expect_synchronization_to_be_finished()

        rename_routine_on_another_device(browser, routine.id, "Renamed elsewhere")
        # The previous run started less than a minute ago, which delays only a return to the app
        page.context.set_offline(True)
        page.context.set_offline(False)

        p.expect_routine("Renamed elsewhere")


def test_automatic_synchronization_skipped_while_offline(browser: Browser) -> None:
    with page_without_service_worker(browser) as page:
        page.clock.install(time=datetime.now(UTC))
        login(page)
        p = RoutinesPage(page)
        p.goto()
        p.navbar.expect_synchronization_to_be_finished()

        page.context.set_offline(True)
        try:
            page.clock.set_system_time(datetime.now(UTC) + timedelta(minutes=1, seconds=1))
            p.return_to_app()
            page.wait_for_timeout(1000)

            p.notification.expect_hidden()
        finally:
            page.context.set_offline(False)


def test_automatic_synchronization_skipped_during_a_training_session(browser: Browser) -> None:
    with page_during_a_training_session(browser) as page:
        p = HomePage(page)
        page.clock.set_system_time(datetime.now(UTC) + timedelta(minutes=1, seconds=1))

        with recorded_api_requests(page) as requests:
            p.return_to_app()
            page.wait_for_timeout(1000)

        assert requests == []


def test_automatic_synchronization_during_a_training_session_left_for_hours(
    browser: Browser,
) -> None:
    with page_during_a_training_session(browser) as page:
        p = HomePage(page)
        page.clock.set_system_time(datetime.now(UTC) + timedelta(hours=2, minutes=1))

        with page.expect_request(re.compile(r"/api/")):
            p.return_to_app()


def test_automatic_synchronization_stopped_after_sign_out(browser: Browser) -> None:
    with page_without_service_worker(browser) as page:
        page.clock.install(time=datetime.now(UTC))
        login(page)
        home = HomePage(page)
        home.expect_page()
        home.navbar.expect_synchronization_to_be_finished()
        home.navbar.logout()
        p = LoginPage(page)
        p.expect_page()
        page.wait_for_load_state("networkidle")

        page.clock.set_system_time(datetime.now(UTC) + timedelta(minutes=1, seconds=1))
        with recorded_api_requests(page) as requests:
            p.return_to_app()
            page.wait_for_timeout(1000)

        assert requests == []


def test_automatic_synchronization_repeated_after_a_run_stalled_before_the_connection_returned(
    browser: Browser,
) -> None:
    routine = USER.routines[0]

    with page_without_service_worker(browser) as page:
        login(page)
        p = RoutinesPage(page)
        p.goto()
        p.navbar.expect_synchronization_to_be_finished()

        stalled = True

        def stall_reads(route: Route) -> None:
            # Leave the reads of the run before the restored connection unanswered, so the run
            # runs into its timeout
            if route.request.method != "GET" or not stalled:
                route.continue_()

        page.route("**/api/**", stall_reads)
        p.navbar.refresh_data()
        p.navbar.expect_synchronization_in_progress()

        rename_routine_on_another_device(browser, routine.id, "Renamed elsewhere")
        stalled = False
        p.report_restored_connection()

        # Allow for the request timeout of the frontend plus margin
        p.expect_routine("Renamed elsewhere", timeout=15_000)


def test_automatic_synchronization_repeated_after_a_manual_run_survives_leaving_the_navbar(
    browser: Browser,
) -> None:
    routine = USER.routines[0]

    with page_without_service_worker(browser) as page:
        login(page)
        p = RoutinesPage(page)
        p.goto()
        p.navbar.expect_synchronization_to_be_finished()

        manual_run_reads: dict[str, Route] = {}
        repeated_run_reads: list[Route] = []
        restored = False
        released = False

        def hold_reads(route: Route) -> None:
            # Fail the reads of the manual run once the connection is restored, and hold those of
            # the run started after it until the page without the navbar is shown
            request = route.request
            if request.method != "GET" or released:
                route.continue_()
            elif request.url in manual_run_reads:
                repeated_run_reads.append(route)
            else:
                manual_run_reads[request.url] = route
                if restored:
                    route.abort()

        def is_repeated_run_read(request: Request) -> bool:
            return (
                request.method == "GET"
                and request.url in manual_run_reads
                and manual_run_reads[request.url].request is not request
            )

        page.route("**/api/**", hold_reads)
        p.navbar.refresh_data()
        p.navbar.expect_synchronization_in_progress()

        rename_routine_on_another_device(browser, routine.id, "Renamed elsewhere")
        with page.expect_request(is_repeated_run_read):
            p.report_restored_connection()
            restored = True
            for route in list(manual_run_reads.values()):
                route.abort()

        NotFoundPage(page).open_in_app()
        released = True
        for route in repeated_run_reads:
            route.continue_()
        page.go_back()

        p.expect_routine("Renamed elsewhere")
        p.navbar.expect_synchronization_to_be_finished()


def test_automatic_synchronization_shows_no_loading_view_for_an_empty_collection(
    browser: Browser,
) -> None:
    with page_without_service_worker(browser) as page:
        login_page = LoginPage(page)
        login_page.goto()
        login_page.login(USERNAMES[1])
        p = BodyFatPage(page)
        p.goto()
        p.navbar.expect_synchronization_to_be_finished()
        p.expect_loading_to_be_finished()

        p.observe_loading()
        with page.expect_response(re.compile(r"/api/body_fat")):
            p.navbar.refresh_data()
        p.navbar.expect_synchronization_to_be_finished()

        p.expect_no_loading_observed()


@contextmanager
def page_without_service_worker(browser: Browser) -> Generator[Page, None, None]:
    # Block the service worker so the API requests it would otherwise handle are seen by the page
    context = browser.new_context(service_workers="block")
    try:
        page = context.new_page()
        # Without offline emulation, `navigator.onLine` reflects the host's network interfaces,
        # which is false in a sandbox without one. Toggling the emulation makes it report true. It
        # applies only to pages that exist at the time of the toggle.
        context.set_offline(True)
        context.set_offline(False)
        yield page
    finally:
        context.close()


@contextmanager
def page_during_a_training_session(browser: Browser) -> Generator[Page, None, None]:
    """Show the home page with an ongoing training session, the clock installed."""

    with page_without_service_worker(browser) as page:
        page.clock.install(time=datetime.now(UTC))
        login(page)
        training_sessions = TrainingSessionsPage(page)
        training_sessions.goto()
        training_sessions.add_training_session(USER.routines[-1].name)
        TrainingSessionPage(page, 0).expect_end_training_session_visible()

        home = HomePage(page)
        home.goto()
        home.activity_bar.expect_visible()
        home.navbar.expect_synchronization_to_be_finished()
        yield page


@contextmanager
def recorded_api_requests(page: Page) -> Generator[list[str], None, None]:
    requests: list[str] = []

    def record(request: Request) -> None:
        if "/api/" in request.url:
            requests.append(request.url)

    page.on("request", record)
    try:
        yield requests
    finally:
        page.remove_listener("request", record)


def rename_routine_on_another_device(browser: Browser, routine_id: int, name: str) -> None:
    context = browser.new_context()
    try:
        assert context.request.post(f"{BASE_URL}/api/session", data={"name": USERNAMES[0]}).ok
        assert context.request.patch(
            f"{BASE_URL}/api/routines/{routine_id}", data={"name": name}
        ).ok
    finally:
        context.close()


@contextmanager
def failed_exercise_add(browser: Browser) -> Generator[ExercisesPage, None, None]:
    # Block the service worker so `page.route` can intercept the API request it would
    # otherwise handle out of the page's reach
    context = browser.new_context(service_workers="block")
    try:
        page = context.new_page()
        login(page)
        p = ExercisesPage(page)
        p.goto()

        # Fail only the create request so the add dialog raises a notification and stays open
        page.route(
            "**/api/exercises",
            lambda route: route.abort() if route.request.method == "POST" else route.continue_(),
        )

        p.fab().click()
        p.dialog.wait_until_open()
        p.dialog.set_name("Unsaved exercise")
        p.dialog.click_save()

        p.dialog.wait_until_open()
        yield p
    finally:
        context.close()


RECENT_SESSIONS = 3
NEW_VERSION = "99.0.0"
APP_SCRIPT = "valens-web-app-dioxus.js"
# The URLs of the generated assets carry the version as a query. Unlike a glob, a regular expression
# matches it independently of the Playwright version.
APP_SCRIPT_URL = re.compile(r"/valens-web-app-dioxus\.js(\?|$)")
WASM_MODULE_URL = re.compile(r"/valens-web-app-dioxus_bg\.wasm(\?|$)")

CACHED_FILES = [
    "",
    "Roboto-Bold.woff",
    "Roboto-BoldItalic.woff",
    "Roboto-Italic.woff",
    "Roboto-Regular.woff",
    "fa-solid-900.woff2",
    "android-chrome-192x192.png",
    "android-chrome-512x512.png",
    "apple-touch-icon.png",
    "favicon-16x16.png",
    "favicon-32x32.png",
    "main.css",
    "manifest.json",
    APP_SCRIPT,
    "valens-web-app-dioxus_bg.wasm",
]


def server_version(page: Page, base_url: str = BASE_URL) -> str:
    return str(page.request.get(f"{base_url}/api/version").json())


def caches(page: Page, base_url: str = BASE_URL) -> dict[str, list[str]]:
    """Return the cached files per cache of the app."""

    client = page.context.new_cdp_session(page)
    return {
        cache["cacheName"]: [
            entry["requestURL"].split("/")[-1].split("?")[0]
            for entry in client.send(
                "CacheStorage.requestEntries",
                {"cacheId": cache["cacheId"]},
            )["cacheDataEntries"]
        ]
        for cache in client.send("CacheStorage.requestCacheNames", {"securityOrigin": base_url})[
            "caches"
        ]
    }


def activate_service_worker(page: Page, base_url: str = BASE_URL) -> None:
    page.goto(base_url)
    page.wait_for_function("() => navigator.serviceWorker.ready.then(() => true)")
    page.reload()
    page.wait_for_function("() => navigator.serviceWorker.controller !== null")


@pytest.mark.chromium_only
def test_cache(page: Page) -> None:
    version = server_version(page)

    activate_service_worker(page)

    assert caches(page) == {f"valens-{version}": CACHED_FILES}


# The offline emulation of WebKit does not cover the service worker, so the navigation fails
# before the service worker can serve the app shell.
@pytest.mark.webkit_incompatible
def test_offline_reload(page: Page) -> None:
    activate_service_worker(page)
    login(page)

    p = RoutinesPage(page)
    p.goto()

    page.context.set_offline(True)
    try:
        page.reload()
        p.expect_page()
    finally:
        page.context.set_offline(False)


def test_stalled_start(page: Page) -> None:
    p = LoginPage(page)

    stalled = True

    # An unanswered request is continued on `unroute`, so it is left pending until the reload
    # replaces the document. It keeps the load event from firing.
    def stall(route: Route) -> None:
        if not stalled:
            route.continue_()

    page.route(APP_SCRIPT_URL, stall)
    page.goto(BASE_URL, wait_until="commit")
    p.expect_splash_screen()
    p.expect_splash_reload_button()

    stalled = False
    p.reload_from_splash_screen()
    p.expect_page()


def test_failed_start(browser: Browser) -> None:
    # Block the service worker so that `page.route` sees the request for the app script
    context = browser.new_context(service_workers="block")
    try:
        page = context.new_page()
        login(page)
        p = HomePage(page)
        p.expect_page()
        p.expect_loading_to_be_finished()
        databases = page.evaluate(
            "async () => (await indexedDB.databases()).map((database) => database.name)"
        )
        assert databases
        page.evaluate("() => caches.open('broken')")
        url = page.url
        page.close()

        # WebKit serves the app script of a reloaded page from its memory cache, bypassing
        # `page.route`, so the app is started in a new page
        page = context.new_page()
        p = HomePage(page)
        page.route(APP_SCRIPT_URL, lambda route: route.abort())
        try:
            page.goto(url)
            p.expect_splash_failure(re.compile(rf"^failed to load {BASE_URL}/{APP_SCRIPT}\?v="))
            p.show_splash_details()
            p.expect_splash_details("not instantiated")
            p.expect_splash_details(f"failed to load {BASE_URL}/{APP_SCRIPT}")
        finally:
            page.unroute(APP_SCRIPT_URL)

        with page.expect_event("load"):
            p.reset_from_splash_screen()
        p.expect_page()
        p.expect_no_splash_screen()
        p.expect_loading_to_be_finished()

        assert page.evaluate("() => caches.keys()") == []
        assert (
            page.evaluate(
                "async () => (await indexedDB.databases()).map((database) => database.name)"
            )
            == databases
        )
    finally:
        context.close()


def test_failed_start_without_webassembly(page: Page) -> None:
    p = LoginPage(page)
    page.add_init_script("delete globalThis.WebAssembly")

    page.goto(BASE_URL)
    p.expect_splash_failure(re.compile(r"^ReferenceError: .*WebAssembly"))
    p.show_splash_details()
    p.expect_splash_details("not instantiated")


@pytest.fixture
def replaceable_frontend(backend_server: Path) -> Generator[Path, None, None]:
    """Serve a copy of the frontend files that can be replaced while the server is running."""

    package = run(
        [
            f"{VALENS.removesuffix('valens')}python",
            "-c",
            "import valens; print(valens.__path__[0])",
        ],
        check=True,
        stdout=PIPE,
    ).stdout.decode("utf-8")

    with TemporaryDirectory() as tmp_dir:
        copytree(package.strip(), Path(tmp_dir) / "valens")
        with run_server(
            f"{VALENS} run --port {UPDATE_PORT}",
            {**os.environ, "VALENS_CONFIG": str(backend_server), "PYTHONPATH": tmp_dir},
        ):
            yield Path(tmp_dir) / "valens" / "static" / "generated"


def deploy_release(frontend: Path, version: str) -> None:
    """Deploy a new release by replacing the version in the files naming it."""

    for name in ["index.html", "sw.js", APP_SCRIPT]:
        file = frontend / name
        content = file.read_text().replace(version, NEW_VERSION)
        file.write_text(content)
        (frontend / f"{name}.br").write_bytes(brotli.compress(content.encode()))


def loaded_app_scripts(page: Page) -> list[str]:
    return [
        url
        for url in page.evaluate(
            "() => performance.getEntriesByType('resource').map((entry) => entry.name)"
        )
        if APP_SCRIPT_URL.search(url)
    ]


@pytest.mark.chromium_only
def test_update(browser: Browser, replaceable_frontend: Path) -> None:
    context = browser.new_context()
    try:
        page = context.new_page()
        version = server_version(page, UPDATE_BASE_URL)

        activate_service_worker(page, UPDATE_BASE_URL)
        login(page, UPDATE_BASE_URL)
        assert caches(page, UPDATE_BASE_URL) == {f"valens-{version}": CACHED_FILES}

        deploy_release(replaceable_frontend, version)
        (replaceable_frontend / "version").write_text(NEW_VERSION)
        page.reload()

        # The app shell of the installed version is kept until the update is applied
        assert set(loaded_app_scripts(page)) == {f"{UPDATE_BASE_URL}/{APP_SCRIPT}?v={version}"}

        update_dialog = UpdateDialog(page)
        update_dialog.wait_until_open()
        with page.expect_event("load"):
            update_dialog.update()

        # The dialog is shown again, as the frontend files of the new release are identical
        update_dialog.wait_until_open()
        update_dialog.defer()

        p = HomePage(page)
        p.expect_page()
        p.expect_loading_to_be_finished()

        assert caches(page, UPDATE_BASE_URL) == {f"valens-{NEW_VERSION}": CACHED_FILES}
    finally:
        context.close()


@pytest.mark.chromium_only
def test_update_during_deploy(browser: Browser, replaceable_frontend: Path) -> None:
    context = browser.new_context()
    try:
        page = context.new_page()
        version = server_version(page, UPDATE_BASE_URL)

        activate_service_worker(page, UPDATE_BASE_URL)
        login(page, UPDATE_BASE_URL)

        # The files are marked with the previous version, as if they were served before the
        # deploy has completed
        deploy_release(replaceable_frontend, version)
        context.route("**/api/version", lambda route: route.fulfill(json=NEW_VERSION))
        page.reload()

        update_dialog = UpdateDialog(page)
        update_dialog.wait_until_open()
        update_dialog.update()

        p = HomePage(page)
        p.notification.expect_warning()
        p.notification.expect_reason("Failed to install the new version of the service worker")
        p.notification.expect_action("Update app")
        update_dialog.wait_until_open()
        assert caches(page, UPDATE_BASE_URL) == {f"valens-{version}": CACHED_FILES}

        (replaceable_frontend / "version").write_text(NEW_VERSION)
        with page.expect_event("load"):
            update_dialog.update()

        update_dialog.wait_until_open()
        update_dialog.defer()
        p.expect_page()
        p.expect_loading_to_be_finished()

        assert caches(page, UPDATE_BASE_URL) == {f"valens-{NEW_VERSION}": CACHED_FILES}
    finally:
        context.close()
