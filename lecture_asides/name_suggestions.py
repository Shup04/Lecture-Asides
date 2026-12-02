"""Find reviewable speaker names in explicit English classroom exchanges."""

from collections import defaultdict
import re


_WORD = r"[^\W\d_]+(?:[-'’][^\W\d_]+)*"
_NAME = rf"(?P<name>{_WORD}(?:\s+{_WORD}){{0,2}}?)"
_END = r"(?=\s*(?:$|[,.!?;:…—]|\band\s+I\b))"
_GREETING = r"(?:hi|hello|hey)(?:\s+(?:everyone|everybody|there))?\b[,!.]?\s+"
_INTRO = re.compile(
    rf"^(?:(?:{_GREETING})?(?:my name(?:\s+is|['’]s)|I go by)|{_GREETING}(?:I['’]m|I am))\s+{_NAME}{_END}",
    re.IGNORECASE,
)
_REPLY = re.compile(
    rf"^(?:(?:that['’]s|that is)\s+a\s+)?(?:good|great|excellent)\s+question\s*,?\s+{_NAME}{_END}",
    re.IGNORECASE,
)
_QUESTION = re.compile(r"^(?:why|when|where|how|who|what|which|can|could|will|would|is|are|do|does|did|should)\b",
                       re.IGNORECASE)
_NON_NAMES = set("""
    a about actually again all alright also an and answer any anyone as at because but by can class
    doctor dr every everybody everyone exactly example fine folks for friends from guys here how i
    in indeed is it just me my no nobody not now of okay on one or our people professor really right
    sir so sorry students sure teacher team thank thanks that the their then there this though to
    today uh um we well when which who will with yeah yes you your
""".split())


def _name(match):
    if not match:
        return None
    words = match["name"].split()
    if any(word.casefold() in _NON_NAMES for word in words):
        return None
    # ASR often lowercases a first name. A multiword phrase needs stronger spelling evidence.
    if len(words) > 1 and not all(word[0].isupper() for word in words):
        return None
    return " ".join(word.capitalize() if word.islower() else word for word in words)


def suggest_names(segments):
    """Return tentative names and their citation IDs, suppressing conflicting attributions."""
    findings = {}
    names_by_speaker = defaultdict(set)
    speakers_by_name = defaultdict(set)

    def add(speaker, name, evidence, reason):
        key = name.casefold()
        names_by_speaker[speaker].add(key)
        speakers_by_name[key].add(speaker)
        finding = findings.setdefault((speaker, key), dict(speaker=speaker, name=name, evidence=[], turns=[], reason=reason))
        for segment_id, index in evidence:
            if segment_id not in finding["evidence"]:
                finding["evidence"].append(segment_id)
            if [segment_id, index] not in finding["turns"]:
                finding["turns"].append([segment_id, index])

    previous = None
    for block in segments:
        segment_id = block["id"]
        for index, turn in enumerate(block.get("turns") or [block]):
            location = (segment_id, index)
            speaker, text = turn["speaker"], turn["text"].strip()
            if speaker and speaker != "Unknown":
                if name := _name(_INTRO.match(text)):
                    add(speaker, name, [location], "Self-introduction")
                name = _name(_REPLY.match(text))
                if name and previous:
                    old_location, old = previous
                    old_speaker = old["speaker"]
                    gap = turn["start"] - old["end"]
                    if (old_speaker and old_speaker not in ("Unknown", speaker) and 0 <= gap <= 15
                            and (old["text"].rstrip().endswith("?") or _QUESTION.match(old["text"].lstrip()))):
                        add(old_speaker, name, [old_location, location], "Addressed in the reply to a question")
            previous = location, turn

    return [item for (speaker, name), item in findings.items()
            if len(names_by_speaker[speaker]) == 1 and len(speakers_by_name[name]) == 1]
