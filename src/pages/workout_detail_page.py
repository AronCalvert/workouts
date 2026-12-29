from __future__ import annotations

from dataclasses import dataclass, field

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from ..models import SetPlan

_css_registered = False
from ..ui_utils import (
    clear_container,
    create_boxed_listbox,
    create_header_button,
    present_dialog,
    set_accessible_label,
    set_margins,
    style_header_icon_button,
)


def _read_set_configs(
    f: "_ExerciseForm", prefs: object
) -> tuple[str, list[tuple[int | None, float | None]]]:
    """Extract exercise type and set configs from a filled exercise form."""
    typ = "reps" if f.type_dd.get_selected() == 0 else "timed"
    if typ == "reps":
        configs: list[tuple[int | None, float | None]] = [
            (
                int(r_adj.get_value()),
                prefs.display_to_kg(float(w_adj.get_value()))  # type: ignore[union-attr]
                if float(w_adj.get_value()) > 0
                else None,
            )
            for r_adj, w_adj in f.set_adjs
        ]
    else:
        configs = [(None, None)] * int(f.sets_adj.get_value())
    return typ, configs


@dataclass
class _ExerciseForm:
    form: Gtk.Box
    name_row: Adw.EntryRow
    type_dd: Gtk.DropDown
    rest_adj: Gtk.Adjustment
    sets_adj: Gtk.Adjustment
    dur_adj: Gtk.Adjustment
    set_adjs: list[tuple[Gtk.Adjustment, Gtk.Adjustment]] = field(default_factory=list)


