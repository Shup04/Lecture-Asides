"""Find transcript topics in the visual notes for a lecture's attached materials."""

from dataclasses import dataclass
import re

from . import markdown, materials
from .library import get_json


_WORDS = re.compile(r"[^\W_]+")
_CHAPTER = re.compile(r"(?<![^\W_])(?:chapter|ch\.?)[\s_-]*(\d+)(?![^\W_])", re.IGNORECASE)
_GENERIC = set("""a an and any assignment chapter class concept content definition diagram due equation
    exam examination example exercise figure final first formula given grading how important introduction
    it key last lecture material method midterm next of on one our overview page part practice previous
    problem question quiz reading report result review section slide solution some study summary table
    test textbook that the their these this those to topic unit use using week we what will your""".split())


def _words(text):
    words = []
    for token in _WORDS.findall(text.casefold()):
        if len(token) > 4 and token.endswith("ies"):
            token = token[:-3] + "y"
        elif len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is", "as")):
            token = token[:-1]
        words.append(token)
    return words


def _mentions(text, topic_words):
    words = _words(text)
    return any(words[i:i + len(topic_words)] == topic_words for i in range(len(words) - len(topic_words) + 1))


def _chapters(text):
    return tuple(dict.fromkeys(n.lstrip("0") or "0" for n in _CHAPTER.findall(text)))


@dataclass(frozen=True)
class PageMatch:
    material: materials.Material
    page: int
    passage: str
    problems: tuple
    chapter_evidence: str


def page_matches(remark, indexed, documents):
    """Return lexical matches only when the term occurs in the remark's cited transcript."""
    topic = remark.get("topic", "").strip()
    evidence = remark.get("evidence", [])
    if not topic or not evidence or any(sid not in indexed for sid in evidence):
        return []
    if not any(re.search(r"(?<!\w)" + re.escape(topic) + r"(?!\w)", indexed[sid]["text"], re.I)
               for sid in evidence):
        return []
    words = _words(topic)
    terms = [word for word in words if word not in _GENERIC and not word.isdigit() and len(word) >= 2]
    if not terms or (len(terms) == 1 and len(terms[0]) < 4 and not topic.isupper()):
        return []
    explicit_chapters = set(_chapters(remark.get("scope", ""))) if remark.get("scope_basis") == "explicit" else set()
    matches = []
    for document, reviews in documents:
        document_chapters = _chapters(document.title)
        for page, content in sorted(reviews.items()):
            title = content["title"]
            page_chapters = _chapters(title)
            chapters = page_chapters or document_chapters
            if explicit_chapters and chapters and explicit_chapters.isdisjoint(chapters):
                continue
            problems = tuple((problem["identifier"], problem["description"]) for problem in content["problems"]
                             if problem["identifier"].strip() and _mentions(problem["description"], words))
            passage = next((line for line in (title, *content["notes"], content["visual"])
                            if _mentions(line, words)), "")
            if passage or problems:
                origin = "page heading" if page_chapters else "document title"
                chapter_evidence = f"{', '.join(chapters)} · {origin}" if chapters else "Unverified"
                matches.append(PageMatch(document, page, passage, problems, chapter_evidence))
    return matches


