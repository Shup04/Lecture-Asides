# Using Lecture Asides

## Install the tools you need

Run `./launch.sh` on Linux with Python 3.11+, Tk, PyGObject, GTK 4 and WebKitGTK 6. The desktop window renders local files and follows your desktop colors, including changes while it is open. Node is only needed to rebuild the interface. A machine without WebKitGTK can use the classic Tk window. To choose it explicitly, run `./launch.sh --classic`.

Open **Settings** beside the vault shortcut to enter an OpenAI key. **Recording and transcription tools** lists the installed tools and setup commands.

| To do this | Install or configure |
| --- | --- |
| Record or import audio and video | FFmpeg with `ffmpeg` and `ffprobe`. For microphone input, use PulseAudio or PipeWire with PipeWire-Pulse. |
| Listen to a recording | `ffplay` from FFmpeg and a working audio output. |
| Pick a media file or document in the desktop app | Zenity or KDialog. The CLI also accepts a media path. |
| Preview a PDF | Poppler with `pdfinfo` and `pdftoppm`. |
| Preview a PowerPoint presentation | LibreOffice with Impress support, plus Poppler. |
| Transcribe a recording | WhisperX. Speaker identification also requires access to the Hugging Face model below. |
| Generate lecture notes or visual notes | The OpenAI Python client and an API key with billing enabled. |
| Sync notes with GitHub | Git and an authenticated GitHub CLI (`gh`), plus push access to a dedicated private repository. |

For the `lecture-asides` terminal command, install the project in a virtual environment from the checkout. Include the `notes` extra if you want the OpenAI client. The launcher will use this environment the next time it opens.

```sh
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install -e '.[notes]'
lecture-asides --help
```

For just the CLI, `python -m pip install -e .` skips the optional client. You can also use `python3 -m lecture_asides` in place of `lecture-asides` from the checkout.

