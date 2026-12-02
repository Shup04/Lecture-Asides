"""One CPU inference stage. Executed with the Python interpreter that owns WhisperX."""

import ctypes
import json
import os
from pathlib import Path
import signal
import subprocess
import sys


def run(stage, media, source, work):
    import whisperx

    def progress(name, percent=None):
        temporary = work / "progress.tmp"
        temporary.write_text(json.dumps([name, percent]))
        temporary.replace(work / "progress.json")

    audio = whisperx.load_audio(str(media))
    if stage == "speech":
        model = whisperx.load_model(os.environ.get("LECTURE_ASIDES_ASR_MODEL", "small"), "cpu",
                                    compute_type="int8", vad_method="silero")
        progress("transcribing")
        return model.transcribe(audio, batch_size=4,
                                progress_callback=lambda n: progress("transcribing", round(n, 1)))

    checkpoint = json.loads(source.read_text(encoding="utf-8"))
    if stage == "align":
        model, metadata = whisperx.load_align_model(checkpoint["language"], "cpu")
        segments = []
        # Keep each original speech block intact even when alignment splits it into sentences.
        for block in checkpoint["segments"]:
            aligned = whisperx.align([block], model, metadata, audio, "cpu")
            segments.append({"text": block["text"], "start": block["start"], "end": block["end"],
                             "words": aligned["word_segments"]})
        return {"segments": segments}

    from whisperx.diarize import DiarizationPipeline, assign_word_speakers
    model = DiarizationPipeline(device="cpu", token=os.environ.get("HF_TOKEN"))
    return assign_word_speakers(model(audio), checkpoint)


def supervise(stage, media, source, work, parent):
    # This small group leader stays responsive while the model is inside native code.
    # Linux notifies it even if the queue worker is killed, closing the whole stage tree.
    if os.getpgrp() != os.getpid():
        return 1
    signal.signal(signal.SIGTERM, lambda *_: os.killpg(os.getpid(), signal.SIGKILL))
    if ctypes.CDLL(None).prctl(1, signal.SIGTERM, 0, 0, 0) != 0 or os.getppid() != int(parent):
        return 1
    return subprocess.call([sys.executable, __file__, "--infer", stage, media, source, work])


if __name__ == "__main__":
    if sys.argv[1] == "--infer":
        stage, media, source, work = sys.argv[2:]
        output = run(stage, Path(media), Path(source), Path(work))
        (Path(work) / "output.json").write_text(json.dumps(output, ensure_ascii=False), encoding="utf-8")
    else:
        sys.exit(supervise(*sys.argv[1:]))
