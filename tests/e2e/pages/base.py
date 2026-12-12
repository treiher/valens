from __future__ import annotations

import re
from abc import abstractmethod
from typing import TYPE_CHECKING

from playwright.sync_api import expect

from tests.e2e.const import BASE_URL

if TYPE_CHECKING:
    from re import Pattern

    from playwright.sync_api import Locator, Page


def wait_until_idle(page: Page) -> None:
    page.get_by_test_id("loading").wait_for(state="detached")
    page.locator(".is-loading").wait_for(state="detached")


def phase_bar_fills(root: Page | Locator) -> list[float]:
    """Return the width of the filled part of each phase, in pixels."""
    return [
        box["width"] if (box := fill.bounding_box()) else 0.0
        for fill in root.get_by_test_id("phase-bar-fill").all()
    ]


class BasePage:
    def __init__(self, page: Page, base_url: str | None = None) -> None:
        self.page = page
        self.base_url = BASE_URL if base_url is None else base_url

        self.navbar = Navbar(page)
        self.dialog = Dialog(page)
        self.text_dialog = TextDialog(page)
        self.import_dialog = ImportDialog(page)
        self.unsaved_changes_dialog = UnsavedChangesDialog(page)
        self.table = Table(page)
        self.activity_bar = ActivityBar(page)
        self.notification = Notification(page)
        self.drag_ghost = DragGhost(page)

    @property
    @abstractmethod
    def path(self) -> str:
        raise NotImplementedError

    @abstractmethod
    def expect_page(self) -> None:
        raise NotImplementedError

    def goto(self, *, expect_page: bool = True) -> None:
        self.page.goto(f"{self.base_url}{self.path}")
        if expect_page:
            self.wait_until_started()
            self.expect_page()

    def reload(self) -> None:
        self.page.reload()
        self.wait_until_started()

    def wait_until_started(self) -> None:
        """Wait until the app has started and loaded its data."""
        # The loading and synchronization indicators only exist once the app has started, so their
        # absence alone passes immediately. The splash screen is part of the initial document and is
        # removed by the app, which makes its removal the signal that the app has started.
        self.expect_no_splash_screen()
        self.expect_loading_to_be_finished()
        self.navbar.expect_synchronization_to_be_finished()

    def wait_until_idle(self) -> None:
        wait_until_idle(self.page)

    def return_to_app(self) -> None:
        """Signal the return of the visible app to the foreground, as switching back to it does."""
        self.page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")

    def report_restored_connection(self) -> None:
        self.page.evaluate("() => window.dispatchEvent(new Event('online'))")

    def observe_loading(self) -> None:
        """Record whether a loading view is shown from now on."""
        self.page.evaluate(
            """() => {
                const loading = "[data-testid=loading], [data-testid=loading-page]";
                window.loadingObserved = false;
                new MutationObserver(() => {
                    if (document.querySelector(loading)) {
                        window.loadingObserved = true;
                    }
                }).observe(document.body, { childList: true, subtree: true });
            }"""
        )

    def expect_no_loading_observed(self) -> None:
        assert self.page.evaluate("() => window.loadingObserved") is False

    def select_tab(self, tab: str) -> None:
        """Select the tab of the page named `tab` in lowercase."""
        self.page.get_by_test_id(f"tab-{tab}").click()
        self.expect_tab(tab)

    def expect_tab(self, tab: str) -> None:
        expect(self.page.get_by_test_id(f"tab-{tab}")).to_have_attribute("data-selected", "true")

    def personal_record(self) -> Locator:
        return self.page.get_by_test_id("personal-record")

    def recent_personal_record(self) -> Locator:
        return self.page.get_by_test_id("recent-personal-record")

    def expect_chart_label(self, label: str) -> None:
        expect(self.page.get_by_text(label, exact=True).first).to_be_visible()

    @property
    def horizontal_overflow(self) -> int:
        """Number of pixels by which the page is wider than the viewport."""
        return int(
            self.page.evaluate(
                "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
            )
        )

    def expect_no_horizontal_overflow(self) -> None:
        """Wait until the page is not wider than the viewport."""
        # The web font is loaded lazily and changes the width of the layout.
        self.page.evaluate("async () => { await document.fonts.ready; }")
        self.page.wait_for_function(
            "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )

    def delete_item(self, index: int) -> None:
        if self.page.get_by_test_id("item-delete").nth(index).is_visible(timeout=1000):
            self.page.get_by_test_id("item-delete").nth(index).click()
        else:
            self.open_item_options(index)
            self.page.get_by_test_id("options-delete").click()
        self.wait_until_idle()

    def edit_item(self, index: int) -> None:
        self.open_item_options(index)
        self.page.get_by_test_id("options-edit").click()
        self.wait_until_idle()

    def rename_item(self, index: int) -> None:
        self.open_item_options(index)
        self.page.get_by_test_id("options-rename").click()
        self.wait_until_idle()

    def copy_item(self, index: int) -> None:
        self.open_item_options(index)
        self.page.get_by_test_id("options-copy").click()
        self.wait_until_idle()

    def start_training_session_of_item(self, index: int) -> None:
        self.open_item_options(index)
        self.page.get_by_test_id("options-start-training-session").click()

    @property
    def page_title(self) -> Locator:
        return self.page.get_by_test_id("page-title")

    def fab(self) -> Locator:
        return self.page.get_by_test_id("fab")

    def fab_has_icon(self, icon: str) -> bool:
        return self.fab().get_by_test_id(f"icon-{icon}").is_visible()

    def expect_loading_to_be_finished(self) -> None:
        expect(self.page.get_by_test_id("loading")).to_have_count(0)
        expect(self.page.locator(".is-loading")).to_have_count(0)

    def expect_splash_screen(self) -> None:
        expect(self.page.get_by_test_id("splash")).to_be_visible()

    def expect_no_splash_screen(self) -> None:
        expect(self.page.get_by_test_id("splash")).to_have_count(0)

    def expect_splash_reload_button(self) -> None:
        expect(self.page.get_by_test_id("splash-reload")).to_be_visible(timeout=35000)

    def reload_from_splash_screen(self) -> None:
        self.page.get_by_test_id("splash-reload").click()

    def expect_splash_failure(self, message: str | Pattern[str]) -> None:
        expect(self.page.get_by_test_id("splash-failure")).to_have_text(message)

    def reset_from_splash_screen(self) -> None:
        self.page.get_by_test_id("splash-reset").click()

    def show_splash_details(self) -> None:
        self.page.get_by_test_id("splash-details-toggle").click()

    def expect_splash_details(self, text: str | Pattern[str]) -> None:
        expect(self.page.get_by_test_id("splash-details")).to_contain_text(text)

    def expect_dark_theme(self) -> None:
        expect(self.page.locator("html")).to_have_attribute("data-theme", "dark")

    def expect_no_theme(self) -> None:
        expect(self.page.locator("html")).not_to_have_attribute("data-theme", "dark")

    def expect_fab(self, icon: str) -> None:
        expect(self.fab().get_by_test_id(f"icon-{icon}")).to_be_visible()

    def open_item_options(self, index: int) -> None:
        self.page.get_by_test_id("item-options").nth(index).click()
        self.page.get_by_test_id("options-menu").wait_for(state="visible")

    def close_options_menu_with_escape(self) -> None:
        self.page.keyboard.press("Escape")
        self.page.get_by_test_id("options-menu").wait_for(state="hidden")


class PageElement:
    def __init__(self, page: Page) -> None:
        self.page = page


class Dialog(PageElement):
    @property
    def root(self) -> Locator:
        return self.page.get_by_test_id("dialog")

    def wait_until_open(self) -> None:
        self.root.wait_for(state="visible")

    def wait_until_closed(self) -> None:
        self.root.wait_for(state="hidden")

    @property
    def name_error(self) -> Locator:
        return self.page.get_by_test_id("dialog-name-error")

    def set_name(self, name: str) -> None:
        self.page.get_by_test_id("dialog-name").first.fill(name)

    def cancel(self) -> None:
        self.root.get_by_test_id("dialog-cancel").click()
        self.wait_until_closed()

    def save(self) -> None:
        self.click_save()
        self.wait_until_closed()

    def click_save(self) -> None:
        self.root.get_by_test_id("dialog-save").click()

    def save_with_enter(self) -> None:
        self.press_enter_in_name()
        self.wait_until_closed()

    def press_enter_in_name(self) -> None:
        self.page.get_by_test_id("dialog-name").first.press("Enter")

    def delete(self) -> None:
        self.click_delete()
        self.wait_until_closed()

    def click_delete(self) -> None:
        self.root.get_by_test_id("dialog-delete").click()

    def no(self) -> None:
        self.root.get_by_test_id("dialog-no").click()
        self.wait_until_closed()

    def close(self) -> None:
        self.page.get_by_test_id("dialog-close").click()
        self.wait_until_closed()

    def close_with_escape(self) -> None:
        self.page.keyboard.press("Escape")
        self.wait_until_closed()


class TextDialog(Dialog):
    @property
    def text(self) -> str:
        return self.root.get_by_test_id("show-text-content").inner_text().strip()

    def copy(self) -> None:
        self.root.get_by_test_id("show-text-copy").click()

    def expect_copied(self) -> None:
        expect(
            self.root.get_by_test_id("show-text-copy").get_by_test_id("icon-check")
        ).to_be_visible()


class ImportDialog(Dialog):
    def set_text(self, text: str) -> None:
        self.root.get_by_test_id("import-text").fill(text)

    def expect_text(self, text: str) -> None:
        expect(self.root.get_by_test_id("import-text")).to_have_value(text)

    def read_text(self) -> None:
        self.click_save()

    def go_back(self) -> None:
        self.root.get_by_test_id("dialog-back").click()

    def expect_errors(self, errors: list[str]) -> None:
        expect(self.root.get_by_test_id("import-error")).to_have_text(errors)

    def expect_routines(self, names: list[str]) -> None:
        expect(self.root.get_by_test_id("import-routine-name")).to_have_text(names)

    def create_copy(self, index: int) -> None:
        self.root.get_by_test_id("import-routine-choice").nth(index).get_by_text(
            "Create copy"
        ).click()

    def expect_copy_name(self, index: int, name: str) -> None:
        expect(self.root.get_by_test_id("import-copy-name").nth(index)).to_have_value(name)

    def expect_added_lines(self, index: int, lines: list[str]) -> None:
        changes = self.root.get_by_test_id("import-routine-changes").nth(index)
        changes.locator("summary").click()
        expect(changes.get_by_test_id("import-added-line")).to_contain_text(lines)

    def choose_catalog_exercise(self, index: int, name: str) -> None:
        self.root.get_by_test_id("import-exercise-change").nth(index).click()
        picker = self.page.get_by_test_id("dialog").nth(1)
        picker.get_by_test_id("search").fill(name)
        picker.get_by_test_id("catalog-item").filter(
            has_text=re.compile(f"^{re.escape(name)}$")
        ).click()
        expect(picker).to_have_count(0)

    def expect_exercise_choices(self, choices: list[str]) -> None:
        expect(self.root.get_by_test_id("import-exercise-choice")).to_have_text(choices)

    def expect_unknown_exercises(self, count: int) -> None:
        expect(self.root.get_by_test_id("import-exercise")).to_have_count(count)

    def expect_slots(self, names: list[str]) -> None:
        expect(self.root.get_by_test_id("import-slot")).to_have_text(names)


class UnsavedChangesDialog(Dialog):
    """Warning shown when leaving a page with unsaved changes."""

    def stay(self) -> None:
        self.root.get_by_test_id("dialog-stay").click()
        self.wait_until_closed()

    def leave(self) -> None:
        self.root.get_by_test_id("dialog-leave").click()
        self.wait_until_closed()

    def expect_closed(self) -> None:
        expect(self.root).to_have_count(0)


class NestedDialog(Dialog):
    """Dialog stacked on top of another dialog."""

    @property
    def root(self) -> Locator:
        return self.page.get_by_test_id("dialog").nth(1)


class DragGhost(PageElement):
    @property
    def root(self) -> Locator:
        return self.page.get_by_test_id("drag-ghost")

    def expect_text(self, text: str) -> None:
        expect(self.root).to_have_text(text)

    def expect_contains_text(self, text: str) -> None:
        expect(self.root).to_contain_text(text)

    def expect_width_of(self, element: Locator) -> None:
        ghost_box = self.root.bounding_box()
        element_box = element.bounding_box()
        assert ghost_box
        assert element_box
        assert ghost_box["width"] == element_box["width"], (ghost_box, element_box)


class ActivityBar(PageElement):
    @property
    def root(self) -> Locator:
        return self.page.get_by_test_id("activity-bar")

    def expect_visible(self) -> None:
        expect(self.root).to_be_visible()

    def expect_hidden(self) -> None:
        expect(self.root).to_be_hidden()

    def resume(self) -> None:
        self.root.click()


class Notification(PageElement):
    @property
    def root(self) -> Locator:
        return self.page.get_by_test_id("notification")

    @property
    def progress(self) -> Locator:
        return self.root.get_by_test_id("notification-progress")

    @property
    def count(self) -> Locator:
        return self.root.get_by_test_id("notification-count")

    @property
    def reason(self) -> Locator:
        return self.root.get_by_test_id("notification-reason")

    @property
    def action(self) -> Locator:
        return self.root.get_by_test_id("notification-action")

    def expect_visible(self) -> None:
        expect(self.root).to_be_visible()

    def expect_hidden(self) -> None:
        expect(self.root).to_be_hidden()

    def expect_reason(self, reason: str, timeout: float | None = None) -> None:
        expect(self.reason).to_have_text(reason, timeout=timeout)

    def expect_action(self, action: str) -> None:
        expect(self.action).to_have_text(action)

    def expect_warning(self) -> None:
        expect(self.root).to_have_attribute("data-severity", "warning")

    def expect_error(self) -> None:
        expect(self.root).to_have_attribute("data-severity", "error")

    def expect_stacked(self, hidden: int) -> None:
        expect(self.count).to_have_text(f"+{hidden}")

    def expect_not_stacked(self) -> None:
        expect(self.count).to_have_count(0)

    def expect_auto_dismissed(self, timeout: float = 12_000) -> None:
        # Allow for the longest per-severity timeout plus margin
        expect(self.root).to_be_hidden(timeout=timeout)

    def expect_paused_while_hovered(self) -> None:
        self.root.hover()
        play_state = self.progress.evaluate(
            "el => getComputedStyle(el).animationPlayState",
        )
        assert play_state == "paused", play_state

    def dismiss(self) -> None:
        self.root.get_by_test_id("notification-close").click()
        self.expect_hidden()


class Navbar(PageElement):
    def go_back(self) -> None:
        self.page.get_by_test_id("navbar-back").click()

    def follow_title_link(self) -> None:
        self.page.get_by_test_id("page-title-link").click()

    def scroll_title_to_end(self) -> None:
        self.page.get_by_test_id("page-title").evaluate("e => e.scrollLeft = e.scrollWidth")

    def expect_title_clipped(self, *, start: bool, end: bool) -> None:
        title = self.page.get_by_test_id("page-title")
        expect(title).to_have_attribute("data-clipped-start", str(start).lower())
        expect(title).to_have_attribute("data-clipped-end", str(end).lower())

    def logout(self) -> None:
        self._open_menu()
        self.page.get_by_test_id("navbar-logout").click()

    def open_profile(self) -> None:
        self._open_menu()
        self.page.get_by_test_id("navbar-profile").click()

    def open_settings(self) -> None:
        self._open_menu()
        self.page.get_by_test_id("navbar-settings").click()

    def open_administration(self) -> None:
        self._open_menu()
        self.page.get_by_test_id("navbar-administration").click()

    def open_about(self) -> None:
        self._open_menu()
        self.page.get_by_test_id("navbar-about").click()

    def expect_no_administration(self) -> None:
        self._open_menu()
        expect(self.page.get_by_test_id("navbar-administration")).to_have_count(0)

    def refresh_data(self) -> None:
        self._open_menu()
        self.page.get_by_test_id("navbar-refresh").click()

    def open_metronome_timer_stopwatch(self) -> None:
        self._open_menu()
        self.page.get_by_test_id("navbar-metronome-timer-stopwatch").click()

    def open_1rm_calculator(self) -> None:
        self._open_menu()
        self.page.get_by_test_id("navbar-1rm-calculator").click()

    def open_drop_set_calculator(self) -> None:
        self._open_menu()
        self.page.get_by_test_id("navbar-drop-set-calculator").click()

    def _open_menu(self) -> None:
        self.page.get_by_test_id("navbar-menu").click()

    def expect_synchronization_in_progress(self) -> None:
        expect(self.page.get_by_test_id("navbar-sync-indicator")).to_be_visible()

    def expect_synchronization_to_be_finished(self) -> None:
        expect(self.page.get_by_test_id("navbar-sync-indicator")).to_have_count(0)


class BaseDialog(PageElement):
    """Dialog opened from the navbar menu."""

    def __init__(self, page: Page) -> None:
        super().__init__(page)
        self.navbar = Navbar(page)
        self.dialog = Dialog(page)
        self.unsaved_changes_dialog = UnsavedChangesDialog(page)
        self.notification = Notification(page)

    @abstractmethod
    def open(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        self.page.get_by_test_id("dialog-close").first.click()
        self.page.get_by_test_id("dialog").first.wait_for(state="hidden")

    def close_with_escape(self) -> None:
        self.page.keyboard.press("Escape")
        self.page.get_by_test_id("dialog").first.wait_for(state="hidden")

    def wait_until_idle(self) -> None:
        wait_until_idle(self.page)

    def expect_server_unreachable(self) -> None:
        expect(self.page.get_by_test_id("server-unreachable")).to_be_visible()


class Table(PageElement):
    def root(self, table_idx: int) -> Locator:
        return self.page.get_by_test_id("table").nth(table_idx - 1)

    def get_value(self, table_idx: int, row: int, col: int) -> str:
        return (
            self.root(table_idx)
            .locator("tbody tr")
            .nth(row - 1)
            .locator("td")
            .nth(col - 1)
            .inner_text()
            .strip()
        )

    def get_headers(self, table_idx: int = 1) -> dict[str, int]:
        headers = self.root(table_idx).locator("thead th").all()
        return {th.inner_text().strip(): idx for idx, th in enumerate(headers, start=1)}

    def get_column(self, header: str, table_idx: int = 1) -> list[str]:
        index = self.get_headers(table_idx)[header]
        return [row[index - 1] for row in self.get_body(table_idx)]

    def get_body(self, table_idx: int = 1) -> list[list[str]]:
        # A re-render between reading the rows and reading their cells would yield rows without
        # cells, so both are read in a single evaluation.
        return self.root(table_idx).evaluate(
            """table => [...table.querySelectorAll("tbody tr")].map(
                row => [...row.querySelectorAll("td")].map(cell => cell.innerText.trim())
            )"""
        )

    def expect_rows(self, table_idx: int, count: int) -> None:
        expect(self.root(table_idx).locator("tbody tr")).to_have_count(count)

    def expect_value(self, table_idx: int, row: int, col: int, text: str) -> None:
        expect(
            self.root(table_idx).locator("tbody tr").nth(row - 1).locator("td").nth(col - 1)
        ).to_contain_text(text)