class WorkoutDetailPage(Adw.NavigationPage):
    __gtype_name__ = "GnomeWorkoutsWorkoutDetailPage"

    __gsignals__ = {
        "begin-workout": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    def __init__(self, app: Adw.Application, workout_id: int) -> None:
        super().__init__(title="Workout")
        self._app = app
        self._workout_id = workout_id

        header = Adw.HeaderBar()

        add_btn = create_header_button(
            "list-add-symbolic",
            tooltip="Add an exercise to this workout",
            accessible_name="Add Exercise",
        )
        add_btn.connect("clicked", self._on_add_exercise_clicked)
        header.pack_start(add_btn)

        self._body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        set_margins(self._body, all=18)

        clamp = Adw.Clamp(maximum_size=760, tightening_threshold=760)
        clamp.set_hexpand(True)
        clamp.set_vexpand(True)
        clamp.set_child(self._body)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        # Use an explicit viewport so reloads can control scrolling to the focus.
        self._viewport = Gtk.Viewport()
        self._viewport.set_scroll_to_focus(True)
        self._viewport.set_child(clamp)
        scroll.set_child(self._viewport)

        self._empty_page = Adw.StatusPage(
            title="No Exercises Yet",
            description="Add your first exercise using the \u201c+\u201d button above.",
            icon_name="view-list-symbolic",
        )

        self._exercises_stack = Gtk.Stack()
        self._exercises_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._exercises_stack.set_vexpand(True)
        self._exercises_stack.add_named(scroll, "list")
        self._exercises_stack.add_named(self._empty_page, "empty")

        self._toast_overlay = Adw.ToastOverlay()
        self._toast_overlay.set_child(self._exercises_stack)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(header)
        toolbar.set_content(self._toast_overlay)
        self.set_child(toolbar)
        self._plan = None
        self._rows: dict[int, Adw.ActionRow] = {}
        self._pending_focus_id: int | None = None
        GLib.idle_add(self._reload)

        global _css_registered
        if not _css_registered:
            _css_registered = True
            _css = Gtk.CssProvider()
            _css.load_from_string("""
                .superset-marker {
                    background-color: @accent_color;
                    border-radius: 2px;
                    min-width: 4px;
                    margin-top: 6px;
                    margin-bottom: 6px;
                }
            """)
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(),
                _css,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

    @property
    def _db(self):
        return self._app.db

    @property
    def plan(self):
        return self._plan

    def _show_error(self, message: str) -> None:
        self._toast_overlay.add_toast(Adw.Toast(title=message))

    def _reload(self, focus_id: int | None = None) -> None:
        """Rebuild the list, keeping the scroll position and keyboard focus.

        Pass focus_id to focus that exercise and scroll it into view.
        """
        focus_index = self._focused_row_index()
        # Focus moves when the old rows go away; don't let that scroll the list.
        self._viewport.set_scroll_to_focus(False)
        self._rebuild()

        row = self._rows.get(focus_id) if focus_id is not None else None
        reveal = row is not None
        if row is None and focus_index is not None and self._rows:
            rows = list(self._rows.values())
            row = rows[min(focus_index, len(rows) - 1)]
        if row is not None:
            row.grab_focus()
        self._finish_reload_after_layout(row if reveal else None)

    def _focused_row_index(self) -> int | None:
        root = self.get_root()
        focus = root.get_focus() if root is not None else None
        if focus is None:
            return None
        for i, row in enumerate(self._rows.values()):
            if focus is row or focus.is_ancestor(row):
                return i
        return None

    def _finish_reload_after_layout(self, reveal: Adw.ActionRow | None) -> None:
        # The first tick runs before the new rows are laid out, the second after.
        ticks = 0

        def on_tick(_widget: Gtk.Widget, _clock: Gdk.FrameClock) -> bool:
            nonlocal ticks
            ticks += 1
            if ticks < 2:
                return GLib.SOURCE_CONTINUE
            self._viewport.set_scroll_to_focus(True)
            if reveal is not None and reveal.is_ancestor(self._viewport):
                self._viewport.scroll_to(reveal, None)
            return GLib.SOURCE_REMOVE

        self._viewport.add_tick_callback(on_tick)

    def _rebuild(self) -> None:
        clear_container(self._body)
        self._rows = {}
        plan = self._db.get_workout_plan(self._workout_id)
        if plan is None:
            self.set_title("Workout")
            label = Gtk.Label(label="This workout could not be loaded.")
            label.add_css_class("dim-label")
            self._body.append(label)
            return

        self._plan = plan
        self.set_title(plan.workout.name)

        if not plan.exercises:
            self._exercises_stack.set_visible_child_name("empty")
            return

        self._exercises_stack.set_visible_child_name("list")
        total = len(plan.exercises)

        list_box = create_boxed_listbox()

        for i, ex in enumerate(plan.exercises):
            row = Adw.ActionRow(title=ex.name, use_markup=False)
            sets = plan.sets_by_exercise_id.get(ex.id, [])

            row.set_activatable(True)
            row.connect(
                "activated", lambda _r, eid=ex.id: self._open_edit_exercise_dialog(eid)
            )

            if ex.superset_group is not None:
                marker = Gtk.Box()
                marker.add_css_class("superset-marker")
                row.add_prefix(marker)

            in_superset = ex.superset_group is not None
            handle = Gtk.Image.new_from_icon_name("list-drag-handle-symbolic")
            handle.set_valign(Gtk.Align.CENTER)
            handle.add_css_class("dim-label")
            handle.set_tooltip_text(
                "Drag to reorder within superset only"
                if in_superset
                else "Drag to reorder"
            )
            row.add_prefix(handle)

            drag_src = Gtk.DragSource.new()
            drag_src.set_actions(Gdk.DragAction.MOVE)
            drag_src.connect(
                "prepare",
                lambda _s, _x, _y, eid=ex.id: Gdk.ContentProvider.new_for_value(
                    str(eid)
                ),
            )
            drag_src.connect(
                "drag-begin",
                lambda src, _drag, r=row: src.set_icon(
                    Gtk.WidgetPaintable.new(r), 0, 0
                ),
            )
            handle.add_controller(drag_src)

            drop_tgt = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
            drop_tgt.connect(
                "drop",
                lambda _t, value, _x, _y, tidx=i, r=row: self._on_exercise_drop(
                    int(value), tidx, _y, r
                ),
            )
            row.add_controller(drop_tgt)

            self._add_move_controls(row, ex.id, ex.name, i)

            del_btn = Gtk.Button()
            del_btn.set_icon_name("user-trash-symbolic")
            del_btn.set_valign(Gtk.Align.CENTER)
            del_btn.connect(
                "clicked", lambda _b, eid=ex.id: self._on_remove_exercise_clicked(eid)
            )
            style_header_icon_button(
                del_btn,
                tooltip=f"Remove \u201c{ex.name}\u201d from this workout",
                accessible_name=f"Remove {ex.name}",
            )
            row.add_suffix(del_btn)

            n_sets = len(sets)
            row.set_subtitle(f"{n_sets} {'set' if n_sets == 1 else 'sets'}")
            list_box.append(row)
            self._rows[ex.id] = row

        self._body.append(list_box)

        begin_btn = Gtk.Button(label="Begin Workout")
        begin_btn.add_css_class("suggested-action")
        begin_btn.connect("clicked", self._on_begin_clicked)
        begin_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        begin_row.set_halign(Gtk.Align.CENTER)
        set_margins(begin_row, top=12)
        begin_row.append(begin_btn)
        self._body.append(begin_row)

    # for building forms

    def _build_exercise_form(
        self,
        *,
        name: str = "",
        exercise_type: str = "reps",
        rest_seconds: int = 90,
        initial_sets: list[SetPlan] | None = None,
        timed_seconds: int = 45,
    ) -> _ExerciseForm:
        prefs = self._app.prefs

        if initial_sets:
            init: list[tuple[int, float]] = [
                (
                    s.target_reps if s.target_reps is not None else 10,
                    prefs.kg_to_display(s.target_weight_kg)
                    if s.target_weight_kg is not None
                    else 0.0,
                )
                for s in initial_sets
            ]
        else:
            init = [(10, 0.0), (10, 0.0), (10, 0.0)]

        name_row = Adw.EntryRow(title="Name")
        name_row.set_text(name)

        type_model = Gtk.StringList()
        type_model.append("Reps")
        type_model.append("Timed")
        type_dd = Gtk.DropDown(model=type_model)
        type_dd.set_selected(0 if exercise_type == "reps" else 1)
        type_dd.set_hexpand(True)
        type_dd.set_valign(Gtk.Align.CENTER)
        set_accessible_label(type_dd, "Exercise type")
        type_row = Adw.ActionRow(title="Exercise Type")
        type_row.add_suffix(type_dd)

        rest_adj = Gtk.Adjustment(
            value=rest_seconds, lower=0, upper=600, step_increment=5
        )
        rest_row = Adw.SpinRow(
            title="Rest Between Sets (seconds)", adjustment=rest_adj, digits=0
        )
        rest_row.set_subtitle("Shared by all exercises in a superset")

        sets_adj = Gtk.Adjustment(value=len(init), lower=1, upper=20, step_increment=1)
        sets_row = Adw.SpinRow(title="Number of Sets", adjustment=sets_adj, digits=0)

        dur_adj = Gtk.Adjustment(
            value=timed_seconds, lower=1, upper=7200, step_increment=1
        )
        timed_row = Adw.SpinRow(
            title="Hold Duration (seconds)", adjustment=dur_adj, digits=0
        )

        set_adjs: list[tuple[Gtk.Adjustment, Gtk.Adjustment]] = []
        sets_rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)

        _sync_sids: list[tuple[Gtk.Adjustment, int]] = []

        def _propagate_first(*_args: object) -> None:
            if not set_adjs:
                return
            r0, w0 = set_adjs[0]
            for r_adj, w_adj in set_adjs[1:]:
                r_adj.set_value(r0.get_value())
                w_adj.set_value(w0.get_value())

        def _set_rows_sensitive(sensitive: bool) -> None:
            child = sets_rows_box.get_first_child()
            idx = 0
            while child is not None:
                if idx > 0:
                    child.set_sensitive(sensitive)
                idx += 1
                child = child.get_next_sibling()

        def _on_sync_toggled(*_args: object) -> None:
            if sync_row.get_active():
                _propagate_first()
                if set_adjs:
                    r0, w0 = set_adjs[0]
                    _sync_sids.append(
                        (r0, r0.connect("value-changed", _propagate_first))
                    )
                    _sync_sids.append(
                        (w0, w0.connect("value-changed", _propagate_first))
                    )
                _set_rows_sensitive(False)
            else:
                for adj, sid in _sync_sids:
                    adj.disconnect(sid)
                _sync_sids.clear()
                _set_rows_sensitive(True)

        all_same = len(init) <= 1 or all(
            r == init[0][0] and w == init[0][1] for r, w in init[1:]
        )
        sync_row = Adw.SwitchRow(title="Same for All Sets")
        sync_row.set_active(all_same)
        sync_row.connect("notify::active", _on_sync_toggled)

        def _add_set_row(reps: int = 10, weight: float = 0.0) -> None:
            n = len(set_adjs) + 1
            r_adj = Gtk.Adjustment(value=reps, lower=1, upper=999, step_increment=1)
            w_adj = Gtk.Adjustment(
                value=weight,
                lower=0.0,
                upper=prefs.weight_max,
                step_increment=prefs.weight_step,
            )
            set_adjs.append((r_adj, w_adj))

            row = Adw.ActionRow(title=f"Set {n}")
            if n > 1 and sync_row.get_active():
                row.set_sensitive(False)

            r_spin = Gtk.SpinButton(adjustment=r_adj, digits=0)
            r_spin.set_valign(Gtk.Align.CENTER)
            r_spin.set_max_width_chars(4)
            r_label = Gtk.Label(label=" reps")
            r_label.add_css_class("dim-label")
            r_label.set_valign(Gtk.Align.CENTER)

            w_spin = Gtk.SpinButton(adjustment=w_adj, digits=1)
            w_spin.set_valign(Gtk.Align.CENTER)
            w_spin.set_max_width_chars(5)
            w_label = Gtk.Label(label=f" {prefs.weight_label}")
            w_label.add_css_class("dim-label")
            w_label.set_valign(Gtk.Align.CENTER)

            suffix_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            suffix_box.set_valign(Gtk.Align.CENTER)
            for w in (r_spin, r_label, w_spin, w_label):
                suffix_box.append(w)
            row.add_suffix(suffix_box)
            sets_rows_box.append(row)

        def _remove_last_set_row() -> None:
            if set_adjs:
                set_adjs.pop()
                child = sets_rows_box.get_last_child()
                if child is not None:
                    sets_rows_box.remove(child)

        for reps, weight in init:
            _add_set_row(reps, weight)

        _on_sync_toggled()

        def _on_sets_count_changed(*_args: object) -> None:
            target = int(sets_adj.get_value())
            while len(set_adjs) < target:
                last_r, last_w = set_adjs[-1] if set_adjs else (None, None)
                _add_set_row(
                    int(last_r.get_value()) if last_r else 10,
                    float(last_w.get_value()) if last_w else 0.0,
                )
            while len(set_adjs) > target:
                _remove_last_set_row()

        sets_adj.connect("value-changed", _on_sets_count_changed)

        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for widget in (
            name_row,
            type_row,
            rest_row,
            sets_row,
            sync_row,
            sets_rows_box,
            timed_row,
        ):
            form.append(widget)

        def _sync_type(*_args: object) -> None:
            is_reps = type_dd.get_selected() == 0
            sync_row.set_visible(is_reps)
            sets_rows_box.set_visible(is_reps)
            timed_row.set_visible(not is_reps)

        type_dd.connect("notify::selected", _sync_type)
        _sync_type()

        return _ExerciseForm(
            form=form,
            name_row=name_row,
            type_dd=type_dd,
            rest_adj=rest_adj,
            sets_adj=sets_adj,
            dur_adj=dur_adj,
            set_adjs=set_adjs,
        )

    # handling

    def _on_begin_clicked(self, _btn: Gtk.Button) -> None:
        self.emit("begin-workout", int(self._workout_id))

    def _on_exercise_drop(
        self,
        dragged_id: int,
        target_index: int,
        drop_y: float = 0,
        target_row: Gtk.Widget | None = None,
    ) -> bool:
        exercises = self._plan.exercises
        dragged_ex = next((ex for ex in exercises if ex.id == dragged_id), None)
        if dragged_ex is None:
            return False

        target_index = max(0, min(target_index, len(exercises) - 1))
        target_ex = exercises[target_index]

        if target_ex.id == dragged_id:
            return False

        dragged_group = dragged_ex.superset_group

        if dragged_group is not None:
            if target_ex.superset_group != dragged_group:
                self._show_error(
                    "Superset exercises can only be reordered within their group."
                )
                return False
            try:
                self._db.swap_exercise_order(self._workout_id, dragged_id, target_ex.id)
            except ValueError as exc:
                self._show_error(str(exc))
                return False
        else:
            if target_ex.superset_group is not None:
                row_height = target_row.get_height() if target_row is not None else 0
                drop_after = drop_y > row_height / 2

                cluster_indices = [
                    i
                    for i, ex in enumerate(exercises)
                    if ex.superset_group == target_ex.superset_group
                ]
                dragged_idx = next(
                    i for i, ex in enumerate(exercises) if ex.id == dragged_id
                )

                if drop_after:
                    raw_target = cluster_indices[-1] + 1
                    target_index = (
                        raw_target - 1 if dragged_idx < raw_target else raw_target
                    )
                else:
                    raw_target = cluster_indices[0]
                    target_index = (
                        raw_target - 1 if dragged_idx < raw_target else raw_target
                    )

            try:
                self._db.move_exercise_to_position(
                    self._workout_id, dragged_id, target_index
                )
            except ValueError as exc:
                self._show_error(str(exc))
                return False

        self._reload()
        return True

    def _add_move_controls(
        self, row: Adw.ActionRow, exercise_id: int, name: str, index: int
    ) -> None:
        """Add a menu and Alt+Up/Down as alternatives to drag and drop."""
        actions = Gio.SimpleActionGroup()
        shortcuts = Gtk.ShortcutController()
        menu = Gio.Menu()
        for action_name, label, step, accel in (
            ("move-up", "Move Up", -1, "<Alt>Up"),
            ("move-down", "Move Down", 1, "<Alt>Down"),
        ):
            action = Gio.SimpleAction.new(action_name, None)
            action.set_enabled(self._move_target(index, step) is not None)
            action.connect(
                "activate",
                lambda *_, d=step: self._move_exercise(exercise_id, d),
            )
            actions.add_action(action)
            menu.append(label, f"exercise.{action_name}")
            shortcuts.add_shortcut(
                Gtk.Shortcut.new(
                    Gtk.ShortcutTrigger.parse_string(accel),
                    Gtk.NamedAction.new(f"exercise.{action_name}"),
                )
            )
        row.insert_action_group("exercise", actions)
        row.add_controller(shortcuts)

        menu_btn = Gtk.MenuButton(icon_name="view-more-symbolic", menu_model=menu)
        menu_btn.set_valign(Gtk.Align.CENTER)
        style_header_icon_button(
            menu_btn,
            tooltip=f"Move \u201c{name}\u201d",
            accessible_name=f"Move {name}",
        )
        row.add_suffix(menu_btn)

    def _move_target(self, index: int, step: int) -> int | None:
        """Return the index to move to, or None if the exercise can't move."""
        exercises = self._plan.exercises
        target = index + step
        if not 0 <= target < len(exercises):
            return None

        group = exercises[index].superset_group
        target_group = exercises[target].superset_group
        if group is not None:
            # Superset exercises only move within their group.
            return target if target_group == group else None

        # Step over a whole superset rather than landing inside it.
        if target_group is not None:
            while (
                0 <= target + step < len(exercises)
                and exercises[target + step].superset_group == target_group
            ):
                target += step
        return target

    def _move_exercise(self, exercise_id: int, step: int) -> None:
        exercises = self._plan.exercises
        index = next(
            (i for i, ex in enumerate(exercises) if ex.id == exercise_id), None
        )
        if index is None:
            return
        target = self._move_target(index, step)
        if target is None:
            return
        try:
            if exercises[index].superset_group is not None:
                self._db.swap_exercise_order(
                    self._workout_id, exercise_id, exercises[target].id
                )
            else:
                self._db.move_exercise_to_position(
                    self._workout_id, exercise_id, target
                )
        except ValueError as exc:
            self._show_error(str(exc))
            return
        # Update the plan now so a quick second move starts from the new order.
        # Reloading replaces the rows, so wait for the menu to finish closing.
        self._plan = self._db.get_workout_plan(self._workout_id)
        if self._pending_focus_id is None:
            GLib.idle_add(self._reload_after_move)
        self._pending_focus_id = exercise_id

    def _reload_after_move(self) -> bool:
        focus_id = self._pending_focus_id
        self._pending_focus_id = None
        self._reload(focus_id)
        return GLib.SOURCE_REMOVE

    def _on_remove_exercise_clicked(self, exercise_id: int) -> None:
        dialog = Adw.AlertDialog()
        dialog.set_heading("Remove Exercise?")
        dialog.set_body(
            "This exercise and its planned sets will be removed from the workout. "
            "Sets you've already logged stay in your history."
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Remove")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(_d: Adw.AlertDialog, response: str) -> None:
            if response != "delete":
                return
            try:
                self._db.delete_exercise_from_workout(self._workout_id, exercise_id)
            except ValueError as exc:
                self._show_error(str(exc))
                return
            self._reload()

        dialog.connect("response", on_response)
        present_dialog(dialog, self)

    def _open_edit_exercise_dialog(self, exercise_id: int) -> None:
        details = self._db.get_exercise_details(exercise_id)
        if details is None:
            return
        exercise, sets = details
        prefs = self._app.prefs

        f = self._build_exercise_form(
            name=exercise.name,
            exercise_type=exercise.exercise_type,
            rest_seconds=exercise.rest_seconds,
            initial_sets=sets,
            timed_seconds=exercise.timed_seconds
            if exercise.timed_seconds is not None
            else 45,
        )

        other_exercises = [ex for ex in self._plan.exercises if ex.id != exercise_id]
        current_group = exercise.superset_group
        current_superset_ids = (
            {
                ex.id
                for ex in self._plan.exercises
                if ex.id != exercise_id and ex.superset_group == current_group
            }
            if current_group is not None
            else set()
        )

        superset_checks: list[tuple[int, Gtk.CheckButton]] = []
        if other_exercises:
            ss_inner_list = Gtk.ListBox()
            ss_inner_list.add_css_class("boxed-list")
            ss_inner_list.set_selection_mode(Gtk.SelectionMode.NONE)
            ss_inner_list.set_margin_top(6)
            ss_inner_list.set_margin_bottom(6)
            ss_inner_list.set_margin_start(6)
            ss_inner_list.set_margin_end(6)
            for other in other_exercises:
                cb = Gtk.CheckButton()
                cb.set_active(other.id in current_superset_ids)
                cb.set_valign(Gtk.Align.CENTER)
                inner_row = Adw.ActionRow(title=other.name, use_markup=False)
                inner_row.set_activatable_widget(cb)
                inner_row.add_suffix(cb)
                # Don't let one edit silently break up a different superset.
                if (
                    other.superset_group is not None
                    and other.superset_group != current_group
                ):
                    inner_row.set_subtitle("In another superset")
                    inner_row.set_sensitive(False)
                ss_inner_list.append(inner_row)
                superset_checks.append((other.id, cb))

            ss_scroll = Gtk.ScrolledWindow()
            ss_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            ss_scroll.set_max_content_height(300)
            ss_scroll.set_propagate_natural_height(True)
            ss_scroll.set_child(ss_inner_list)

            ss_popover = Gtk.Popover()
            ss_popover.set_child(ss_scroll)
            ss_popover.set_size_request(260, -1)

            def _ss_summary() -> str:
                checked = [eid for eid, cb in superset_checks if cb.get_active()]
                if not checked:
                    return "None"
                n = len(checked)
                return f"{n} exercise{'s' if n > 1 else ''}"

            ss_btn_label = Gtk.Label(label=_ss_summary())
            ss_menu_btn = Gtk.MenuButton()
            ss_menu_btn.set_child(ss_btn_label)
            ss_menu_btn.set_popover(ss_popover)
            ss_menu_btn.set_valign(Gtk.Align.CENTER)
            ss_menu_btn.add_css_class("flat")

            for _eid, cb in superset_checks:
                cb.connect("toggled", lambda *_: ss_btn_label.set_label(_ss_summary()))

            ss_row = Adw.ActionRow(title="Superset With")
            ss_row.add_suffix(ss_menu_btn)
            f.form.append(ss_row)

        dialog = Adw.AlertDialog()
        dialog.set_heading("Edit Exercise")
        dialog.set_extra_child(f.form)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("save", "Save")
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")
        dialog.set_close_response("cancel")
        dialog.set_response_enabled("save", bool(exercise.name.strip()))
        f.name_row.connect(
            "changed",
            lambda _r: dialog.set_response_enabled(
                "save", bool(f.name_row.get_text().strip())
            ),
        )

        def on_response(_d: Adw.AlertDialog, response: str) -> None:
            if response != "save":
                return
            typ, set_configs = _read_set_configs(f, prefs)
            try:
                self._db.update_exercise(
                    exercise_id,
                    name=f.name_row.get_text().strip(),
                    exercise_type=typ,
                    rest_seconds=int(f.rest_adj.get_value()),
                    timed_seconds=int(f.dur_adj.get_value())
                    if typ == "timed"
                    else None,
                    set_configs=set_configs,
                )
            except ValueError as exc:
                self._show_error(str(exc))
                return

            if superset_checks:
                new_superset_ids = {
                    eid for eid, cb in superset_checks if cb.get_active()
                }
                if new_superset_ids != current_superset_ids:
                    # Dissolve the old group fully so unticked members don't stay linked.
                    for old_id in {exercise_id} | current_superset_ids:
                        self._db.unlink_exercise_from_superset(
                            self._workout_id, old_id
                        )
                    if new_superset_ids:
                        all_member_ids = [exercise_id] + list(new_superset_ids)
                        self._db.set_exercises_as_superset(
                            self._workout_id, all_member_ids
                        )
                        self._db.consolidate_superset(self._workout_id, all_member_ids)

            self._db.set_superset_rest(
                self._workout_id, exercise_id, int(f.rest_adj.get_value())
            )
            self._reload()

        dialog.connect("response", on_response)
        present_dialog(dialog, self)

    def _on_add_exercise_clicked(self, _btn: Gtk.Button) -> None:
        prefs = self._app.prefs
        f = self._build_exercise_form()

        dialog = Adw.AlertDialog()
        dialog.set_heading("Add Exercise")
        dialog.set_extra_child(f.form)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("add", "Add Exercise")
        dialog.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("add")
        dialog.set_close_response("cancel")
        dialog.set_response_enabled("add", False)
        f.name_row.connect(
            "changed",
            lambda _r: dialog.set_response_enabled(
                "add", bool(f.name_row.get_text().strip())
            ),
        )

        def on_response(_d: Adw.AlertDialog, response: str) -> None:
            if response != "add":
                return
            typ, set_configs = _read_set_configs(f, prefs)
            try:
                self._db.add_exercise_to_workout(
                    self._workout_id,
                    name=f.name_row.get_text().strip(),
                    exercise_type=typ,
                    rest_seconds=int(f.rest_adj.get_value()),
                    timed_seconds=int(f.dur_adj.get_value())
                    if typ == "timed"
                    else None,
                    set_configs=set_configs,
                )
            except ValueError as exc:
                self._show_error(str(exc))
                return
            self._reload()

        dialog.connect("response", on_response)
        present_dialog(dialog, self)
