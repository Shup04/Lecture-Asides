# Lecture Asides

A planned Obsidian command to catch remarks that change what to study or submit. After class, it would add a short list of grading hints, exceptions, common mistakes, and corrections to a lecture note. Each finding would include a short transcript quote and a timestamp you can click to replay the audio.

## Starting point

Use Lecture Companion to record the laptop microphone and transcribe locally with whisper.cpp. Its plugin API exposes `transcript(path)`, which returns text and a start time for each segment. The extension can give segments IDs, ask the OpenAI API to identify consequential remarks across the lecture, then use the cited IDs to look up the original quotes and timestamps. If “this one is on the exam” refers to something on the board, the note should flag that moment for review. [Lecture Companion and its integration API](https://github.com/TonyPeonio/obsidian-lecture-companion#api-for-other-plugins)

## First experiment

Record a ten-minute mock lecture from across the room. Include a quietly mentioned grading exception, a student's guess about the deadline, and the instructor's later correction. Check whether you can find the exception and verify the corrected deadline against the recording in under two minutes.

For real classes, check permission to record and permission to send transcript text to an external service separately. Keep classroom audio and transcripts in the local vault. GitHub can hold the extension, prompts, and synthetic examples.
