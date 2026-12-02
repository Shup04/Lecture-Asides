"""Browse local document pages and request visual study notes for a chosen range."""

from functools import partial
from math import ceil
from threading import Event
import tkinter as tk
from tkinter import messagebox, ttk

from .theme import palette
from . import materials
from .chooser import choose_path
from .gui import button, label
from .setup_ui import show_setup


def show_materials(app, *, material=None, page=1):
    if not app.selected:
        return
    name = f"materials_{app.selected}"
    window = app.root.children.get(name)
    if window is not None:
        window.deiconify()
        window.lift()
        if material is not None:
            window.open_source(material.id, page)
        return window
    lecture = app.desktop.library.open(app.selected)
    return MaterialsWindow(app, lecture, name, material, page)


class MaterialsWindow(tk.Toplevel):
    def __init__(self, app, lecture, name, material=None, page=1):
        super().__init__(app.root, name=name, bg=palette.paper)
        self.app, self.lecture = app, lecture
        self.title(f"Materials · {lecture.metadata['title']}")
        self.transient(app.root)
        self.geometry(f"{min(880, self.winfo_screenwidth()-48)}x{min(710, self.winfo_screenheight()-72)}")
        self.minsize(min(570, self.winfo_screenwidth()-48), min(370, self.winfo_screenheight()-72))
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _event: self.close())
        self.documents = []
        self.material = None
        self.public_path = None
        self.page = 1
        self.notes = {}
        self.busy = False
        self.stop_event = None
        self.requested_source = None
        self.original = self.image = None
        self.last_directory = None

        header = tk.Frame(self, bg=palette.paper)
        header.pack(fill="x", padx=14, pady=(10, 5))
        title = label(header, lecture.metadata["title"], 15, bold=True)
        title.configure(width=1)
        title.pack(side="left", fill="x", expand=True)
        self.add_slides = button(header, "Add slide deck…", lambda: self.attach("slides"))
        self.add_slides.pack(side="left")
        self.add_reference = button(header, "Add textbook…", lambda: self.attach("textbook"))
        self.add_reference.pack(side="left", padx=(5, 0))
        self.picker = ttk.Combobox(self, state="readonly")
        self.picker.pack(fill="x", padx=14, pady=4)
        self.picker.bind("<<ComboboxSelected>>", lambda _: self.select(self.picker.current()))

        footer = tk.Frame(self, bg=palette.rail, padx=12, pady=7)
        footer.pack(side="bottom", fill="x")
        actions = tk.Frame(footer, bg=palette.rail)
        actions.pack(fill="x")
        label(actions, "Analyze pages").pack(side="left")
        self.first = ttk.Entry(actions, width=5)
        self.first.pack(side="left", padx=5)
        label(actions, "to").pack(side="left")
        self.last = ttk.Entry(actions, width=5)
        self.last.pack(side="left", padx=5)
        self.analyze_btn = button(actions, "Generate visual notes…", self.analyze, primary=True)
        self.analyze_btn.pack(side="left", padx=(4, 0))
        self.open_notes = button(actions, "Open notes in Obsidian", self.open_in_obsidian, flat=True)
        self.open_notes.pack(side="right")
        self.status = label(footer, "", 10, palette.muted)
        self.status.pack(fill="x", pady=(5, 0))
        self.progress = ttk.Progressbar(footer, mode="indeterminate")
        self.status.bind("<Configure>", lambda event: self.status.configure(wraplength=max(140, event.width-4)))

        nav = tk.Frame(self, bg=palette.paper)
        nav.pack(fill="x", padx=14, pady=4)
        self.back = button(nav, "Previous", lambda: self.goto(self.page - 1), flat=True)
        self.back.pack(side="left")
        label(nav, "Page").pack(side="left", padx=(6, 3))
        self.page_field = ttk.Entry(nav, width=5)
        self.page_field.pack(side="left")
        self.page_field.bind("<Return>", lambda _: self.goto(self.page_field.get()))
        self.count = label(nav, "", 10, palette.muted)
        self.count.pack(side="left", padx=4)
        self.go_btn = button(nav, "Go", lambda: self.goto(self.page_field.get()), flat=True)
        self.go_btn.pack(side="left")
        self.forward = button(nav, "Next", lambda: self.goto(self.page + 1), flat=True)
        self.forward.pack(side="left")
        self.full = tk.BooleanVar(self)
        ttk.Checkbutton(nav, text="Actual size", variable=self.full, command=self.draw).pack(side="right")

        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True, padx=14, pady=(0, 10))
        preview = tk.Frame(self.tabs, bg=palette.paper)
        self.tabs.add(preview, text="Page preview")
        preview.rowconfigure(0, weight=1)
        preview.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(preview, bg=palette.paper, highlightthickness=0, width=100, height=100)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        for axis, side, row, col in (("x", "horizontal", 1, 0), ("y", "vertical", 0, 1)):
            scroll = ttk.Scrollbar(preview, orient=side, command=getattr(self.canvas, axis+"view"))
            self.canvas.configure(**{axis+"scrollcommand": scroll.set})
            scroll.grid(row=row, column=col, sticky="ew" if axis == "x" else "ns")
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.page_notes = tk.Text(self.tabs, wrap="word", bg=palette.surface, fg=palette.ink, font=("TkDefaultFont", 11),
                                  padx=14, pady=10, relief="flat", state="disabled", width=1, height=1)
        self.page_notes.tag_configure("heading", foreground=palette.accent, font=("TkDefaultFont", 11, "bold"), spacing1=6)
        self.tabs.add(self.page_notes, text="Page notes")
        try:
            self.reload(material.id if material else None, page)
        except (OSError, RuntimeError, ValueError) as exc:
            self.status.configure(text=str(exc))
            self.controls()

    def close(self):
        if self.busy:
            self.withdraw()
        else:
            self.destroy()

    def run(self, message, work, done):
        if self.busy:
            return
        self.busy = True
        self.status.configure(text=message)
        self.progress.configure(mode="indeterminate", value=0)
        self.progress.pack(fill="x")
        self.progress.start()
        self.controls()

        def result():
            try:
                return work(), None
            except Exception as exc:
                return None, str(exc)

        def complete(outcome):
            self.busy = False
            self.stop_event = None
            self.progress.stop()
            self.progress.pack_forget()
            value, error = outcome
            try:
                if error and self.material:
                    self.read_page_notes()
                if not error:
                    done(value)
            except (OSError, RuntimeError, ValueError, tk.TclError) as exc:
                error = str(exc)
            if error:
                self.status.configure(text=error)
                self.app.notice = f"{self.lecture.metadata['title']} · {error}"
            self.controls()
            if not self.busy and self.requested_source:
                document_id, page = self.requested_source
                self.requested_source = None
                self.open_source(document_id, page)
            if self.state() == "withdrawn" and not self.busy:
                self.destroy()

        self.app.task(self.winfo_name(), message, result, complete)

    def controls(self):
        available = self.material is not None and not self.busy
        for widget in (self.add_slides, self.add_reference):
            widget.configure(state="disabled" if self.busy else "normal")
        self.picker.configure(state="readonly" if self.documents and not self.busy else "disabled")
        for widget in (self.first, self.last, self.page_field, self.go_btn):
            widget.configure(state="normal" if available else "disabled")
        if self.stop_event is not None:
            self.analyze_btn.configure(text="Stop after current page", command=self.stop_analysis,
                                       state="disabled" if self.stop_event.is_set() else "normal")
        else:
            self.analyze_btn.configure(text="Generate visual notes…", command=self.analyze,
                                       state="normal" if available else "disabled")
        self.back.configure(state="normal" if available and self.page > 1 else "disabled")
        self.forward.configure(state="normal" if available and self.page < self.material.pages else "disabled")
        has_notes = available and self.public_path and self.public_path.is_file()
        self.open_notes.configure(state="normal" if has_notes else "disabled")

    def open_source(self, identifier, page):
        if self.busy:
            self.requested_source = (identifier, page)
            return
        self.tabs.select(0)
        self.reload(identifier, page)

    def reload(self, selected=None, page=1):
        self.documents = materials.list_materials(self.lecture)
        self.picker.configure(values=[f"{d.title} · {'Slides' if d.kind == 'slides' else 'Textbook'} · {d.pages} pages"
                                      for d in self.documents])
        if self.documents:
            index = next((i for i, d in enumerate(self.documents) if d.id == selected), None) if selected else 0
            if index is None:
                self.status.configure(text="This material is no longer attached to this lecture.")
                self.controls()
                return
            self.picker.current(index)
            self.select(index, page)
        else:
            self.status.configure(text="Attach a PDF or PowerPoint to preview its pages.")
            self.controls()

    def attach(self, kind):
        xid = int(str(self.wm_frame()), 0)

        def choose_and_import():
            source = choose_path(documents=True, initial_directory=self.last_directory, parent_xid=xid)
            if source is not None:
                return materials.attach(self.lecture, source, kind=kind), source.parent

        def added(result):
            if result:
                document, self.last_directory = result
                if self.app.selected == self.lecture.id:
                    self.app.refresh(self.lecture.id)
                self.reload(document.id)
            else:
                self.status.configure(text="File selection cancelled.")

        self.run("Choosing and preparing the document…", choose_and_import, added)

    @staticmethod
    def entry(widget, value):
        widget.configure(state="normal")
        widget.delete(0, "end")
        widget.insert(0, str(value))

    def select(self, index, page=1):
        self.material = self.documents[index]
        self.public_path = None
        try:
            self.public_path = materials.page_notes_path(self.lecture, self.material)
        except (ValueError, OSError) as exc:
            self.status.configure(text=str(exc))
            self.material = None
            self.controls()
            return
        self.page = 1
        self.count.configure(text=f"of {self.material.pages}")
        self.entry(self.first, 1)
        self.entry(self.last, self.material.pages if self.material.kind == "slides" else 1)
        self.goto(page)

    def goto(self, page, *, ready_message=None):
        material = self.material
        try:
            page = int(page)
            if not 1 <= page <= material.pages:
                raise ValueError
        except ValueError:
            self.status.configure(text=f"Enter a page from 1 to {material.pages}.")
            return
        self.page = page
        self.entry(self.page_field, page)
        self.original = self.image = None
        self.canvas.delete("all")
        try:
            self.read_page_notes()
        except (OSError, ValueError) as exc:
            self.status.configure(text=str(exc))
            self.controls()
            return

        def rendered(path):
            try:
                self.original = tk.PhotoImage(master=self, file=str(path))
                self.canvas.xview_moveto(0)
                self.canvas.yview_moveto(0)
                self.draw()
                self.status.configure(text=ready_message or f"Page {page} of {material.pages} · {len(self.notes)} pages analyzed")
            except tk.TclError as exc:
                self.status.configure(text=f"Could not display the page preview. {exc}")

        self.run(f"Rendering page {page}…", lambda: materials.preview_page(self.lecture, material, page), rendered)

    def draw(self):
        if self.original is None:
            return
        w, h = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        factor = 1 if self.full.get() else max(1, ceil(self.original.width()/w), ceil(self.original.height()/h))
        self.image = self.original if factor == 1 else self.original.subsample(factor)
        x, y = max(0, (w-self.image.width())//2), max(0, (h-self.image.height())//2)
        self.canvas.delete("all")
        self.canvas.create_image(x, y, image=self.image, anchor="nw")
        self.canvas.configure(scrollregion=(0, 0, max(w, self.image.width()), max(h, self.image.height())))

    def read_page_notes(self):
        self.notes = materials.analyzed_pages(self.lecture, self.material)
        data = self.notes.get(self.page)
        view = self.page_notes
        view.configure(state="normal")
        view.delete("1.0", "end")
        if data:
            view.insert("end", data["title"]+"\n", "heading")
            for line in data["notes"]:
                view.insert("end", "• "+line+"\n")
            for title, key in (("Why this page matters", "importance"), ("Diagram or chart", "visual")):
                if data[key]:
                    view.insert("end", title+"\n", "heading")
                    view.insert("end", data[key]+"\n")
            for problem in data["problems"]:
                view.insert("end", problem["identifier"]+"\n", "heading")
                view.insert("end", problem["description"]+"\n")
        else:
            view.insert("end", "Generate visual notes for this page to read them here.")
        view.configure(state="disabled")

    def analyze(self):
        material = self.material
        try:
            first, last = int(self.first.get()), int(self.last.get())
            if not 1 <= first <= last <= material.pages:
                raise ValueError
        except ValueError:
            self.status.configure(text=f"Choose a page range between 1 and {material.pages}.")
            return
        pending = sum(i not in self.notes for i in range(first, last+1))

        def show_result(path):
            text = (f"Saved study notes · {path}" if path == self.public_path
                    else f"Kept your edited notes. Revised draft saved at {path}.")
            self.tabs.select(self.page_notes)
            if first <= self.page <= last:
                self.read_page_notes()
                self.status.configure(text=text)
            else:
                self.goto(first, ready_message=text)

        key = self.app.notes_api_key
        if pending and not key:
            self.status.configure(text="Enter an OpenAI API key in Setup, then generate visual notes.")
            show_setup(self.app)
            return
        if pending and not messagebox.askokcancel(
                "Generate visual notes with OpenAI",
                f"Send rendered page images from “{material.title}”, pages {first}–{last}, to the OpenAI API? "
                f"{last-first+1} selected, {pending} uncached. API usage is billed to your account.", parent=self):
            return
        cancel_event = Event()
        self.stop_event = cancel_event

        def show_progress(completed, total):
            self.progress.stop()
            self.progress.configure(mode="determinate", maximum=total, value=completed)
            if not cancel_event.is_set():
                self.status.configure(text=f"Processed {completed} of {total} selected pages…")

        def progress(completed, total):
            self.app.events.put(partial(show_progress, completed, total))

        def analyzed(path):
            show_result(path)
            self.app.notice = f"Visual notes ready · {material.title}"

        message = f"Generating visual notes for pages {first}–{last}…" if pending else "Exporting saved page analysis…"
        self.run(message,
                 lambda: materials.analyze_pages(self.lecture, material, first, last,
                                                 api_key=key, progress=progress, allow_remote=bool(pending),
                                                 cancel_event=cancel_event),
                 analyzed)

    def stop_analysis(self):
        if self.stop_event is not None:
            self.stop_event.set()
            self.status.configure(text="Stopping after the current page finishes…")
            self.controls()

    def open_in_obsidian(self):
        self.app.open_obsidian_page(materials.page_notes_path(self.lecture, self.material))