def show_matches(app):
    import tkinter as tk
    from tkinter import messagebox, ttk
    from .gui import button, label
    from .theme import palette
    from .materials_ui import show_materials
    from .speaker_names import reviewed_names

    if not app.selected:
        return
    try:
        lecture = app.desktop.library.open(app.selected)
        if lecture.has_deleted_transcript:
            raise ValueError("Restore the transcript to review its cited remarks.")
        transcript, analysis = (lecture.state / name for name in ("transcript.json", "analysis.json"))
        if transcript.is_symlink() or analysis.is_symlink():
            raise ValueError("Expected a local transcript and analysis inside the lecture folder.")
        indexed = {s["id"]: s for s in get_json(transcript)}
        remarks = get_json(analysis).get("remarks", [])
        documents = [(doc, materials.analyzed_pages(lecture, doc)) for doc in materials.list_materials(lecture)]
        names = reviewed_names(lecture)["names"]
    except (OSError, ValueError, RuntimeError) as exc:
        messagebox.showerror("Related materials", str(exc), parent=app.root)
        return
    window, frame = app.dialog("Related materials")
    window.geometry(f"{min(760, window.winfo_screenwidth()-48)}x{min(620, window.winfo_screenheight()-80)}")
    window.rowconfigure(0, weight=1)
    if not remarks:
        label(frame, "No transcript remarks are available for this lecture.", 11, palette.muted).pack(anchor="w")
        return window
    label(frame, "Lecture remark", bold=True).pack(anchor="w")
    choices = []
    for remark in remarks:
        segment = next((indexed[sid] for sid in remark["evidence"] if sid in indexed), None)
        choices.append(f"{markdown.timestamp(segment['start'])} · {remark['text']}" if segment else remark["text"])
    selector = ttk.Combobox(frame, state="readonly", values=choices)
    selector.pack(fill="x", pady=(2, 8))
    evidence = tk.Text(frame, height=7, width=30, wrap="word", bg=palette.rail, fg=palette.ink, padx=8, pady=6, relief="flat")
    evidence.pack(fill="both", expand=True)
    label(frame, "Matches in visual notes", bold=True).pack(anchor="w", pady=(8, 3))
    table = ttk.Treeview(frame, columns=("page", "material", "exercise", "chapter"),
                         show="headings", height=5, selectmode="browse")
    for key, title, width in (("page", "Page", 48), ("material", "Document", 175),
                              ("exercise", "Printed problem", 110), ("chapter", "Chapter evidence", 145)):
        table.heading(key, text=title, anchor="w")
        table.column(key, width=width, stretch=key != "page")
    table.pack(fill="both", expand=True)
    detail = tk.Text(frame, height=3, width=30, wrap="word", bg=palette.paper, fg=palette.ink, relief="flat")
    detail.pack(fill="x", pady=3)
    status = label(frame, "", 10, palette.muted)
    status.pack(anchor="w")
    actions = tk.Frame(frame, bg=frame.cget("bg"))
    actions.pack(fill="x", pady=(6, 0))
    rows = []

    def set_text(widget, value):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def selected():
        selection = table.selection()
        return rows[int(selection[0])] if selection else None

    def open_page():
        row = selected()
        if row:
            window.destroy()
            show_materials(app, material=row.material, page=row.page)

    def browse():
        window.destroy()
        show_materials(app)

    open_button = button(actions, "View original page", open_page, primary=True)
    open_button.pack(side="left")
    button(actions, "Browse materials…", browse, flat=True).pack(side="left", padx=5)

    def select_page(_event=None):
        row = selected()
        lines = ([row.passage] if row and row.passage else [])
        if row:
            lines.extend(f"{identifier} · {wording}" for identifier, wording in row.problems)
        set_text(detail, "\n".join(lines))
        open_button.configure(state="normal" if row else "disabled")

    def select_remark(_event=None):
        remark = remarks[selector.current()]
        lines = [markdown.remark_statement(remark)]
        for sid in dict.fromkeys(remark["evidence"]):
            if sid in indexed:
                segment = indexed[sid]
                lines.extend(["", f"{markdown.timestamp(segment['start'])} · {markdown.quote_speaker(segment, names)}",
                              segment["text"]])
        set_text(evidence, "\n".join(lines))
        table.delete(*table.get_children())
        rows[:] = page_matches(remark, indexed, documents)
        for i, row in enumerate(rows):
            table.insert("", "end", iid=str(i), values=(row.page, row.material.title,
                         ", ".join(identifier for identifier, _ in row.problems), row.chapter_evidence))
        done = sum(len(reviews) for _, reviews in documents)
        total = sum(doc.pages for doc, _ in documents)
        if not documents:
            message = "Attach a slide deck or textbook in Materials to look for related pages."
        elif not done:
            message = "Generate visual notes for the pages you want to search in Materials."
        elif not remark.get("topic"):
            message = "This remark has no specific search term grounded in the transcript."
        else:
            message = f"“{remark['topic']}” · {len(rows)} matching pages · {done} of {total} attached pages analyzed"
        status.configure(text=message)
        if rows:
            table.selection_set("0")
        select_page()

    selector.bind("<<ComboboxSelected>>", select_remark)
    table.bind("<<TreeviewSelect>>", select_page)
    table.bind("<Double-Button-1>", lambda _event: open_page())
    selector.current(0)
    select_remark()
    return window
