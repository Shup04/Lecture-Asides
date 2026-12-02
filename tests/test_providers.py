import json
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from lecture_asides.providers import extract_notes, transcribe
from lecture_asides.__main__ import report_transcription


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
        def run(command, report, separate_speakers):
            self.assertEqual("--diarize" in command, diarize)
            self.assertEqual("--no_align" in command, not diarize)
            self.assertEqual(separate_speakers, diarize)
            self.assertNotIn("--hf_token", command)
            output_dir = Path(command[command.index("--output_dir") + 1])
            (output_dir / "lecture 1.json").write_text(json.dumps({"segments": raw}))
            return 0

        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp, "lecture 1.ogg")
            media.touch()
            with patch("lecture_asides.providers.shutil.which", return_value="/bin/whisperx"), \
                 patch("lecture_asides.providers._run_whisperx", side_effect=run):
                return transcribe(media, diarize=diarize)

    def test_live_progress_reports_segment_coverage_then_untimed_stages(self):
        # The child waits for the first progress callback: parsing a buffer at process
        # exit or failing to flush child stdout would make this test time out.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            acknowledge = root / "progress-received"
            engine = root / "whisperx"
            engine.write_text(f"""#!{sys.executable}
import json, sys, time
from pathlib import Path
assert sys.argv[sys.argv.index('--print_progress') + 1] == 'True'
assert sys.argv[sys.argv.index('--verbose') + 1] == 'False'
print('2026-12-01 12:00:00 - whisperx.transcribe - INFO - Performing transcription...')
print('Progress: 25.25%...')
for _ in range(150):
    if Path({str(acknowledge)!r}).exists():
        break
    time.sleep(.02)
else:
    sys.exit(17)
print('Progress: 25.25%...')
print('Progress: 180%...')
print('warning with private transcript', file=sys.stderr)
print('Progress: 100%...')
print('2026-12-01 12:00:03 - whisperx.transcribe - INFO - Performing alignment...')
print('Progress: 100%...')
print('2026-12-01 12:00:04 - whisperx.transcribe - INFO - Performing diarization...')
out = Path(sys.argv[sys.argv.index('--output_dir') + 1])
(out / 'media.json').write_text(json.dumps({{'segments':[{{'start':0,'end':1,'text':'sample'}}]}}))
""")
            engine.chmod(0o700)
            media = root / "media.mp3"
            media.touch()
            events = []

            def report(stage, percent):
                if percent == 25.25:
                    acknowledge.touch()
                events.append((stage, percent))

            with patch("lecture_asides.providers.shutil.which", return_value=str(engine)):
                transcribe(media, on_progress=report)
            self.assertEqual(events, [("loading", None), ("transcribing", None),
                                      ("transcribing", 25.25), ("transcribing", 100),
                                      ("aligning", None), ("diarizing", None)])

    def test_machine_progress_is_one_flushed_json_message(self):
        output = StringIO()
        with patch.dict("os.environ", LECTURE_ASIDES_PROGRESS="json"), redirect_stderr(output):
            report_transcription("aligning")
            report_transcription("transcribing", 12.5)
        self.assertEqual([json.loads(line.removeprefix("LECTURE_PROGRESS ")) for line in output.getvalue().splitlines()],
                         [{"stage": "aligning", "percent": None}, {"stage": "transcribing", "percent": 12.5}])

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

    def test_unsupported_roles_do_not_block_notes_or_other_speakers(self):
        for role, segments in [
            ({"speaker": "Speaker 1", "role": "instructor", "evidence": ["s0002"]}, SOURCE),
            ({"speaker": "Unknown", "role": "student", "evidence": ["s0001"]},
             [dict(SOURCE[0], speaker="Unknown"), SOURCE[1]]),
            ({"speaker": "Speaker 1", "role": "student", "evidence": ["s9999"]}, SOURCE),
            ({"speaker": "Speaker 1", "role": "student", "evidence": []}, SOURCE),
            ({"speaker": "Professor", "role": "instructor", "evidence": ["s0002"]}, SOURCE),
        ]:
            with self.subTest(role=role):
                result = analysis()
                result["roles"].append(role)
                self.assertEqual(self.extract(result, segments), analysis())
                self.client.responses.create.assert_called_once()

    def test_conflicting_roles_are_omitted_and_repeated_roles_merge_evidence(self):
        segments = [*SOURCE, dict(SOURCE[0], id="s0003")]
        result = analysis()
        result["roles"].extend([
            {"speaker": "Speaker 1", "role": "student", "evidence": ["s0001"]},
            {"speaker": "Speaker 2", "role": "student", "evidence": ["s0002"]},
            {"speaker": "Speaker 1", "role": "student", "evidence": ["s0001", "s0003"]},
        ])
        self.assertEqual(self.extract(result, segments)["roles"], [
            {"speaker": "Speaker 1", "role": "student", "evidence": ["s0001", "s0003"]},
        ])

    def test_sdk_error_does_not_print_request_data(self):
        client = Mock()
        client.responses.create.side_effect = RuntimeError("private transcript contents")
        with self.assertRaises(RuntimeError) as failure:
            extract_notes(SOURCE, client=client)
        self.assertNotIn("private transcript contents", str(failure.exception))
