import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from lecture_asides.providers import extract_notes, transcribe


SOURCE = [
    {"id": "s0001", "start": 0.0, "end": 1.0, "speaker": "Speaker 1", "text": "Next Monday?"},
    {"id": "s0002", "start": 1.0, "end": 5.0, "speaker": "Speaker 2", "text": "I extended it to Friday."},
]


def analysis():
    return {
        "notes": [{"heading": "Assignment", "points": [
            {"text": "An extension was announced.", "evidence": ["s0002"]}]}],
        "keynotes": [{"kind": "deadline", "text": "The deadline is now Friday.", "evidence": ["s0002"]}],
        "roles": [{"speaker": "Speaker 2", "role": "instructor", "evidence": ["s0002"]}],
    }


class TranscriptionTests(unittest.TestCase):
    def whisperx(self, raw, *, diarize=True):
        def run(command, **kwargs):
            self.assertEqual("--diarize" in command, diarize)
            self.assertEqual("--no_align" in command, not diarize)
            self.assertNotIn("--hf_token", command)
            output_dir = Path(command[command.index("--output_dir") + 1])
            (output_dir / "lecture 1.json").write_text(json.dumps({"segments": raw}))
            return SimpleNamespace(returncode=0)

        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp, "lecture 1.ogg")
            media.touch()
            with patch("lecture_asides.providers.shutil.which", return_value="/bin/whisperx"), \
                 patch("lecture_asides.providers.subprocess.run", side_effect=run):
                return transcribe(media, diarize=diarize)

    def test_mid_sentence_turns_and_recurring_voice(self):
        raw = [
            {"start": 1.0, "end": 7.0, "speaker": "A", "text": "Monday? Actually, Friday.",
             "words": [
                 {"word": "Monday?", "speaker": "B", "start": 1.0},
                 {"word": "Actually,", "speaker": "A", "start": 2.2},
                 {"word": "Friday.", "speaker": "A", "start": 4.0}]},
            {"start": 7.4, "end": 9.0, "speaker": "B", "text": "Thanks."}]
        turns = self.whisperx(raw)
        self.assertEqual([s["speaker"] for s in turns], ["Speaker 1", "Speaker 2", "Speaker 1"])
        self.assertEqual([s["text"] for s in turns], ["Monday?", "Actually, Friday.", "Thanks."])
        self.assertEqual([s["id"] for s in turns], ["s0001", "s0002", "s0003"])
        self.assertEqual(turns[0]["end"], turns[1]["start"])
        self.assertEqual(turns[0]["end"], 2.2)

    def test_plain_transcript_and_missing_word_times(self):
        seg = {"start": 1, "end": 3, "text": "Monday? No.", "speaker": "A",
               "words": [{"word": "Monday?", "speaker": "A"}, {"word": "No.", "speaker": "B"}]}
        for diarize in (True, False):
            with self.subTest(diarize=diarize):
                result, = self.whisperx([seg], diarize=diarize)
                self.assertEqual(result["speaker"], "Unknown")
                self.assertEqual(result["text"], seg["text"])

    def test_no_speech(self):
        with self.assertRaisesRegex(ValueError, "no speech"):
            self.whisperx([])


class NotesTests(unittest.TestCase):
    def extract(self, document, segments=SOURCE):
        self.client = Mock()
        self.client.responses.create.return_value = SimpleNamespace(status="completed", output_text=json.dumps(document))
        return extract_notes(segments, client=self.client, model="test-model")

    def test_whole_lecture_and_linked_evidence(self):
        self.assertEqual(self.extract(analysis()), analysis())
        request = self.client.responses.create.call_args.kwargs
        self.assertFalse(request["store"])
        self.assertTrue(request["text"]["format"]["strict"])
        self.assertEqual(request["model"], "test-model")
        self.assertEqual([s["id"] for s in json.loads(request["input"])], ["s0001", "s0002"])

    def test_ungrounded_keynote_is_rejected(self):
        result = analysis()
        result["keynotes"][0]["evidence"] = ["s9999"]
        with self.assertRaisesRegex(ValueError, "source"):
            self.extract(result)

    def test_speaker_roles_require_own_utterances(self):
        for role, segments in [
            ({"speaker": "Speaker 1", "role": "instructor", "evidence": ["s0002"]}, SOURCE),
            ({"speaker": "Unknown", "role": "student", "evidence": ["s0001"]},
             [dict(SOURCE[0], speaker="Unknown"), SOURCE[1]]),
        ]:
            with self.subTest(role=role):
                result = dict(analysis(), roles=[role])
                with self.assertRaisesRegex(ValueError, "attribution"):
                    self.extract(result, segments)

    def test_sdk_error_does_not_print_request_data(self):
        client = Mock()
        client.responses.create.side_effect = RuntimeError("private transcript contents")
        with self.assertRaises(RuntimeError) as failure:
            extract_notes(SOURCE, client=client)
        self.assertNotIn("private transcript contents", str(failure.exception))
