# Lecture Asides

Open **Lecture Asides** from the application menu on the PC. On another Linux machine, run `./launch.sh` from the checkout to open the desktop window. To add it to that computer’s app menu, run `./launch.sh --install-menu` once. The launcher uses the project’s Python environment when present. The window needs Python 3.11+ with Tk.

### Try it in a minute

1. Choose **Open sample lecture**. It loads a 31-second synthetic classroom exchange with prepared notes and two voices, fully offline.
2. In **Remarks**, find the corrected lab deadline and click its transcript citation. The app opens **Transcript** and highlights the instructor’s answer. **Keynotes** gives the short lecture summary.
3. Click the highlighted speaker turn’s timestamp to hear it, or choose **Play** to listen from the beginning. **Full notes** shows the longer explanation.
4. Choose **Materials…** for the sample pendulum deck. Its diagram and prepared page notes are available offline. In **Remarks → Find related material…**, select the remark about uncertainty and open a matching page.

Use **Record lecture** for your microphone or **Import file** for a real video or audio file. Import opens the system GTK file chooser through Zenity, with KDialog available as a fallback. The first selection starts in `~/Videos` when available. Later selections start in the last media folder you used during that session. **Setup** shows which tools are available for local transcription and optional note generation. **Vault options** opens the saved files, switches vaults, or syncs reviewed Markdown. The sample and your lectures are stored in the selected local Obsidian vault.

WhisperX transcribes and distinguishes voices on the computer. Generating notes sends transcript text, anonymous speaker labels, and segment IDs to the OpenAI API. Check your course's recording and external-processing permissions before using either feature in class.

## Start on EndeavourOS

