# Lecture Asides

A Linux desktop app for the parts of a lecture that never make it onto the slides. Record a class or import a video, then follow a note back to the exact words and audio that support it. Lectures live in a local folder of Markdown files you can open in Obsidian.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/lecture-asides-light.png">
  <img src="docs/lecture-asides.png" alt="The Pendulum lab open on Remarks. Each speaker’s quote has a replay timestamp and a transcript link.">
</picture>

## Try the sample

The desktop uses **Python 3.11+, Tk, GTK 4 and WebKitGTK 6**. On EndeavourOS and Arch the packages are `python`, `tk`, `python-gobject`, `gtk4`, and `webkitgtk-6.0`. The interface and fonts ship with the app. Clone this repository or download and extract it. Run this in a terminal in the project folder.

```sh
sh launch.sh --sample
```

The sample opens on **Remarks**. A student asks whether their report is due Friday. Click **00:15** next to **Replay** to hear the instructor give the afternoon section until Monday at noon. Click **Transcript** beside it to read the exchange in context. **Materials** opens the accompanying pendulum slides. On later launches, you can reopen the sample from **Add to library** (the + beside the folder filter).

The synthetic 31-second recording, transcript, notes, and slide analysis come with the app. You can read the sample offline without an account, API key, or transcription model. Audio playback uses FFmpeg’s `ffplay` and `ffprobe`, and slide previews use Poppler. To add Lecture Asides to your application menu, run `./launch.sh --install-menu` once.

## Use it for a class

1. Choose **Record lecture** for the laptop mic or **Add to library → Import recording** for an existing recording. For a slides-only lecture, start with **Add to library → New lecture** and choose **Add slides or textbook** to attach a PDF or PowerPoint. You can attach the other source later.
2. After recording, choose **Transcribe recording**. WhisperX runs on your computer. Speaker labels are optional, and you can correct names and spellings after class.
3. Choose **Generate notes** on a lecture with a transcript. **Full notes** organizes the discussion by topic. **Keynotes** is the short version. **Remarks** collects things that are easy to miss, such as a changed deadline or which kind of problem to practise. Each links back to the transcript.
4. To study the slides themselves, open **Materials** and select pages for **Generate visual notes…**. The page image preserves diagrams and equations. **Find related material** in Remarks can then point from something the instructor said to a particular page or problem.

### What leaves the laptop?

Recording, playback, transcription, and PDF previews run locally. WhisperX downloads models on first use. Generating lecture notes sends the transcript text and speaker labels to the OpenAI API. Generating visual notes sends an image for each selected, uncached page. Both use your own API account. Check your course’s recording and external-processing rules before using those features.

The default vault is `~/Documents/Lecture Asides`. Obsidian can open it as a folder, or you can read the pages in the app. Optional GitHub sync copies your study notes to a **separate private repository** when you run it. Recordings and original documents stay on the device.

## Setup and reference

- [Set up recording, transcription, or paid note generation](docs/guide.md#install-the-tools-you-need)
- [Record in the background and mark a moment](docs/guide.md#capture-a-class)
- [Manage the queue and correct speaker names](docs/guide.md#transcribe-and-review-speakers)
- [Organize lectures and work with slides](docs/guide.md#folders-and-materials)
- [Open your notes in Obsidian](docs/guide.md#use-the-vault-in-obsidian)
- [Sync notes between computers](docs/guide.md#sync-markdown-between-computers)
- [Run the tests](docs/guide.md#development)