**WhisperX.** Install the transcription engine in its own environment. With `uv` installed, run `uv tool install --python 3.12 whisperx`. Make sure the resulting `whisperx` executable is on your PATH. The default engine runs the Whisper `small` model on the CPU. Initial model downloads need an internet connection and disk space. To use a different model or a local model path, set `LECTURE_ASIDES_ASR_MODEL`. [WhisperX](https://github.com/m-bain/whisperX)

**Speaker labels.** For speaker identification, accept the Community-1 access terms and sign in on the recording computer with `hf auth login` (or `uvx --from huggingface-hub hf auth login`). For a plain transcript, clear **Distinguish speakers** when queuing the recording. [Community-1 model access](https://huggingface.co/pyannote/speaker-diarization-community-1)

**OpenAI key.** In **Settings**, type the key into the masked field and choose **Save key**. Choose **Generate notes** on a lecture with a saved transcript, or generate visual notes under **Materials**. The key entered in the window lasts until the app exits. The CLI reads `OPENAI_API_KEY` from its environment.

## Capture a class

**Record lecture** starts a microphone recording. **Check microphone** samples two seconds and reports the peak level before class. You can close the window once recording has started. Keep the laptop awake and choose **Stop recording** afterward. For an existing video or audio file, choose **Add to library → Import recording**. Import extracts the first audio track to an MP3 and leaves the original file in place.

Choose **Mark moment** when you hear something you want to revisit. After recording, open **Lecture actions → Marked moments** and double-click a time to hear the preceding 15 seconds. If there is a transcript, the app also highlights the nearby passage.

You can control the recorder from another workspace with the CLI.

```sh
lecture-asides record start --course Physics --title "Lab uncertainties"
lecture-asides mark
lecture-asides record status
lecture-asides record stop
lecture-asides list
```

To pick a different microphone, run `pactl list short sources` and add `--device SOURCE` to `record start`. If capture is interrupted, use `record status` and then `record stop LECTURE_ID` to try to finalize the audio. The optional Noctalia 5 and Hyprland integration adds a recording indicator and the **Super+Shift+B** marker shortcut. To install it for your user, run `python3 integrations/install-desktop.py` from the checkout.

## Transcribe and review speakers

Choose **Transcribe recording → Queue transcription**. The queue runs while the computer is awake, even after you close the app. Speech recognition shows a percentage. Model loading, alignment, and speaker identification show activity and elapsed time. The first run can spend time downloading models. Reopen **Transcription queue** to check progress or cancel. Relaunching the app resumes unfinished jobs from the last saved stage.

If speaker identification fails, choose **Retry speaker labels**. If you originally requested plain speech, select the completed job and choose **Add speaker labels**. Both reuse completed stages. To manage jobs in a terminal, replace `LECTURE_ID` with the ID printed by `lecture-asides list`.

```sh
lecture-asides queue add LECTURE_ID --no-diarize
lecture-asides queue list
lecture-asides queue cancel LECTURE_ID
lecture-asides queue resume
```

**Lecture actions → Edit speaker names** lets you replay a voice and give it a name. If someone asks a question and the reply begins “Good question, Matia,” the app may suggest Matia for the questioner. You decide whether to accept it. To fix a repeated transcription error such as “Brian” for “Ryan,” open **Name spellings**, enter both spellings, and save. Original audio, recognition data, and citation targets are preserved.

In **Lecture actions** (the … by the title), **Delete transcript…** moves the transcript to the lecture’s local trash. The recording and existing study notes remain available. **Restore transcript** brings the page and its citations back. The equivalent commands are `lecture-asides delete-transcript LECTURE_ID` and `lecture-asides restore-transcript LECTURE_ID`.

## Folders and materials

Choose **Add to library → New folder** to create a folder, or **Lecture actions → Move to folder** to file the selected lecture. Creating a folder inside the selected folder nests it. Choose **New lecture** under the + beside the folder filter to give a lecture a title, an optional course, and a folder. The same lecture can hold a recording, slides, or both. For example, start with a deck and import the class recording afterward.

```sh
lecture-asides folder "Communication systems"
lecture-asides new "Temperature measurement" --folder "Communication systems"
lecture-asides import week-4.mp4 --lecture LECTURE_ID
```

In **Materials**, choose **Add slide deck…** or **Add textbook…**. The app copies the source into your vault. PDF and PPTX pages are rendered on your computer. **Actual size** helps with small labels. PowerPoint previews show the static slide image and omit animations, audio, and presenter notes.

Choose **Generate visual notes…** and check the selected range before confirming. The initial range covers the whole slide deck or the first page of a textbook. Each uncached page sends one rendered image to the OpenAI API. **Stop after current page** saves completed work. Selecting that range again picks up the missing pages. The resulting note links diagrams, explanations, and printed problem numbers to their source pages.

In **Remarks**, **Find related material** searches the analyzed pages for a topic the instructor mentioned. If the instructor said one question in a chapter will cover thermistors, follow the matching pages for practice. The transcript citation lets you check exactly how narrowly the instructor defined that question.

## Use the vault in Obsidian

The default folder is `~/Documents/Lecture Asides`. Choose **Settings → Choose vault** to select another location. For the CLI, put `--vault "/path/to/vault"` before the command or set `LECTURE_ASIDES_VAULT`.

In Obsidian’s vault manager, choose **Open folder as vault** and select the same folder. Then **Lecture actions → Open in Obsidian** takes you directly to the lecture page you are reading. **Lecture actions → Copy Obsidian link** copies a link you can paste elsewhere. On a second computer, give the vault the same name so portable links resolve there.

| In the vault | Contents |
| --- | --- |
| `Transcripts/` | Speaker turns with timestamps, audio embeds, and links to individual passages. |
| `Notes/`, `Keynotes/`, `Remarks/` | Topic notes, lecture summaries, and brief consequential remarks with supporting quotes. |
| `Notes/Materials/`, `Notes/Library/`, `Notes/Courses/` | Visual study notes, folder indexes, and course pages. |
| `Recordings/`, `Materials/` | Audio, source documents, converted PDFs, previews, and document analysis caches. |
| `.lecture-asides/` | Local library metadata, processing state, and retries. |

You can edit the Markdown. If exporting a correction would overwrite your edits, the app saves the newly generated text as a separate draft. Transcript citations open the corresponding passage in Obsidian. For clickable audio timestamps in Obsidian, install the optional community plugin. [Audio Timestamp Player](https://community.obsidian.md/plugins/audio-timestamp-player)

**Reading remarks.** Scan the takeaways and their scope, then expand a source count to check the wording. A replay timestamp starts the recording at that quote. **Transcript** opens the surrounding conversation and highlights the passage. The desktop reader also groups matching quotes in older Keynotes pages as soon as you open them. This uses the saved Markdown and needs no API call.

In the default workspace, a bullet in **Full notes** or **Keynotes** with three or more timestamps ends with a count. Expand it to jump to any of the cited passages.

**Generating lecture notes.** The app sends the full transcript in a single API request so later corrections can qualify earlier statements. The model’s context limit applies. Successful responses are cached locally. To change models, set `LECTURE_ASIDES_NOTES_MODEL` or `LECTURE_ASIDES_VISION_MODEL`. Both need support for Structured Outputs, and the vision model also needs image input. For older lectures, **Generate notes** on the empty Remarks page (or `lecture-asides notes LECTURE_ID --upgrade`) offers a paid update while retaining the earlier analysis.

**Course changes.** Assign the same course to two lectures and generate their notes. In **Lecture actions → Course changes**, compare announcements side by side with their quotes and timestamps. Choose which statement applies to your section and confirm the task to add it to the course’s `What changed.md`. Comparing the saved statements runs locally.

## Sync Markdown between computers

The program’s source checkout and your personal vault are two separate directories. Use a dedicated private GitHub repository for the vault. Sync runs on demand. It includes Markdown in `Notes/`, `Keynotes/`, and `Remarks/`, which may contain quotations from class.

1. Make an empty private repository on GitHub, without an initial README. On each computer, configure your Git author name and email, sign into the GitHub CLI with `gh auth login`, and make sure Git has push access over SSH or HTTPS.
2. On the computer with your notes, connect the vault and run the first sync. Replace the example URL with your own.

   ```sh
   lecture-asides sync init --remote git@github.com:YOUR-ACCOUNT/lecture-notes.git
   lecture-asides sync run
   ```

3. On the second computer, clone into an unused vault path, point Lecture Asides and Obsidian at that folder, and bind the clone. These commands use the default vault path.

   ```sh
   git clone --branch main git@github.com:YOUR-ACCOUNT/lecture-notes.git "$HOME/Documents/Lecture Asides"
   lecture-asides --vault "$HOME/Documents/Lecture Asides" sync init --remote git@github.com:YOUR-ACCOUNT/lecture-notes.git
   lecture-asides --vault "$HOME/Documents/Lecture Asides" sync run
   ```

Use `sync run --include-transcripts` on both computers if you want full transcript Markdown to travel too. A later sync with that option also publishes transcript removals. Older versions remain in Git history. If both copies edit the same lines, sync stops for you to resolve the Git conflict.

The second device can read synced pages in Obsidian. Recordings, original slides, model caches, local library metadata, and Obsidian settings stay on the source machine. For recovery of the full Lecture Asides library and playable media, back up the entire vault separately, including its hidden files.

## Development

The desktop and CLI share a vault. The GTK window loads the bundled React workspace over a private WebKit URI scheme. The Python controller handles recordings, notes, and the native tools for slides, speaker editing, and sync. [Desktop entry point](../lecture_asides/web_window.py) · [CLI entry point](../lecture_asides/__main__.py)

To edit the interface, use Node 22 or newer with npm. Run these commands from the project root, then restart the desktop. Commit the rebuilt files in `lecture_asides/web_assets/` alongside the source so a new checkout can run offline.

```sh
cd web
npm ci
npm run build
```

The workspace uses Base UI primitives and Tailwind CSS. The design notes explain how to use the system palette and when to show a control. [Interface design notes](../DESIGN.md)

Tests use synthetic recordings, local Git remotes, and stand-ins for model responses.

```sh
python3 -m unittest discover -s tests -v
```

To include window interaction tests, set `LECTURE_ASIDES_GUI_TESTS=1` and run the same command on a dedicated test display. For a manual check, try the sample deadline correction described in the [README](../README.md#try-the-sample).

When reporting a problem, include your Linux distribution, how you launched the app, which step failed, and any error shown. If it also happens with the bundled sample, the steps to reproduce it there are enough.
