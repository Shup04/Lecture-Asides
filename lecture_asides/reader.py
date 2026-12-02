"""A read-only viewer for the Markdown pages exported by Lecture Asides."""

import html
import re
import tkinter as tk


BACKGROUND = "#171513"
TEXT = "#f1ebe4"
MUTED = "#b8aaa0"
ACCENT = "#f2b482"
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


class Reader(tk.Frame):
    def __init__(self, parent, *, play_at, jump_to, font_family):
        super().__init__(parent, background=BACKGROUND)
        self.play_at = play_at
        self.jump_to = jump_to
        self.segments = {}
        self.links = []
        self.keyboard_link = None
        self.text = tk.Text(
            self, bg=BACKGROUND, fg=TEXT, insertbackground=TEXT, selectbackground="#554335",
            selectforeground=TEXT, padx=18, pady=12, wrap="word", relief="flat",
            font=(font_family, 12), spacing2=3, spacing3=3, highlightthickness=0,
            state="disabled", takefocus=True, cursor="xterm", width=1, height=1,
        )
        scrollbar = tk.Scrollbar(
            self, command=self.text.yview, bg="#39332f", troughcolor=BACKGROUND,
            activebackground="#5c4e44", highlightthickness=0, relief="flat", width=10,
        )
        self.text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        styles = {
            "gap": dict(spacing1=8),
            "heading": dict(font=(font_family, 15, "bold"), spacing1=10, spacing3=5),
            "subheading": dict(font=(font_family, 13, "bold"), spacing1=8),
            "strong": dict(font=(font_family, 12, "bold")),
            "code": dict(font="TkFixedFont", foreground=ACCENT),
            "bullet": dict(lmargin2=18),
            "quote": dict(foreground=MUTED, lmargin1=16, lmargin2=16),
            "seek": dict(foreground=ACCENT, underline=True),
            "citation": dict(foreground="#c5d2a5", underline=True),
            "target": dict(background="#43382e"),
            "keyboard": dict(background="#56432f"),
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
        self.text.configure(state="normal", cursor="xterm")
        self.text.delete("1.0", "end")
        self.links.clear()
        self.segments.clear()
        self._clear_keyboard()
        paragraph_gap = False
        in_code = False
        for line in body(markdown_text).splitlines():
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                self.text.insert("end", line + "\n", ("code",))
                continue
            if re.fullmatch(r"<!-- lecture-asides:source:[0-9a-f]{20} -->", line):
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