The base CLI needs Python 3.11+, FFmpeg with `ffprobe`, and a PulseAudio or PipeWire-Pulse input for microphone recording. The graphical file picker uses the optional Tk package. For a quick start from this checkout, `python3 -m lecture_asides --help` works with the standard library. The following commands install the CLI and its optional OpenAI client in a project environment.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[notes]'
lecture-asides init
```

Open `~/Documents/Lecture Asides` in Obsidian using **Open folder as vault**. To use another vault, set `LECTURE_ASIDES_VAULT` or put `--vault "/path/to/vault"` before the command. Use a dedicated vault if you plan to sync lecture notes.

In the desktop app, **Vault options → Choose Obsidian vault…** selects where Lecture Asides stores files. Choose **Open in Obsidian** on a transcript, full notes, or keynotes to open that page. If Obsidian hasn’t registered the folder on this device, choose **Open vault manager**, use **Open folder as vault** with the displayed path, then choose **Open note**. **Vault options → Copy Obsidian link** copies a link you can paste into a study plan. On a second device the link works when Obsidian has a vault with the same name and the page has been synced there.

## Folders, slides, and textbooks

Choose **Folders ▾ → New folder…** in the library. Creating a folder while another is selected nests it inside that folder. **New lecture…** asks for a title, an optional course, and a folder. A lecture can have just a deck, just a recording, or both. For an existing lecture, **Folders ▾ → Move lecture to folder…** files it without changing its transcript links.

Open **Materials…** on the lecture at any time. Choose **Add slide deck…** for a PDF or PPTX or **Add textbook…** for a reference. Original files are copied into the vault. Previews render whole pages locally with Poppler and, for PPTX, LibreOffice Impress. Use **Actual size** to read a small axis label or circuit annotation. PowerPoint previews show static slides; animations, audio, and presenter notes are outside the rendered page.

To create study notes, choose **Generate visual notes…**. Slide decks start with the full range selected. Textbooks start with a single page. Adjust the range before confirming which images to send to the OpenAI API. Each uncached page uses one request. **Stop after current page** keeps completed work, and selecting that range again resumes from the missing pages. The notes omit routine slides, identify pages worth revisiting, embed relevant PDF pages alongside explanations of diagrams and charts, and link to the originals. Use the default vision model or set `LECTURE_ASIDES_VISION_MODEL` to a model supporting both image input and Structured Outputs. Previewing and attaching are local operations.

If you start with slides, **Import recording…** or **Record here…** on the lecture adds audio to the same entry. If you start with audio, use **Materials…** before or after transcribing. The CLI also supports creating and recording into an empty lecture.

```sh
lecture-asides folder "Communication systems"
lecture-asides new "Temperature measurement" --folder "Communication systems"
lecture-asides import week-4.mp4 --lecture LECTURE_ID
```

## Capture a lecture

Start the recorder before class and stop it afterward. Once start prints a lecture ID, the recorder runs independently of the terminal.

```sh
lecture-asides record start --course Physics --title "Lab uncertainties"
lecture-asides record status
lecture-asides record stop
lecture-asides list
```

Use `pactl list short sources` to see the microphone source names, then pass `--device SOURCE` to `record start` if the default input is wrong. Closing a terminal works. System sleep interrupts capture. After a crash, `record status` identifies interrupted recordings and `record stop ID` attempts to finalize usable audio.

Before recording, **Check microphone** samples two seconds and displays the peak level. During a recording, choose **Mark moment**, use the configured desktop shortcut, or run `lecture-asides mark`. The mark uses the recording’s audio timeline. After class, open **Marked moments** on the lecture and double-click a time to hear the preceding 15 seconds and highlight the nearby transcript passage. You can replay markers as soon as the recording has been saved, even while waiting for a transcript.

On this PC, **Super+Shift+B** marks the active lecture from any workspace. The Noctalia bar shows the recording time beside the clock and confirms each mark for about three seconds. For another Noctalia 5 / Hyprland desktop, run `python3 integrations/install-desktop.py` from the checkout. Use `--offline` when preparing its configuration before login.

For an existing recording, pick a file or pass its path. The importer extracts the first audio track into a local MP3 and keeps the original file. This works in a terminal without opening Obsidian.

```sh
lecture-asides import --course Physics
lecture-asides import "$HOME/Videos/week-2.mp4" --course Physics --title "Error propagation"
```

## Transcribe and distinguish speakers

Install WhisperX in its own environment so its ML dependencies can use a supported Python. With `uv` installed, create the tool environment and check the command.

```sh
uv tool install --python 3.12 whisperx
whisperx --help
```

Make sure `whisperx` is on PATH in the terminal that launches Lecture Asides. For speaker separation, accept access to the **pyannote Community-1** model on Hugging Face and authenticate on the laptop. The Hugging Face CLI's `hf auth login` (also available via `uvx --from huggingface-hub hf auth login`) stores the credential locally. Initial model downloads need network access and disk space. The app uses CPU/int8 and the Whisper `small` model by default. Set `LECTURE_ASIDES_ASR_MODEL` to another supported model name or local model path when needed. [WhisperX setup](https://github.com/m-bain/whisperX) · [Community-1 access and limitations](https://huggingface.co/pyannote/speaker-diarization-community-1)

Replace `LECTURE_ID` with the ID printed by capture or import.

```sh
lecture-asides queue add LECTURE_ID
lecture-asides queue list
```

During processing the app shows elapsed time, recording length, and the current stage. The speech-recognition percentage counts processed speech segments. Model preparation, word alignment, and speaker identification use an activity bar because the engine supplies no reliable completion percentage for those stages. After a minute without a new engine report, the panel also shows the age of the last update. Completion shows the total elapsed time for your run. First-use model downloads, CPU speed, and speaker separation all affect total time.

In the app, choose **Transcribe… → Queue transcription**. You can close the window, queue another lecture or read the speech transcript while the worker distinguishes speakers. Reopen **Transcription queue** to see progress or cancel a job. The worker runs on this computer while it is awake. On relaunch, the app resumes unfinished jobs from their saved stages. From a terminal, use `lecture-asides queue resume` after an interruption or `lecture-asides queue cancel LECTURE_ID` to stop an attempt.

Speech and alignment are saved separately. If speaker identification fails, **Retry speaker labels** reuses the completed stages and preserves the transcript links in existing notes. For a speech-only job, clear **Distinguish speakers** or pass `--no-diarize` to `queue add`. You can select a completed speech-only job in the queue and choose **Add speaker labels** later. The original `lecture-asides transcribe LECTURE_ID` command still runs synchronously.

In **Transcript**, **Delete transcript…** moves the saved transcript and any edits into this lecture’s local trash. You can keep reading full notes and keynotes and playing the recording. Choose **Restore transcript** on the same tab to bring back the page at its original location and reconnect its citations. The CLI equivalents are `lecture-asides delete-transcript LECTURE_ID` and `lecture-asides restore-transcript LECTURE_ID`. If you previously synced a transcript, an explicit sync including transcripts also syncs its removal. Earlier Git revisions still contain it.

The transcript assigns labels such as **Speaker 1** across that recording. Overlapping voices or a distant laptop microphone can lead to merged or misplaced turns. To produce a plain transcript without the gated diarization model, use `transcribe LECTURE_ID --no-diarize` on the first run. Repeating the command reuses the saved transcript. To try different model or speaker settings later while preserving existing citations, import the lecture's saved MP3 as a new lecture.

## Review speaker names

Open a lecture with a saved transcript and choose **Speaker names…**. Under **Speaker labels**, select a voice to see examples and replay the audio. When a student asks a question and the next voice says “Good question, Matia,” the app can suggest Matia for the student. It also recognizes explicit English self-introductions. Choose **Use suggestion** or type your own display name, then **Save changes**. You can change or clear a name later. Each lecture has its own labels.

If the recognizer heard “Brian” throughout the lecture, use **Name spellings**. Enter **Brian** under **As transcribed** and **Ryan** under **Correct spelling**, then save. This updates matching names in the displayed transcript, full notes, and keynotes, even when speaker labels are unavailable. It also updates a previously accepted label with that spelling. Original speech recognition data, audio, timestamps, and citation links are preserved. Hand-edited Obsidian pages keep their edits and the app shows where it saved the revised drafts. Reviewing names runs locally and works with existing transcripts.

## Generate and review notes

In the desktop app, open **Setup → OpenAI notes**, enter your key in the masked field, and choose **Use for this session**. Close Setup and choose **Generate notes…** for the saved transcript. The key stays in memory for this app session. For the CLI, set `OPENAI_API_KEY` in the local environment before generating notes.

```sh
lecture-asides notes LECTURE_ID
```

This is the paid API step. It uses `gpt-5.4-mini` by default. Set `LECTURE_ASIDES_NOTES_MODEL` to change to another Responses API model that supports Structured Outputs. The whole transcript goes in one request, so later corrections can qualify earlier statements. The selected model's context limit applies. A failed request leaves the transcript available to retry. A successful response is cached locally. [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)

| Vault directory | What you get |
| --- | --- |
| `Transcripts/` | Full timestamped speaker turns and an embedded audio player. A suggested instructor or student role links to that speaker’s own words. If a role is unclear, the app omits it and still saves the cited notes and keynotes. |
| `Notes/` | Detailed topic notes with transcript links for each point. |
| `Keynotes/` | Short, cited summary of the lecture’s main ideas. |
| `Remarks/` | Brief consequential statements about exams, exceptions, corrections, and study advice, with scope, transcript evidence, and replay timestamps. |
| `Notes/Library/` | Folder and lecture indexes. Move a lecture from the app to keep its links and handwritten index content. |
| `Notes/Materials/` | Visual study notes and exact page references for analyzed decks and textbook pages. |
| `Materials/` | Local source documents, converted PDFs, previews, and page analysis caches. |
| `Recordings/` | The local audio for playback and reprocessing. |
| `.lecture-asides/` | Local processing state and cached results for retries. |

A note citation opens the cited transcript paragraph in Obsidian. The optional **Audio Timestamp Player** community plugin also lets you click a transcript timestamp to seek the recording. Speaker roles and summaries are inferences. Replay ambiguous statements before relying on an assessment detail. You can edit the Markdown. If a later export would replace your edits, the app keeps them and prints the location of a separate generated draft. [Audio Timestamp Player](https://community.obsidian.md/plugins/audio-timestamp-player)

For a lecture with older cached notes, **Remarks → Generate remarks…** (or `lecture-asides notes LECTURE_ID --upgrade`) offers a one-time paid update. The pre-upgrade analysis is retained locally. Previously generated or hand-edited Markdown uses the same edit protection as other exports.

From **Remarks**, choose **Find related material…** to look for explicitly mentioned topics in the analyzed pages attached to this lecture. Compare the professor’s words with the page or printed problem number. A topic match identifies possible practice material; the remark supplies whatever exam scope the instructor actually stated.

## Review changes across a course

Give lectures a course name when creating, recording, or importing, or choose **Add course…** on an existing unassigned lecture. After generating notes for two lectures, open **Course changes**. Select an announcement and a statement from another lecture to compare the original quotes and timestamps. The app uses Remarks for newer lectures and Keynotes for older lectures.

To keep a change, choose the statement that applies, identify your section, edit the task, and confirm. **Open in Obsidian** opens the course’s `What changed.md` under `Notes/Courses/`. The course page includes the quotes for review and the tasks you confirm. It travels with ordinary notes sync. Opening it or comparing announcements makes no additional API request.

## Optional private GitHub sync

The **source repository** contains this program. The **vault repository** is a separate private repository you select. GitHub Free supports private repositories. Each sync fetches, merges, and pushes Markdown when you run it. Local copies are usable offline. The remote provides a recoverable version history for the files you include. Keep a separate backup of recordings if you want to recover them as well. [GitHub plans](https://docs.github.com/en/get-started/learning-about-github/githubs-plans#github-free)

1. Create an empty private repository for notes on GitHub, with no initial README. Set a Git author identity on both machines and authenticate the GitHub CLI with `gh auth login`. Git also needs push access via SSH or HTTPS.
2. On the first device, connect the vault to the exact clone URL and explicitly sync after reviewing the notes.

   ```sh
   lecture-asides sync init --remote git@github.com:YOUR-ACCOUNT/lecture-notes.git
   lecture-asides sync run
   ```

3. On the other device, clone the same main branch to an empty vault location, then bind it to the same remote. Point Obsidian and Lecture Asides at that folder.

   ```sh
   git clone --branch main git@github.com:YOUR-ACCOUNT/lecture-notes.git "$HOME/Documents/Lecture Asides"
   lecture-asides sync init --remote git@github.com:YOUR-ACCOUNT/lecture-notes.git
   lecture-asides sync run
   ```

By default the sync includes Markdown under `Notes/`, `Keynotes/`, and `Remarks/`, including folder indexes, visual notes, and quoted lecture excerpts. Use `sync run --include-transcripts` on both devices if the full transcripts should travel too. Once published, prior versions remain in Git history. Playback and original-page previews need the recording or source document on that device. Audio, slide and textbook files, AI caches, credentials, and Obsidian settings stay local. Same-file merge conflicts stop the sync and preserve the local commit for resolution.

## First classroom trial

Use a ten-minute mock lecture with two voices. Include a quietly mentioned grading exception, a student's guess about the deadline, and a later correction from the instructor. Record from across the room. See whether the transcript separates the speakers and whether you can confirm the final deadline from Remarks in under two minutes.

The automated checks use synthetic media, local Git remotes and stand-ins for model inference. Run them from the checkout. To include the window interaction tests, set `LECTURE_ASIDES_GUI_TESTS=1` and use a dedicated graphical test display.

```sh
python3 -m unittest discover -s tests -v
```
