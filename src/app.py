from __future__ import annotations

import sys

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gio, GLib

from .db import DatabaseOpenError, open_default_db
from .prefs import Preferences
from .window import MainWindow


APP_ID = "io.github.AronCalvert.Workouts"


class WorkoutApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS
        )
        self._db = None
        self._prefs: Preferences | None = None

    @property
    def prefs(self) -> Preferences:
        if self._prefs is None:
            self._prefs = Preferences()
        return self._prefs

    @property
    def db(self):
        if self._db is None:
            self._db = open_default_db(APP_ID)
        return self._db

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", self._on_quit)
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Control>q"])

    def _on_quit(self, *_args) -> None:
        # Close windows so they can confirm before quitting.
        windows = self.get_windows()
        if not windows:
            self.quit()
        for win in windows:
            win.close()

    def do_activate(self) -> None:
        win = self.props.active_window
        if win is None:
            try:
                self.db
            except DatabaseOpenError as exc:
                win = self._build_db_error_window(exc)
            else:
                win = MainWindow(self)
        win.present()

    def _build_db_error_window(self, exc: DatabaseOpenError) -> Adw.ApplicationWindow:
        print(exc, file=sys.stderr)
        status = Adw.StatusPage(
            icon_name="dialog-error-symbolic",
            title="Can\u2019t Open Your Workout Data",
            # The description is Pango markup, so escape the path and error text.
            description=GLib.markup_escape_text(
                f"The database at {exc.path} could not be opened.\n\n{exc.cause}"
            ),
        )
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        toolbar.set_content(status)
        win = Adw.ApplicationWindow(application=self, title="Workouts")
        win.set_default_size(600, 400)
        win.set_content(toolbar)
        return win

    def do_shutdown(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None
        Adw.Application.do_shutdown(self)


def main(argv: list[str] | None = None) -> int:
    Adw.init()
    app = WorkoutApp()
    return app.run(argv if argv is not None else sys.argv)
