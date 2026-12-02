"""Review two announcements and explicitly accept a scoped task into a course page."""

import tkinter as tk
from tkinter import messagebox, ttk

from .theme import palette
from . import courses


def show_changes(app):
    from .gui import button, label
    from .reader import seconds

    window_name = "course_review"
    for child in app.root.winfo_children():
        if child.winfo_name() == window_name:
            child.destroy()
    library = app.desktop.library
    try:
        names = courses.course_names(library)
    except (OSError, ValueError) as exc:
        messagebox.showerror("Course changes", str(exc), parent=app.root)
        return
    window = tk.Toplevel(app.root, name=window_name, bg=palette.paper)
    window.title("What changed? · Lecture Asides")
    window.transient(app.root)
    window.geometry(f"{min(800, window.winfo_screenwidth()-48)}x{min(680, window.winfo_screenheight()-72)}")
    window.minsize(460, 390)
    window.bind("<Escape>", lambda _event: window.destroy())
    frame = tk.Frame(window, bg=palette.paper, padx=16, pady=12)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(3, weight=1)
    header = tk.Frame(frame, bg=palette.paper)
    header.grid(row=0, column=0, sticky="ew", pady=(0, 6))
    label(header, "What changed?", 16, bold=True).pack(side="left")
    if not names:
        label(frame, "Assign a course to a lecture, then generate notes to review its announcements.",
              11, palette.muted).grid(row=1, column=0, sticky="w")
        return window

    page = None
    entries = []
    others = []

    def open_page():
        if page:
            app.open_obsidian_page(page)

    open_button = button(header, "Open in Obsidian", open_page)
    open_button.pack(side="right")
    form = tk.Frame(frame, bg=palette.paper)
    form.grid(row=1, column=0, sticky="ew")
    form.columnconfigure(1, weight=1)

    def selector(row, text):
        label(form, text, 10, bold=True).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=3)
        box = ttk.Combobox(form, state="readonly")
        box.grid(row=row, column=1, sticky="ew", pady=3)
        return box

    course_box = selector(0, "Course")
    effective_box = selector(1, "Statement to review")
    previous_box = selector(2, "Compare with")
    course_box.configure(values=names)
    status = tk.StringVar(window)
    hint = label(frame, "", 10, palette.muted)
    hint.configure(textvariable=status, wraplength=540)
    hint.grid(row=2, column=0, sticky="w", pady=(7, 3))
    quotes = tk.Frame(frame, bg=palette.surface)
    quotes.grid(row=3, column=0, sticky="nsew", pady=4)
    details = tk.Text(quotes, wrap="word", height=6, bg=palette.surface, fg=palette.ink, padx=10, pady=8,
                      font=("TkDefaultFont", 11), relief="flat", highlightthickness=0, cursor="arrow")
    scrollbar = tk.Scrollbar(quotes, command=details.yview)
    scrollbar.pack(side="right", fill="y")
    details.configure(yscrollcommand=scrollbar.set)
    details.pack(side="left", fill="both", expand=True)
    details.tag_configure("source", font=("TkDefaultFont", 11, "bold"), spacing1=6)
    details.tag_configure("speaker", foreground=palette.muted)
    details.tag_configure("timestamp", foreground=palette.accent, underline=True)
    details.tag_bind("timestamp", "<Enter>", lambda _event: details.configure(cursor="hand2"))
    details.tag_bind("timestamp", "<Leave>", lambda _event: details.configure(cursor="arrow"))
    bottom = tk.Frame(frame, bg=palette.paper)
    bottom.grid(row=4, column=0, sticky="ew", pady=(7, 0))
    bottom.columnconfigure(1, weight=1)

    def field(row, text):
        label(bottom, text, 10, bold=True).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=3)
        entry = tk.Entry(bottom, bg=palette.rail, fg=palette.ink, insertbackground=palette.ink, highlightbackground=palette.line,
                         relief="flat", highlightthickness=1)
        entry.grid(row=row, column=1, sticky="ew", ipady=3)
        return entry

    scope = field(0, "Applies to (section)")
    action = field(1, "Task to keep")

    def confirm():
        current, old = effective_box.current(), previous_box.current()
        if current < 0 or old < 0:
            return
        try:
            courses.confirm_change(library, course_box.get(), others[old].key, entries[current].key,
                                   scope.get(), action.get())
        except (OSError, ValueError) as exc:
            messagebox.showerror("Confirm change", str(exc), parent=window)
            return
        status.set("Confirmed task saved on this course’s What changed? page.")

    confirm_button = button(bottom, "Confirm for my section and add task", confirm, primary=True)
    confirm_button.grid(row=2, column=0, columnspan=2, sticky="e", pady=(6, 0))

    sources = {}

    def visit_quote(event):
        for tag in details.tag_names(f"@{event.x},{event.y}"):
            if tag in sources:
                item, quote = sources[tag]
                if app.desktop.library.vault != library.vault:
                    status.set("Reopen course changes in the original lecture vault to follow this source.")
                elif (library.state / item.lecture / "lecture.json").is_file():
                    app.refresh(item.lecture)
                    app.jump_to(quote.segment)
                    if app.player.duration:
                        app.play_at(seconds(quote.time))
                else:
                    app.open_obsidian_page(library.vault / item.source_folder / f"{item.lecture}.md")
                return

    details.tag_bind("timestamp", "<Button-1>", visit_quote)

    def display(_event=None):
        current, old = effective_box.current(), previous_box.current()
        scope.delete(0, "end")
        details.configure(state="normal")
        details.delete("1.0", "end")
        for tag in sources:
            details.tag_delete(tag)
        sources.clear()
        selected = []
        if old >= 0:
            selected.append(("Compared statement", others[old]))
        if current >= 0:
            selected.append(("Statement to review", entries[current]))
        for title, item in selected:
            details.insert("end", f"{title} · {item.title} · {item.day}\n", "source")
            details.insert("end", item.summary + "\n")
            for quote in item.quotes:
                tag = f"quote-{len(sources)}"
                sources[tag] = (item, quote)
                details.insert("end", quote.time, ("timestamp", tag))
                details.insert("end", f" · {quote.speaker}  ", "speaker")
                details.insert("end", quote.text + "\n")
            details.insert("end", "\n")
        details.configure(state="disabled")
        details.yview_moveto(0)
        confirm_button.configure(state="normal" if old >= 0 and current >= 0 else "disabled")
        if current < 0:
            status.set("Generate lecture notes for this course to review its cited remarks.")
        elif old < 0:
            status.set("A comparison needs announcements from two different lectures in this course.")
        else:
            status.set("Check both quotes and which section they apply to before confirming.")

    def choose_statement(_event=None):
        nonlocal others
        current = effective_box.current()
        others = [other for _, other in courses.comparisons(entries[current], entries)] if current >= 0 else []
        previous_box.configure(values=[item.label for item in others])
        previous_box.set("")
        if others:
            previous_box.current(0)
        action.delete(0, "end")
        if current >= 0:
            action.insert(0, entries[current].summary)
        display()

    def choose_course(_event=None):
        nonlocal entries, page
        course = course_box.get()
        entries, page = [], None
        try:
            page, entries = courses.review_course(library, course)
            entries.reverse()
        except (OSError, ValueError) as exc:
            messagebox.showerror("Course changes", str(exc), parent=window)
        open_button.configure(state="normal" if page else "disabled")
        effective_box.configure(values=[item.label for item in entries])
        effective_box.set("")
        if entries:
            effective_box.current(0)
        choose_statement()

    course_box.bind("<<ComboboxSelected>>", choose_course)
    effective_box.bind("<<ComboboxSelected>>", choose_statement)
    previous_box.bind("<<ComboboxSelected>>", display)
    row = getattr(app, "row", None)
    selected = courses.course_key(row.course) if row and row.course else ""
    course_box.current(next((i for i, name in enumerate(names) if courses.course_key(name) == selected), 0))
    choose_course()
    return window
