from __future__ import annotations

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gtk

from .pages.main_page import MainPage
from .pages.workout_detail_page import WorkoutDetailPage
from .pages.workout_run_page import WorkoutRunPage


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app)
        self.set_title("Workouts")
        self.set_default_size(980, 720)
        self.set_size_request(360, 320)

        self._nav = Adw.NavigationView()
        self.set_content(self._nav)

        self._main_page = MainPage(app)
        self._main_page.connect("workout-activated", self._on_workout_activated)
        self._nav.push(self._main_page)
        self._nav.connect("popped", self._on_nav_popped)

        narrow = Adw.Breakpoint.new(
            Adw.BreakpointCondition.parse("max-width: 550sp")
        )
        narrow.connect("apply", lambda _b: self._main_page.set_narrow(True))
        narrow.connect("unapply", lambda _b: self._main_page.set_narrow(False))
        self.add_breakpoint(narrow)

        self._allow_close = False
        self.connect("close-request", self._on_close_request)

    @property
    def db(self):
        return self.get_application().db

    def _on_workout_activated(self, _page: MainPage, workout_id: int) -> None:
        detail = WorkoutDetailPage(self.get_application(), workout_id)
        detail.connect("begin-workout", self._on_begin_workout)
        self._nav.push(detail)

    def _on_begin_workout(self, page: WorkoutDetailPage, workout_id: int) -> None:
        plan = page.plan or self.db.get_workout_plan(workout_id)
        if plan is None:
            return
        session_id = self.db.start_session(workout_id)
        run = WorkoutRunPage(
            db=self.db,
            plan=plan,
            session_id=session_id,
            prefs=self.get_application().prefs,
        )
        run.connect("finished", self._on_run_finished)
        self._nav.push(run)

    def _on_nav_popped(self, _nav: Adw.NavigationView, page) -> None:
        if isinstance(page, WorkoutDetailPage):
            self._main_page.refresh()

    def _on_run_finished(self, _page: WorkoutRunPage) -> None:
        self._nav.pop_to_page(self._main_page)

    def _on_close_request(self, _win: Adw.ApplicationWindow) -> bool:
        run = self._nav.get_visible_page()
        if (
            self._allow_close
            or not isinstance(run, WorkoutRunPage)
            or not run.is_in_progress()
        ):
            return False

        dialog = Adw.AlertDialog()
        dialog.set_heading("Quit During Workout?")
        dialog.set_body(
            "The sets you've logged so far will be saved to your history."
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("quit", "Save and Quit")
        dialog.set_response_appearance("quit", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(_d: Adw.AlertDialog, response: str) -> None:
            if response != "quit":
                return
            run.save_and_stop()
            self._allow_close = True
            self.close()

        dialog.connect("response", on_response)
        dialog.present(self)
        return True
