"""Local desktop WebKit window for the Lecture Asides workspace."""

import argparse
import json
import mimetypes
import site
from pathlib import Path
import sys
import time
import tkinter as tk
from tkinter import messagebox
from urllib.parse import unquote, urlsplit

from . import gui
from .preferences import preferred_vault


ASSETS = Path(__file__).resolve().with_name("web_assets")
START_URI = "lecture-asides://app/index.html"
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
          "img-src 'self' data:; font-src 'self'; connect-src 'none'; "
          "base-uri 'none'; form-action 'none'; frame-src 'none'; object-src 'none'")


def asset_file(uri):
    """Resolve only packaged resources from the application's own origin."""
    parts = urlsplit(uri)
    if parts.scheme != "lecture-asides" or parts.netloc != "app":
        raise ValueError("Unknown app resource")
    relative = unquote(parts.path.removeprefix("/"))
    path = (ASSETS / relative).resolve()
    if not path.is_relative_to(ASSETS) or not path.is_file():
        raise ValueError("Unknown app resource")
    return path


def import_gi():
    # Distro GTK bindings usually live outside the venv holding the optional
    # notes client. Only expose the base interpreter's matching package path.
    try:
        import gi
    except ModuleNotFoundError as exc:
        if exc.name != "gi" or sys.prefix == sys.base_prefix:
            raise
        paths = [p for p in site.getsitepackages([sys.base_prefix]) if (Path(p) / "gi" / "__init__.py").is_file()]
        if not paths:
            raise
        sys.path.extend(paths)
        import gi
    return gi


