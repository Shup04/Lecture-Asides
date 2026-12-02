"""A read-only viewer for the Markdown pages exported by Lecture Asides."""

import html
import re
import tkinter as tk
from tkinter import font as tkfont, ttk

from .providers import KINDS
from .theme import palette, mono_font, reading_font, ui_font

TIME = r"(?:\d{2,}:)?\d{2}:\d{2}"
HEADER = re.compile(r"^# .+ — (Notes|Keynotes|Remarks|Transcript)\n\n\d{4}-\d{2}-\d{2}(?: · [^\n]+)?\n+")
NAV = {
    "Transcript": re.compile(r"^!\[\[Recordings/[a-z0-9-]+/audio\.mp3\]\](?:\n+|$)"),
    "Notes": re.compile(r"^\[\[Transcripts/([a-z0-9-]+)\|Full transcript\]\] · \[\[Keynotes/\1\|Keynotes\]\](?: · \[\[Remarks/\1\|Remarks\]\])?(?:\n+|$)"),
    "Keynotes": re.compile(r"^\[\[Notes/([a-z0-9-]+)\|Full notes\]\] · \[\[Transcripts/\1\|Full transcript\]\](?: · \[\[Remarks/\1\|Remarks\]\])?(?:\n+|$)"),
    "Remarks": re.compile(r"^\[\[Notes/([a-z0-9-]+)\|Full notes\]\] · \[\[Transcripts/\1\|Full transcript\]\](?:\n+|$)"),
}
INLINE = re.compile(
    r"\\(?P<escaped>[\\`*_\[\]|#^~=])"
    rf"|\[(?P<time>{TIME})\]\(#audio-time=(?P<seek>{TIME})\)"
    r"|\[\[Transcripts/[a-z0-9-]+#\^(?P<segment>s[0-9]+)\|(?P<label>[^\]\n]+)\]\]"
    r"|\*\*(?P<strong>(?:\\.|[^*])+?)\*\*"
    r"|`(?P<code>[^`\n]+)`"
)
BLOCK = re.compile(r" \^(s[0-9]+)\s*$")
SOURCE_COMMENT = re.compile(r"<!-- lecture-asides:source:[0-9a-f]{20} -->")
REMARK_CITATION = re.compile(rf"\[\[(Transcripts/[a-z0-9-]+#\^s[0-9]+)\|({TIME})\]\]")
REMARK_SCOPE = re.compile(r"(.+) \((Stated scope — .+|Likely scope from context — .+|Scope unspecified in the transcript)\)")


def body(markdown_text):
    """Only strip a header produced by our exporter, including its matching navigation."""
    header = HEADER.match(markdown_text)
    if header is None:
        return markdown_text
    return NAV[header[1]].sub("", markdown_text[header.end():], count=1)


def seconds(clock):
    value = 0
    for field in clock.split(":"):
        value = value * 60 + int(field)
    return value


def _remark_rows(block):
    """Only regroup a complete exported remark whose quotes and links agree."""
    lines = [line for line in block.splitlines() if line.strip() and not SOURCE_COMMENT.fullmatch(line)]
    if not lines:
        return None
    item = re.fullmatch(r"- \*\*([a-z]+)\*\* — (.+?) (\[\[Transcripts/.+)", lines[0])
    if not item or item[1] not in KINDS:
        return None
    citations = [REMARK_CITATION.fullmatch(link) for link in item[3].split()]
    if not all(citations):
        return None
    quotes = []
    replay = []
    for line, citation in zip(lines[1:], citations):
        target, clock = citation.groups()
        quote = re.fullmatch(rf"  > (.+) — (.+), {clock}", line)
        if not quote:
            return None
        link = f"[{clock}](#audio-time={clock})"
        replay.append(link)
        quotes.extend([(quote[1], "remark-quote"),
                       (f"{quote[2]}  ·  Replay {link}  ·  [[{target}|Transcript]]", "remark-source")])
    tail = lines[len(citations) + 1:]
    if not tail or tail[0] != "  Replay " + " · ".join(replay):
        return None
    implication = "  **Study implication** — "
    if len(tail) > 2 or (len(tail) == 2 and not tail[1].startswith(implication)):
        return None

    scope = REMARK_SCOPE.fullmatch(item[2])
    rows = [(item[1].capitalize(), "remark-kind"), (scope[1] if scope else item[2], "remark-statement")]
    if scope:
        rows.append((scope[2], "remark-scope"))
    rows.extend(quotes)
    if len(tail) == 2:
        rows.append(("Study implication — " + tail[1][len(implication):], "remark-study"))
    return rows


