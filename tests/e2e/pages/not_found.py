from __future__ import annotations

from playwright.sync_api import expect

from .base import BasePage


class NotFoundPage(BasePage):
    @property
    def path(self) -> str:
        return "/unknown"

    def expect_page(self) -> None:
        expect(self.page.get_by_test_id("not-found")).to_be_visible()

    def open_in_app(self) -> None:
        """Navigate to the page through the router, keeping the app loaded."""
        self.page.evaluate(
            """path => {
                history.pushState(null, "", path);
                dispatchEvent(new PopStateEvent("popstate"));
            }""",
            self.path,
        )
        self.expect_page()