def _gtk_modules():
    gi = import_gi()
    gi.require_version("Gtk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Gio, GLib, Gtk, WebKit

    return Gio, GLib, Gtk, WebKit


class ControllerRoot(tk.Tk):
    """Give external X11 choosers the real desktop window as their parent."""

    window = None

    def wm_frame(self):
        if self.winfo_ismapped():
            return super().wm_frame()
        surface = self.window.get_surface() if self.window else None
        get_xid = getattr(surface, "get_xid", None)
        return hex(get_xid()) if get_xid else "0x0"


class DesktopWindow:
    def __init__(self, application, root, workspace, modules):
        from .system_theme import DesktopTheme

        self.Gio, self.GLib, Gtk, self.WebKit = modules
        self.root = root
        self.workspace = workspace
        self.app = workspace.app
        self.previous = {}
        self.loaded = False
        self.use_classic = False
        self.next_snapshot = 0.0

        context = self.WebKit.WebContext.new()
        context.register_uri_scheme("lecture-asides", self.serve)
        security = context.get_security_manager()
        security.register_uri_scheme_as_secure("lecture-asides")
        security.register_uri_scheme_as_cors_enabled("lecture-asides")
        manager = self.WebKit.UserContentManager()
        manager.connect("script-message-received::lecture", self.on_message)
        manager.register_script_message_handler("lecture", None)
        self.view = self.WebKit.WebView(
            web_context=context, network_session=self.WebKit.NetworkSession.new_ephemeral(),
            user_content_manager=manager, default_content_security_policy=POLICY)
        self.view.connect("decide-policy", self.on_policy)
        self.view.connect("load-changed", self.on_load)
        self.view.connect("load-failed", self.on_load_failure)
        self.view.connect("web-process-terminated", lambda *_: self.recover_window())
        self.view.connect("context-menu", lambda *_: True)
        self.view.connect("permission-request", self.deny_permission)
        self.window = Gtk.ApplicationWindow(application=application, title="Lecture Asides")
        self.root.window = self.window
        self.theme = DesktopTheme(self.window, self.apply_theme)
        self.apply_theme()
        self.window.set_default_size(1160, 760)
        self.window.set_child(self.view)
        self.window.connect("close-request", self.on_close)
        self.view.load_uri(START_URI)
        self.window.present()
        self.timer = self.GLib.timeout_add(35, self.pump)

    def apply_theme(self):
        from .theme import apply_desktop_palette

        self.palette = self.theme.snapshot()
        apply_desktop_palette(self.root, self.palette["colors"])
        self.publish()

    def serve(self, request):
        try:
            path = asset_file(request.get_uri())
            data = path.read_bytes()
        except (OSError, ValueError) as error:
            request.finish_error(self.GLib.Error.new_literal(
                self.Gio.io_error_quark(), str(error), self.Gio.IOErrorEnum.NOT_FOUND))
            return
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        stream = self.Gio.MemoryInputStream.new_from_bytes(self.GLib.Bytes.new(data))
        request.finish(stream, len(data), mime)

    def on_policy(self, view, decision, kind):
        types = self.WebKit.PolicyDecisionType
        if kind == types.NEW_WINDOW_ACTION:
            decision.ignore()
            return True
        if kind == types.NAVIGATION_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri()
            if uri.split("#", 1)[0] != START_URI:
                decision.ignore()
                return True
        return False

    @staticmethod
    def deny_permission(_view, request):
        request.deny()
        return True

    def on_load_failure(self, _view, _event, uri, _error):
        if uri != START_URI:
            return False
        self.recover_window()
        return True

    def recover_window(self):
        if self.app.closed or self.use_classic:
            return
        self.use_classic, self.loaded = True, False
        self.window.set_visible(False)
        self.app.notice = "Opened the classic window because the web reader could not load."
        self.app.controls()
        self.root.deiconify()

    def on_load(self, view, event):
        if event == self.WebKit.LoadEvent.STARTED:
            self.loaded = False
            self.previous = {}
        elif event == self.WebKit.LoadEvent.FINISHED and view.get_uri() == START_URI:
            self.loaded = True
            self.publish(force=True)

    def on_message(self, _manager, value):
        if self.use_classic or (self.view.get_uri() or "").split("#", 1)[0] != START_URI or not value.is_string():
            return
        request_id = None
        error = None
        try:
            request = json.loads(value.to_string())
            if not isinstance(request, dict) or not isinstance(request.get("action"), str):
                raise ValueError("Unknown workspace action")
            identifier = request.get("id")
            if isinstance(identifier, str) and 0 < len(identifier) <= 80:
                request_id = identifier
            payload = request.get("payload", {})
            if not isinstance(payload, dict):
                raise ValueError("Invalid workspace input")
            if request["action"] == "ready":
                self.loaded = True
                self.publish(force=True)
            elif self.root.tk.call("grab", "current", "."):
                raise ValueError("Close the open dialog to continue.")
            else:
                self.workspace.dispatch(request["action"], payload)
        except Exception as exc:
            # External input ends at this boundary. Always release a form waiting
            # for an acknowledgement, even when a desktop integration fails.
            error = str(exc) or "The action could not be completed."
            self.app.notice = error
            self.app.controls()
        self.sync_dialogs()
        self.publish()
        if request_id:
            script = f"window.lectureAck?.({json.dumps(request_id)},{json.dumps(error)});"
            self.view.evaluate_javascript(script, -1, None, None, None, None, None)

    def publish(self, force=False):
        if not self.loaded or self.app.closed or self.use_classic:
            return
        state = {**self.workspace.snapshot(), "theme": self.palette}
        delta = state if force else {k: v for k, v in state.items() if self.previous.get(k) != v}
        if not delta and not force:
            return
        self.previous = state
        base = "{}" if force else "window.__lectureState"
        script = (f"window.__lectureState=Object.assign({{}},{base},{json.dumps(delta, allow_nan=False)});"
                  "window.lectureUpdate?.(window.__lectureState);")
        self.view.evaluate_javascript(script, -1, None, None, None, None, None)

    def sync_dialogs(self):
        # The Tk controller is withdrawn. Its utility windows must map independently
        # rather than inheriting its hidden state, particularly under XWayland.
        for child in self.root.winfo_children():
            if isinstance(child, tk.Toplevel) and str(child.transient()) == ".":
                child.transient("")
                child.deiconify()
                child.lift()
        grabbed = bool(self.root.tk.call("grab", "current", "."))
        if self.view.get_sensitive() == grabbed:
            self.view.set_sensitive(not grabbed)

    def pump(self):
        if self.app.closed:
            self.theme.close()
            self.window.destroy()
            return False
        if not self.use_classic:
            self.sync_dialogs()
        self.root.update()
        now = time.monotonic()
        if now >= self.next_snapshot:
            self.next_snapshot = now + 0.22
            self.publish()
        return True

    def on_close(self, _window):
        self.app.close()
        if not self.app.closed:
            return True
        self.GLib.source_remove(self.timer)
        self.theme.close()
        return False


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="Open the Lecture Asides desktop app.")
    parser.add_argument("--vault", type=Path, help="open a specific local vault")
    parser.add_argument("--sample", action="store_true", help="open the bundled demonstration lecture")
    parser.add_argument("--classic", action="store_true", help="use the Tk desktop window")
    args = parser.parse_args(argv)
    if args.classic:
        return gui.main([arg for arg in argv if arg != "--classic"])
    try:
        modules = _gtk_modules()
    except (ImportError, OSError, ValueError):
        print("Using the classic window. The web workspace needs GTK 4, WebKitGTK 6 and PyGObject.", file=sys.stderr)
        return gui.main(argv)
    if not (ASSETS / "index.html").is_file():
        print("The web workspace bundle is missing. Opening the classic window.", file=sys.stderr)
        return gui.main(argv)

    from .web_actions import Workspace

    Gio, _, Gtk, _ = modules
    if not Gtk.init_check():
        return gui.main(argv)
    try:
        root = ControllerRoot(className="LectureAsides")
    except tk.TclError as exc:
        print(f"Lecture Asides needs Tk and an X11 or XWayland display: {exc}", file=sys.stderr)
        return 1
    root.withdraw()
    root.report_callback_exception = lambda typ, exc, tb: messagebox.showerror("Lecture Asides", str(exc), parent=root)
    app = gui.App(root, args.vault or preferred_vault())
    application = Gtk.Application(application_id="io.github.Shup04.LectureAsides",
                                  flags=Gio.ApplicationFlags.NON_UNIQUE)

    def activate(application):
        if window := application.get_active_window():
            window.present()
            return
        DesktopWindow(application, root, Workspace(app), modules)
        if args.sample:
            root.after_idle(app.sample)

    application.connect("activate", activate)
    try:
        return application.run([])
    finally:
        if not app.closed:
            app.destroy()


if __name__ == "__main__":
    raise SystemExit(main())