def _page_rows(page, remarks):
    if remarks and not re.search(r"(?m)^\s*```", page):
        for block in re.split(r"(?m)(?=^- \*\*)", page):
            rows = _remark_rows(block)
            if rows:
                yield from rows
            else:
                yield from ((line, None) for line in block.splitlines())
    else:
        yield from ((line, None) for line in page.splitlines())


class Reader(tk.Frame):
    def __init__(self, parent, *, play_at, jump_to):
        super().__init__(parent, background=palette.paper)
        self.play_at = play_at
        self.jump_to = jump_to
        self.segments = {}
        self.links = []
        self.keyboard_link = None
        self.column_width = 0
        self.text = tk.Text(
            self, bg=palette.paper, fg=palette.ink, insertbackground=palette.ink, selectbackground=palette.soft,
            selectforeground=palette.on_selection, padx=2, pady=8, wrap="word", relief="flat", borderwidth=0,
            font=reading_font(13), spacing2=3, spacing3=3, highlightthickness=0,
            state="disabled", takefocus=True, cursor="xterm", width=1, height=1,
        )
        self.scrollbar = ttk.Scrollbar(self, command=self.text.yview, orient="vertical")
        self.text.configure(yscrollcommand=self._scroll_range)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.text.grid(row=0, column=0, sticky="nsew")
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        styles = {
            "gap": dict(spacing1=9),
            "heading": dict(font=reading_font(16, bold=True), spacing1=13, spacing3=4),
            "subheading": dict(font=ui_font(12, bold=True), spacing1=9, spacing3=3),
            "code": dict(font=mono_font(11)),
            "bullet": dict(lmargin2=18, spacing3=6),
            "quote": dict(foreground=palette.muted, lmargin1=21, lmargin2=21, spacing3=4),
            "remark-kind": dict(font=ui_font(11, bold=True), foreground=palette.accent, spacing1=18, spacing3=2),
            "remark-statement": dict(spacing3=3),
            "remark-scope": dict(font=ui_font(11), foreground=palette.muted, spacing2=1, spacing3=5),
            "remark-quote": dict(font=reading_font(12), lmargin1=16, lmargin2=16, spacing1=5, spacing2=2),
            "remark-source": dict(font=ui_font(10), foreground=palette.muted, lmargin1=16, lmargin2=16, spacing3=5),
            "remark-study": dict(font=ui_font(11), spacing1=6),
            "seek": dict(font=mono_font(10), foreground=palette.accent, underline=True),
            "citation": dict(font=mono_font(10), foreground=palette.accent, underline=True),
            "target": dict(background=palette.soft),
            "keyboard": dict(background=palette.soft, foreground=palette.ink, underline=True),
        }
        for name, options in styles.items():
            self.text.tag_configure(name, **options)
        self.text.tag_bind("link", "<Button-1>", self._click)
        self.text.tag_bind("link", "<Enter>", lambda _: self.text.configure(cursor="hand2"))
        self.text.tag_bind("link", "<Leave>", lambda _: self.text.configure(cursor="xterm"))
        self.text.bind("<Tab>", lambda _: self._tab(1))
        self.text.bind("<ISO_Left_Tab>", lambda _: self._tab(-1))
        self.text.bind("<Shift-Tab>", lambda _: self._tab(-1))
        self.text.bind("<Return>", self._activate)
        self.text.bind("<FocusOut>", lambda _: self._clear_keyboard())
        self.text.bind("<Configure>", lambda event: self._fit_column(event.width))

    def _fit_column(self, width):
        # Leave long lines a comfortable reading width when the window is maximized.
        if self.column_width:
            self.text.tag_configure("column", rmargin=max(0, width - self.column_width - 4))

    def _scroll_range(self, first, last):
        self.scrollbar.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.scrollbar.grid_remove()
        elif not self.scrollbar.winfo_manager():
            self.scrollbar.grid()

    def _clear_keyboard(self):
        self.keyboard_link = None
        self.text.tag_remove("keyboard", "1.0", "end")

    def _tab(self, step):
        if self.keyboard_link is None:
            index = 0 if step == 1 else len(self.links) - 1
        else:
            index = self.keyboard_link + step
        self._clear_keyboard()
        if 0 <= index < len(self.links):
            self.keyboard_link = index
            start, end, _, _ = self.links[index]
            self.text.tag_add("keyboard", start, end)
            self.text.see(start)
        else:
            sibling = self.text.tk_focusNext() if step == 1 else self.text.tk_focusPrev()
            if sibling is not None:
                sibling.focus_set()
        return "break"

    def _activate(self, event=None):
        if self.keyboard_link is not None:
            _, _, action, argument = self.links[self.keyboard_link]
            action(argument)
        return "break"

    def _click(self, event):
        location = self.text.index(f"@{event.x},{event.y}")
        for tag in self.text.tag_names(location):
            if tag.startswith("action-"):
                _, _, action, argument = self.links[int(tag[7:])]
                self._clear_keyboard()
                action(argument)
                break
        return "break"

    def _link(self, label, style, action, argument):
        start = self.text.index("end-1c")
        self.text.insert("end", html.unescape(label), (style, "link", f"action-{len(self.links)}"))
        self.links.append((start, self.text.index("end-1c"), action, argument))

    def _inline(self, line):
        position = 0
        for match in INLINE.finditer(line):
            self.text.insert("end", html.unescape(line[position:match.start()]), ())
            if match["escaped"]:
                self.text.insert("end", match["escaped"], ())
            elif match["time"]:
                self._link(match["time"], "seek", self.play_at, seconds(match["seek"]))
            elif match["segment"]:
                self._link(match["label"], "citation", self.jump_to, match["segment"])
            elif match["strong"]:
                strong = re.sub(r"\\([\\`*_\[\]|#^~=])", r"\1", match["strong"])
                self.text.insert("end", html.unescape(strong), ("strong",))
            else:
                self.text.insert("end", html.unescape(match["code"]), ("code",))
            position = match.end()
        self.text.insert("end", html.unescape(line[position:]), ())

    def show(self, markdown_text):
        header = HEADER.match(markdown_text)
        transcript = header is not None and header[1] == "Transcript"
        family, size = (ui_font, 12) if transcript else (reading_font, 13)
        text_font = family(size)
        metrics = tkfont.Font(root=self, font=text_font)
        self.column_width = round(metrics.measure("abcdefghijklmnopqrstuvwxyz") * 2.8)
        self._fit_column(self.text.winfo_width())
        self.text.configure(font=text_font)
        self.text.tag_configure("strong", font=family(size, bold=True))
        if transcript:
            clock_font = tkfont.Font(root=self, font=mono_font(10))
            self.text.tag_configure("turn", lmargin2=clock_font.measure("00:00 "))
            self.text.tag_configure("turn-hour", lmargin2=clock_font.measure("00:00:00 "))
        self.text.configure(state="normal", cursor="xterm")
        self.text.delete("1.0", "end")
        self.links.clear()
        self.segments.clear()
        self._clear_keyboard()
        paragraph_gap = False
        in_code = False
        for line, style in _page_rows(body(markdown_text), header is not None and header[1] == "Remarks"):
            if style:
                start = self.text.index("end-1c")
                self._inline(line)
                self.text.tag_add(style, start, "end-1c")
                self.text.insert("end", "\n", ())
                continue
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                self.text.insert("end", line + "\n", ("code",))
                continue
            if SOURCE_COMMENT.fullmatch(line):
                continue
            if not line.strip():
                paragraph_gap = True
                continue
            start = self.text.index("end-1c")
            tags = ["gap"] if paragraph_gap and start != "1.0" else []
            paragraph_gap = False
            marker = BLOCK.search(line)
            if marker:
                self.segments[marker[1]] = start
                line = line[:marker.start()]
                clock = INLINE.match(line) if transcript else None
                if clock and clock["time"]:
                    tags.append("turn-hour" if clock["time"].count(":") == 2 else "turn")
            if line.startswith(("# ", "## ", "### ")):
                level, line = line.split(" ", 1)
                tags.append("heading" if len(level) <= 2 else "subheading")
            elif line.lstrip().startswith("> "):
                tags.append("quote")
                line = line.lstrip()[2:]
            elif line.startswith(("- ", "* ")):
                tags.append("bullet")
                line = "•  " + line[2:]
            self._inline(line)
            for tag in tags:
                self.text.tag_add(tag, start, "end-1c")
            self.text.insert("end", "\n", ())
        self.text.tag_add("column", "1.0", "end")
        self.text.configure(state="disabled")
        self.text.yview_moveto(0)

    def focus_segment(self, identifier):
        start = self.segments.get(identifier)
        if start is None:
            return False
        self.text.tag_remove("target", "1.0", "end")
        self.text.tag_add("target", start, f"{start} lineend")
        self.text.see(start)
        return True
