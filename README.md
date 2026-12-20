<p align="center">
  <img src="docs/mascot.png" alt="Centrifugue mascot: a centrifuge flinging out four audio stems" width="160" height="160">
</p>

<h1 align="center">Centrifugue</h1>

<p align="center">
  <strong>AI-Powered Audio Stem Separation for YouTube</strong>
</p>

Centrifugue is a browser extension that extracts audio stems (vocals, drums, bass, other) from YouTube videos using [Demucs](https://github.com/facebookresearch/demucs), a state-of-the-art AI model from Meta.

## Requirements

- macOS (Apple Silicon recommended for GPU acceleration)
- Firefox, Zen Browser, or Google Chrome
- Python 3.10+
- [Homebrew](https://brew.sh) (for installing dependencies)

## Installation

### 1. Clone and Install Dependencies

```bash
git clone https://github.com/yourusername/centrifugue.git
cd centrifugue
./install.sh
```

This will:
- Check/install required dependencies (yt-dlp, ffmpeg)
- Create a Python virtual environment
- Install Demucs and its dependencies
- Configure native messaging hosts for all browsers

### 2. Load the Extension

#### Firefox / Zen Browser

**Permanent install (recommended — survives browser restarts)**

```bash
./build-xpi.sh
```

1. Open `about:config` and set `xpinstall.signatures.required` to `false`
   (this add-on is not signed by Mozilla, so the browser will otherwise reject it)
2. Open `about:addons`
3. Click the gear icon → **Install Add-on From File...**
4. Select `dist/centrifugue-firefox.xpi`

**Temporary install (cleared when the browser restarts)**

1. Open Firefox or Zen Browser
2. Go to `about:debugging#/runtime/this-firefox`
3. Click "Load Temporary Add-on"
4. Navigate to the `extension-firefox` folder
5. Select `manifest.json`

> **Note:** Build the `.xpi` with `./build-xpi.sh` rather than zipping the folder by
> hand. The archive must be rooted at `manifest.json`; zipping the `extension-firefox`
> directory itself nests everything one level down and the browser rejects the result
> with "this add-on appears to be corrupt."

#### Google Chrome

1. Open Chrome and go to `chrome://extensions`
2. Enable **Developer mode** (toggle in top right)
3. Click **Load unpacked**
4. Navigate to the `extension-chrome` folder
5. Go to a YouTube video and click the floating 🎵 button
6. A setup overlay will appear with a Terminal command - click **Copy** and run it
7. Reload the page

> **Note:** Chrome requires a one-time setup because unpacked extensions get a unique ID. The extension detects this and shows the setup instructions automatically.

## Configuration

Settings live in `~/.centrifugue/config.json`, created with defaults on first
run. To change the output folder, open the extension popup, expand
**Settings**, and click **Choose Folder...** — a native folder chooser opens
and the selection is saved for you.

The chooser is opened by the native host rather than the extension, because a
browser extension can never see an absolute filesystem path. Opening it takes
focus, which closes the popup; the choice is still saved, and a notification
confirms it. Reopen the popup to see the new path.

```json
{
  "output_dir": "~/Downloads",
  "naming": { "style": "lowercase_ascii", "max_length": 80 },
  "write_info_json": true,
  "midi": { "enabled": true, "stems": ["bass", "vocals", "other", "guitar", "piano"] },
  "tab": { "enabled": true, "guitar_tuning": "standard", "bass_tuning": "standard" }
}
```

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `output_dir` | string | `~/Downloads` | Where song folders are written. `~` is expanded. |
| `naming.style` | string | `lowercase_ascii` | Folder naming style. Only this value is supported today. |
| `naming.max_length` | int | `80` | Maximum folder-name length before truncation. |
| `write_info_json` | bool | `true` | Set to `false` to skip the `info.json` sidecar. |
| `cookies_from_browser` | string | `auto` | Where yt-dlp reads YouTube cookies. `auto` scans Firefox-family profiles and picks the one with a signed-in session; or give any yt-dlp spec, e.g. `chrome` or `firefox:/path/to/profile`. |
| `midi.enabled` | bool | `true` | Write a `.mid` beside each pitched stem. See [MIDI for each stem](#midi-for-each-stem). |
| `midi.stems` | string[] | `bass`, `vocals`, `other`, `guitar`, `piano` | Which stems to transcribe. `drums` is never transcribed. |
| `midi.params` | object | see [MIDI for each stem](#midi-for-each-stem) | Basic Pitch settings per stem. |
| `tab.enabled` | bool | `true` | Write a Guitar Pro `.gp5` beside each guitar and bass stem. See [Guitar Pro tabs](#guitar-pro-tabs). |
| `tab.stems` | string[] | `guitar`, `other`, `bass` | Which stems may get a tab. `other` is used only when there is no `guitar` stem. |
| `tab.guitar_tuning` | string | `standard` | Tuning preset for guitar tabs. Also in the popup's Settings. |
| `tab.bass_tuning` | string | `standard` | Tuning preset for bass tabs. Also in the popup's Settings. |
| `tab.grid` | int | `16` | Finest note value: `4`, `8`, `16` or `32`. |
| `tab.triplets` | bool | `false` | Write a beat as an eighth-note triplet when its notes fit one better. |
| `tab.max_stretch` | int | `4` | Widest chord, in frets, before a fingering is avoided. |
| `tab.weights` | object | see [Guitar Pro tabs](#guitar-pro-tabs) | What the fingering search prefers. |
| `max_paused_jobs` | int | `2` | Most conversions that may be paused at once. A paused job stays in memory (including GPU memory), so this is capped deliberately. `0` disables pausing. |

### Queue

Songs are appended to a queue and converted one at a time. Add as many as you
like — there is no need to wait for the current one to finish.

The queue is visible and controllable from both the extension popup and the
floating menu on YouTube. Each entry shows its status and offers **Pause**,
**Resume**, and **Remove**.

- **Pausing** the running conversion freezes it and starts the next song. The
  paused job keeps every bit of its progress — a run nine minutes in resumes
  nine minutes in, not from scratch.
- **Resuming** puts the job back in line; it continues the moment the slot is
  free.
- The queue keeps moving with the browser closed: each worker starts the next
  song as it exits.

Paused jobs do not survive a reboot, and a frozen job still holds its RAM and
GPU memory — which is what `max_paused_jobs` guards against.

A missing or malformed config falls back to the defaults rather than failing a
download.

### Output layout

Each song gets one folder, named from a normalized slug of the video title.
Stems are named by stem type:

```
~/Downloads/rockhard_foolio/
├── vocals_157bpm_C#min.flac
├── drums_157bpm_C#min.flac
├── bass_157bpm_C#min.flac
├── vocals_157bpm_C#min.mid
├── bass_157bpm_C#min.mid
├── bass_157bpm_C#min.gp5
├── rockhard_foolio.gp5
├── vocals.alc
├── drums.alc
├── bass.alc
├── rockhard_foolio.als
└── info.json
```

The `_157bpm_C#min` tail, the `.alc` clips and the `.als` come from key/BPM
detection; see [Key and BPM detection](#key-and-bpm-detection). The `.mid`
files are each stem's notes; see [MIDI for each stem](#midi-for-each-stem).
The `.gp5` files are tabs; see [Guitar Pro tabs](#guitar-pro-tabs). All can
be turned off.

Re-downloading the same song with the **same** genre and quality replaces the
folder. A **different** genre or quality creates a separate
`rockhard_foolio_rock_ultra/` so variants coexist. A folder without a readable
`info.json` is never overwritten.

MP3-only downloads honour `output_dir` but create no folder and no `info.json`.

### Using stems in Ableton Live

Set the output folder to `~/Music/Ableton/User Library/Centrifugue`. The User
Library is already a Place in Live's browser, so new song folders appear while a
project is open — no restart and no manual rescan. Stems are published
atomically (assembled in a hidden temp folder, then moved into place in one
operation), so Live never sees a half-written folder.

FLAC — the Ultra preset's output format — requires Live 11 or newer.

### Key and BPM detection

Every render is analysed after separation and the result delivered three ways:

| Where | What you get | Read by |
|-------|--------------|---------|
| Filename | `vocals_124bpm_Fmin.flac` | You, in Finder and Live's browser |
| Audio metadata | `BPM`/`INITIALKEY` (FLAC), `TBPM`/`TKEY` (MP3) | Rekordbox, Serato, Mixed In Key, Finder |
| `<stem>.alc` | A Live Clip that warps the stem to *your* project's tempo | Ableton Live 11/12 |
| `<folder>.als` | A Live Set already at the detected tempo, one warped track per stem | Ableton Live 11/12 |

Analysing *after* separation is the point: beat tracking on an isolated
`drums` stem is far more reliable than on a full mix, and the key is taken
from `bass` + `other` with percussion excluded, which leaves a much cleaner
chroma. Detection adds a few seconds to a job that already takes minutes.

Open the generated `.als` and Live starts at the detected tempo with each stem
on its own warped track, so the stems line up with the grid immediately.

To pull stems into a project you already have open, drag the **`.alc`**, not
the audio file. Live reads no tempo from a filename, a metadata tag or a
sibling `.als` — dropped a bare audio file, it runs its own estimate on each
file separately. That estimate is unreliable on anything without strong
transients, so two stems cut from one song routinely import at two different
tempos and drift apart. A `.alc` hands Live our warp markers instead: every
stem from one render carries identical markers, and the clip follows whatever
tempo the project is already at rather than imposing its own.

This assumes the song starts on a downbeat at 00:00 and holds one tempo
throughout. A track with a lead-in imports at the right tempo but offset from
the grid; nudge the clip's start marker once and it stays put.

Tempo is octave-folded into 70–180 BPM by default (`analysis.tempo_min` /
`analysis.tempo_max`). Detection is a *guess*: `info.json` records a
confidence for both values, and a low one usually means genuinely ambiguous
material — rubato playing, or a half/double-time feel that is defensible
either way. Check `analysis.bpm_confidence` before trusting a number blindly.

Writing Ableton `.asd` sidecars is **not** supported. An `.asd` is a
serialised object graph with its own type dictionary rather than a flat
record, and a malformed one makes Live mis-warp silently instead of failing
loudly. The `.alc` and `.als` carry the same warp markers in a form that can
be verified, so they are used instead. Centrifugue can still *read* `.asd`
warp markers (`centrifugue_ableton.read_warp_markers`).

### Analysing folders separated earlier

Folders rendered before detection existed can be backfilled:

```bash
# every folder in output_dir
python3 native-host/centrifugue_host.py analyze

# specific folders, or a preview of what would change
python3 native-host/centrifugue_host.py analyze ~/Music/Ableton/Centrifugue/foo
python3 native-host/centrifugue_host.py analyze --dry-run
```

Already-analysed folders are skipped unless you pass `--force`. Re-running is
safe: the filename suffix is replaced rather than appended, and any `.asd`
Live wrote is renamed alongside its audio so the analysis is not orphaned.
A stem's `.mid` is renamed with it too, and the ones `info.json` records
are written again if the tempo changed (a `.mid` you put there yourself is
never rewritten). The same goes for `.gp5` tabs, each in the tuning it was
written in. `--no-rename`, `--no-tags`, `--no-als`, `--no-midi` and
`--no-tab` narrow what gets written.

### MIDI for each stem

After key/BPM detection, each pitched stem is transcribed to a `.mid` beside
it by Spotify's [Basic Pitch](https://github.com/spotify/basic-pitch):
`bass_124bpm_Fmin.flac` gets `bass_124bpm_Fmin.mid`. Drums are skipped, since
Basic Pitch hears pitch, not hits. It adds seconds, not minutes: about 17
seconds for three stems of a two-and-a-half-minute song.

The file is written at the detected tempo, the same one the stem's `.alc`
warps to. Drop the `.alc` and the `.mid` at the same position in a Live Set
and the notes sit on the audio at any project tempo. With no detected tempo
the file is written at 120 BPM: the notes are still at the right second, but
they will not follow a warped clip. `info.json` says which happened
(`midi.tempo_source`).

It is a transcription, not a score: expect ghost notes on dense material.
Pitch bends are written for a bend range of 2 semitones.

The vocal file comes in two layouts. Choose one in the extension popup under
**Settings → Vocal MIDI**:

- **Bend every note** (the default) keeps a bend curve for every note. MIDI
  has one bend per channel, so Basic Pitch writes such a file as one track
  per pitch: 18 of them on the vocal this was measured on.
- **Single track** writes one track, which is easier to put on one
  instrument. Notes that overlap lose their bends (about 4 in 10 on that
  vocal).

The choice is saved as `midi.params.vocals.multiple_pitch_bends` in
`~/.centrifugue/config.json` and is used from the next job on, whichever
button starts it. To redo a folder separated earlier, run the `midi`
command below with `--force`.

| Stem | Settings that differ from Basic Pitch's defaults |
|------|--------------------------------------------------|
| `bass` | `maximum_frequency` 400 Hz, `minimum_note_length` 180 ms, `melodia_trick` on |
| `vocals` | `multiple_pitch_bends` on (one track per pitch), unless Single track is chosen |
| `other`, `guitar`, `piano` | none |

Override any of them per stem in `~/.centrifugue/config.json`:

```json
"midi": {
  "enabled": true,
  "stems": ["bass", "vocals", "other"],
  "params": {
    "bass": { "maximum_frequency": 300, "minimum_note_length": 200 },
    "other": { "onset_threshold": 0.6 }
  }
}
```

Accepted settings: `onset_threshold` and `frame_threshold` (between 0 and
1; higher means fewer notes), `minimum_note_length` (milliseconds),
`minimum_frequency` and `maximum_frequency` (Hz, or `null` for no limit),
`multiple_pitch_bends` and `melodia_trick` (true/false). A value that does
not fit is ignored on its own and the default is used.

Basic Pitch runs in its own environment, `venv-basicpitch`, which
`install.sh` creates with Python 3.11 (or 3.10; through `uv` when neither
is installed). MIDI can never cost you the stems: if it is turned off, not
installed, or fails, the job finishes as usual and `info.json` records why
under `midi.reason`.

To add MIDI to folders separated earlier:

```bash
# every folder in output_dir
python3 native-host/centrifugue_host.py midi

# specific folders, or a preview of what would be written
python3 native-host/centrifugue_host.py midi ~/Music/Ableton/Centrifugue/foo
python3 native-host/centrifugue_host.py midi --dry-run
```

A stem that already has a `.mid` is left alone, so this fills in what is
missing; `--force` transcribes everything again. The tempo comes from the
folder's `info.json`, so run `analyze` first on a folder that has never
been analysed.

### Guitar Pro tabs

Each guitar and bass stem also gets a tab: `bass_124bpm_Fmin.flac` gets
`bass_124bpm_Fmin.gp5`, and the folder gets one more file named after it,
`rockhard_foolio.gp5`, with all the tab tracks together. They open in Guitar
Pro 8 (and in TuxGuitar, MuseScore and anything else that reads GP5) at the
detected tempo, in the tuning you chose, with a string and fret for every
note and bends where the audio has them. Nothing leaves your machine.
The song's title goes in the file as far as GP5 can hold it (Western
European characters only); otherwise the folder's name does.

Which stems get one:

- `guitar`, when the song was split with **6 Stems**.
- `other`, when there is no `guitar` stem. In the four-stem modes `other`
  is everything that is not vocals, drums or bass, so the tab can pick up
  keyboards too; `info.json` carries a warning saying so. Use 6 Stems for
  a guitar tab worth reading.
- `bass`, as a bass track.

The notes are the ones Basic Pitch hears for the `.mid`, so a tab costs
about a second on top of [MIDI](#midi-for-each-stem), and it is a
transcription to correct, not a finished score: rhythm is snapped to
sixteenth notes in 4/4 with the first downbeat at 0:00, there is one voice,
and the only articulation written is the bend. Slides, hammer-ons, palm
mutes and let-ring are not detected.

#### Tuning

Pick the tuning in the extension popup under **Settings → Guitar Pro tab
tuning**; it is used from the next job on.

| Preset | Strings, low to high |
|--------|----------------------|
| `standard` (guitar) | E A D G B E |
| `drop_d` | D A D G B E |
| `d_standard` | D G C F A D |
| `drop_c` | C G C F A D |
| `drop_b` | B F# B E G# C# |
| `b_standard_7` | B E A D G B E (7 strings) |
| `standard` (bass) | E A D G |
| `bass_drop_d` | D A D G |
| `bass_5_string` | B E A D G |

A note below the lowest string cannot be written and is dropped; the count
is in `info.json` (`dropped_note_count`). When a stem keeps going below the
tuning, `info.json` also names the preset that would reach those notes
(`suggested_tuning`). It is a suggestion only: rewrite the folder's tabs in
it with the command below.

#### Playing along with the stem

GP5 files cannot hold audio. In Guitar Pro 8, open the `.gp5`, choose
**Track → Add Audio File…** and pick the stem beside it; the audio starts
at bar 1, where the tab does.

The tab is laid out at the detected tempo, but a GP5 file can only store a
whole number, so 143.55 BPM is written as 144 and the score runs that much
fast against the audio: two thirds of a second by the end of a
three-and-a-half-minute song. `info.json` has both figures
(`tab.tempo_used`, `tab.tempo_in_file`). Guitar Pro's sync points, the
markers above the audio track's waveform, are for pulling a bar back onto
the recording.

#### Tabs for folders separated earlier, or in another tuning

```bash
# every folder in output_dir
python3 native-host/centrifugue_host.py tab

# one folder; a preview of what would be written
python3 native-host/centrifugue_host.py tab ~/Music/Ableton/Centrifugue/foo
python3 native-host/centrifugue_host.py tab --dry-run

# one song in drop B with a five-string bass, replacing its tabs
python3 native-host/centrifugue_host.py tab --force \
  --tuning drop_b --tuning bass_5_string ~/Music/Ableton/Centrifugue/foo

# only the bass
python3 native-host/centrifugue_host.py tab --force --stem bass
```

A stem that already has a `.gp5` is left alone unless you pass `--force`.
`--tuning` takes a preset from the table; the name says whether it is for
guitar or bass, and `standard` sets both. Without it the tunings from
Settings are used, also when `--force` replaces a tab that was written in
another one. `--stem` takes `guitar`, `other` or `bass`; naming `other`
tabs it even when the folder has a guitar stem. The tempo comes from the
folder's `info.json`, so run `analyze` first on a folder that has never
been analysed. Without a detected tempo no tab is written at all: bars at a
guessed tempo would not be a tab.

#### Fine-tuning

```json
"tab": {
  "enabled": true,
  "stems": ["guitar", "other", "bass"],
  "guitar_tuning": "drop_d",
  "bass_tuning": "standard",
  "grid": 16,
  "triplets": false,
  "max_stretch": 4,
  "weights": { "shift": 1.0, "high_fret": 0.2, "open_string": 0.0, "string_cross": 0.3 }
}
```

The same note can be played in several places on the neck. The fingering is
the cheapest path through the whole song, and the weights are what it
costs: `shift` per fret the hand moves between notes, `high_fret` per fret
of height on the neck, `string_cross` per string crossed, `open_string` per
open string (negative favours them). Raise `high_fret` to keep the tab near
the nut; raise `shift` to keep it in one position. A chord wider than
`max_stretch` frets costs 100 for each fret over, far more than the other
terms, so with these weights it appears only where the chord cannot be
played any narrower. A value that does not fit is ignored on its own and
the default is used.

Tabs are written by [PyGuitarPro](https://github.com/Perlence/PyGuitarPro)
in `venv-basicpitch`. Like MIDI, they can never cost you the stems: turned
off, not installed, or failing, the job finishes as usual and `info.json`
records why under `tab.reason`.

## `info.json` reference

Every song folder gets an `info.json` describing how the stems were produced.
Keys are always present; unavailable values are `null` rather than omitted.

| Key | Type | Description |
|-----|------|-------------|
| `schema_version` | int | Sidecar format version. Currently `1`. |
| `song.title` | string | Original video title, unmodified. |
| `song.slug` | string | Normalized name used for the folder. |
| `song.url` | string | Source URL. |
| `song.video_id` | string\|null | YouTube video id, `null` if not parsed. |
| `song.duration_seconds` | float\|null | Source audio duration. |
| `separation` | object\|null | Present for stem jobs. |
| `separation.genre_mode` | string | `full`, `hiphop`, `rock`, or `sixstem`. |
| `separation.quality_preset` | string | `fast`, `balanced`, or `ultra`. |
| `separation.stems` | string[] | Stem keys produced. |
| `separation.models` | object[] | Model chain, in the order it ran. |
| `separation.models[].stage` | string | `vocals`, `instruments`, or `all` (one model produced every stem). |
| `separation.models[].kind` | string | `mel-band-roformer`, `bs-roformer` or `demucs`. |
| `separation.models[].name` | string | Model identifier: the checkpoint that actually ran, e.g. `vocals_mel_band_roformer.ckpt`, or a Demucs model name. |
| `separation.models[].shifts` | int\|null | Demucs shift passes. |
| `separation.models[].overlap` | float\|null | Demucs overlap. |
| `audio.format` | string | Container/extension, e.g. `flac`. |
| `audio.codec` | string | Codec name. |
| `audio.sample_rate` | int\|null | Sample rate in Hz. |
| `audio.channels` | int\|null | Channel count. |
| `audio.bit_depth` | int\|null | `null` for lossy formats. |
| `files[].stem` | string | Stem key. |
| `files[].filename` | string | Filename within the folder. |
| `files[].bytes` | int | File size in bytes. |
| `timing.started_at` | string | UTC ISO-8601, `Z` suffix. |
| `timing.completed_at` | string | UTC ISO-8601, `Z` suffix. |
| `timing.download_seconds` | float\|null | Time spent in yt-dlp. |
| `timing.separation_seconds` | float\|null | Time spent in the models. |
| `timing.total_seconds` | float | Wall-clock total for the job. |
| `environment.centrifugue_version` | string | Centrifugue version. |
| `environment.python` | string | Interpreter version. |
| `environment.platform` | string | OS-release-architecture. |
| `environment.device` | string\|null | `mps`, `cuda`, or `cpu`. |
| `environment.demucs` | string\|null | Installed Demucs version. |
| `environment.audio_separator` | string\|null | Installed audio-separator version. |
| `environment.torch` | string\|null | Installed torch version. |
| `environment.yt_dlp` | string\|null | yt-dlp version. |
| `analysis` | object\|null | Present when key/BPM detection ran. |
| `analysis.bpm` | float\|null | Detected tempo, octave-folded. |
| `analysis.bpm_confidence` | float | 0–1. Agreement between two independent estimates, scaled by how rhythmic the material is. |
| `analysis.key` | string\|null | e.g. `Fmin`, `F#maj`. Sharps, never flats. |
| `analysis.camelot` | string\|null | Camelot wheel notation, e.g. `4A`. |
| `analysis.mode` | string\|null | `major` or `minor`. |
| `analysis.key_confidence` | float | 0–1. Margin over the runner-up key. |
| `analysis.bpm_source` | string\|null | Stem the tempo was read from. |
| `analysis.key_sources` | string[] | Stems the key was read from. |
| `analysis.live_set` | string\|null | Generated `.als` filename. |
| `analysis.live_clips` | array\|null | Generated `.alc` filenames, one per stem. |
| `midi` | object | Always present for stem jobs, with every key below. |
| `midi.enabled` | bool | The `midi.enabled` setting when the job ran. |
| `midi.reason` | string\|null | Why no file was written (`disabled in config`, the venv is missing, the worker's error). `null` when at least one was. |
| `midi.backend` | string\|null | `basic-pitch`; `null` when disabled. |
| `midi.basic_pitch` | string\|null | Installed Basic Pitch version. |
| `midi.tempo_used` | float\|null | Tempo written into the files. |
| `midi.tempo_source` | string\|null | `analysis` (the detected BPM) or `default` (120, nothing detected). |
| `midi.files[].stem` | string | Stem the file was transcribed from. |
| `midi.files[].filename` | string | The `.mid`, beside the stem. |
| `midi.files[].note_count` | int | Notes in the file. |
| `midi.files[].params` | object | The full set of Basic Pitch settings used. |
| `midi.failed[]` | object[] | `stem` and `error` for each stem that could not be transcribed. |
| `tab` | object | Always present for stem jobs, with every key below. |
| `tab.enabled` | bool | The `tab.enabled` setting when the job ran. |
| `tab.reason` | string\|null | Why no tab was written (`disabled in config`, `no guitar or bass stems`, no tempo, the venv or PyGuitarPro is missing, the worker's error). `null` when at least one was. |
| `tab.backend` | string\|null | `pyguitarpro`; `null` when disabled. |
| `tab.pyguitarpro` | string\|null | Installed PyGuitarPro version. |
| `tab.tempo_used` | float\|null | Detected tempo the notes were laid out at. |
| `tab.tempo_in_file` | int\|null | Tempo stored in the files: `tempo_used` rounded. |
| `tab.grid` | int\|null | Finest note value used. |
| `tab.triplets` | bool\|null | Whether triplet beats were allowed. |
| `tab.files[].stem` | string | Stem the tab was written from. |
| `tab.files[].filename` | string | The `.gp5`, beside the stem. |
| `tab.files[].tuning` | string | Tuning preset it was written in. |
| `tab.files[].note_count` | int | Notes in the tab. |
| `tab.files[].dropped_note_count` | int | Notes the instrument cannot play: below or above its range in this tuning, or one more than a chord can hold. |
| `tab.files[].bend_count` | int | Notes written with a bend. |
| `tab.files[].suggested_tuning` | string\|null | A preset that would reach the stem's low notes, when the one used does not. |
| `tab.combined` | string\|null | The `.gp5` holding every tab track. |
| `tab.failed[]` | object[] | `stem` and `error` for each stem that got no tab. |
| `tab.warnings[]` | object[] | `stem` and `message`: `other` standing in for guitar, a tuning that is too high. `stem` is `null` when the all-tracks file could not be written. |

## Features

- **One-Click MP3 Download** - Extract audio from any YouTube video
- **AI Stem Separation** - Split audio into individual stems using Demucs and RoFormer models
- **Genre Modes**:
  - **Full** - All 4 stems (vocals, drums, bass, other)
  - **Hip Hop** - Vocals + Beat (combined instrumental)
  - **Rock** - Vocals, Drums, Bass
  - **6 Stems** - Vocals, drums, bass, guitar, piano, other; see
    [6 Stems](#6-stems)
- **Quality Presets**:
  - **Fast** (~2 min) - Quick processing (htdemucs)
  - **Detailed** (~4 min) - Higher quality separation (fine-tuned htdemucs_ft)
  - **Ultra** (~6 min) - Best quality: RoFormer vocal separation +
    Demucs instrument split, lossless FLAC output
- **MIDI for Each Stem** - Bass, vocals and the other pitched stems are
  transcribed to `.mid` files that line up with the audio in Ableton Live
- **Guitar Pro Tabs** - Guitar and bass stems become `.gp5` tabs with
  fingerings, your tuning and bends
- **Floating Button** - Access directly from YouTube without opening the extension
- **Background Processing** - Continue browsing while stems are extracted
- **Real-time Progress** - See actual Demucs progress, not just estimates
- **Apple Silicon Optimized** - Uses MPS GPU acceleration on M1/M2/M3 Macs

## Usage

1. Navigate to any YouTube video
2. Click the floating **🎵** button in the bottom-right corner
3. Choose your options:
   - **Download MP3** - Quick audio download
   - **Download Stems** - AI-powered stem separation
4. For stems, select:
   - Genre mode (Full, Hip Hop, Rock, or 6 Stems)
   - Quality preset (Fast, Detailed, or Ultra)
5. Click "Download Stems" and wait for processing

You can close the popup or navigate to other videos - processing continues in the background!

### Models

| Used by | Model | Source |
|---------|-------|--------|
| Fast | Demucs `htdemucs` | [facebookresearch/demucs](https://github.com/facebookresearch/demucs), MIT |
| Detailed; Ultra instrument split | Demucs `htdemucs_ft` | same |
| Ultra vocals | MelBand RoFormer `vocals_mel_band_roformer.ckpt` (Kimberley Jensen) | [KimberleyJSN/melbandroformer](https://huggingface.co/KimberleyJSN/melbandroformer), MIT |
| Ultra vocals, fallback | BS-RoFormer `model_bs_roformer_ep_317_sdr_12.9755.ckpt` | [UVR model repository](https://github.com/TRvlvr/model_repo), no licence declared |
| 6 Stems | BS-RoFormer `BS-Roformer-SW.ckpt` | audio-separator's model mirror, licence unknown |

The RoFormer checkpoints are downloaded by
[audio-separator](https://github.com/nomadkaraoke/python-audio-separator)
into `.cache/audio-separator-models/`, the first Ultra one by `install.sh`
and the others the first time they are needed. Centrifugue ships none of
them.

Ultra tries its vocal checkpoints in order. If the first will not download
or load, the next one runs and `info.json` records which; only when none
works does the job fall back to Detailed.

### 6 Stems

The fourth genre mode splits a song into vocals, drums, bass, guitar, piano
and other. One BS-RoFormer model does the whole split in a single pass and
always writes FLAC, so **the Quality setting does not apply** to it: Fast,
Detailed and Ultra all give the same six files, in about the time the song
takes to play.

Guitar and piano are carved out of what the other modes call `other`. A
song with neither still gets both files; they are simply near-silent. A
song that is mostly guitars can leave `other` near-silent instead.

If the model cannot be downloaded or loaded the job is not lost: it runs
the selected Quality preset instead and delivers the four standard stems.

### Output Structure

**MP3 Download:**
```
~/Downloads/
└── Song Title.mp3
```

**Stems Download:**
```
~/Downloads/
└── Song Title - Stems/
    ├── Song Title - Vocals.mp3
    ├── Song Title - Drums.mp3
    ├── Song Title - Bass.mp3
    └── Song Title - Other.mp3
```

## Architecture

```
centrifugue/
├── extension-firefox/      # Firefox/Zen extension (Manifest V2)
│   ├── manifest.json       # Extension configuration
│   ├── background.js       # Native messaging & progress polling
│   ├── content.js          # Floating UI on YouTube pages
│   └── popup/              # Extension popup UI
├── extension-chrome/       # Chrome extension (Manifest V3)
│   ├── manifest.json       # Chrome extension configuration
│   ├── background.js       # Service worker for native messaging
│   ├── content.js          # Floating UI on YouTube pages
│   └── popup/              # Extension popup UI
├── native-host/            # Native messaging host
│   ├── centrifugue_host.py    # Python backend
│   ├── centrifugue_separator.py # RoFormer checkpoint choices, output matching
│   ├── centrifugue_config.py  # User config (~/.centrifugue/config.json)
│   ├── centrifugue_naming.py  # Slug, collision, atomic publish
│   ├── centrifugue_info.py    # info.json builder
│   ├── centrifugue_midi.py    # Per-stem MIDI: settings, planning, info block
│   ├── centrifugue_midi_worker.py # Runs Basic Pitch (under venv-basicpitch)
│   ├── centrifugue_tab.py     # Guitar Pro tabs: rhythm, fingering, bends
│   ├── centrifugue_tab_worker.py # Writes .gp5 (under venv-basicpitch)
│   ├── centrifugue_cookies.py # Finds a signed-in browser profile for yt-dlp
│   └── centrifugue_queue.py   # Job queue, scheduler, pause/resume
├── tests/                  # pytest suite for the host modules
├── venv-demucs/            # Python venv (created by install.sh)
├── venv-basicpitch/        # Python 3.11 venv: Basic Pitch, PyGuitarPro
├── build-xpi.sh            # Packages extension-firefox/ into an .xpi
└── install.sh              # Installation script
```

The extension communicates with a Python native messaging host that:
1. Downloads audio using yt-dlp
2. Spawns an independent worker process for stem separation
3. Runs Demucs with real-time progress parsing
4. Reports progress via JSON files that the extension polls

## Troubleshooting

### "Demucs not found" error
Run `./install.sh` to set up the virtual environment with Demucs.

### "Native messaging host not found" (Chrome)
Make sure you've updated the Chrome native messaging manifest with your extension ID:
1. Go to `chrome://extensions` and copy your extension ID
2. Edit `native-host/com.centrifugue.stemextractor.chrome.json`
3. Replace `YOUR_EXTENSION_ID_HERE` with your extension ID

### A paused job is using memory

Pausing freezes the process rather than stopping it, so progress is kept but
RAM and GPU memory stay allocated. That is why `max_paused_jobs` defaults to
2. Remove a paused job instead of pausing it if you need the memory back.
Paused jobs do not survive a reboot.

### Ultra produces MP3s, or says "Ultra unavailable"
Ultra's stems are FLAC. MP3s in an Ultra folder mean the job fell back to
Detailed. Re-run `./install.sh`: it brings the Python environment up to
date, which is what fixes it after a Homebrew upgrade (Demucs before 4.1
could not write FLAC once Homebrew moved to FFmpeg 9).

### No `.mid` files in the folder
Open the folder's `info.json` and read `midi.reason`. "venv-basicpitch is
not installed" means `install.sh` could not set Basic Pitch up: it needs
Python 3.11 or 3.10 (`brew install python@3.11`) or `uv`; re-run
`./install.sh` afterwards. Then add MIDI to the folders you already have
with `python3 native-host/centrifugue_host.py midi`.

### No `.gp5` files in the folder
Read `tab.reason` in the folder's `info.json`. Songs split into four stems
have no `guitar` stem, so the guitar tab comes from `other`; use 6 Stems for
a real one. "PyGuitarPro could not load" or "venv-basicpitch is not
installed" means re-running `./install.sh`. "no tempo detected" means
key/BPM detection was turned off, failed, or found no steady beat to bar
against. Afterwards, add tabs to the folders you already have with
`python3 native-host/centrifugue_host.py tab`.

### Slow processing
- Use the "Fast" quality preset for quicker results
- Ensure you're on Apple Silicon for GPU acceleration (MPS)
- Close other GPU-intensive applications

### Extension not working (Firefox)
1. Check that the extension is loaded in `about:debugging`
2. Verify native messaging is set up:
   ```bash
   ls -la ~/Library/Application\ Support/Mozilla/NativeMessagingHosts/
   ```
3. Look for errors in the browser console (F12 → Console)

### Extension not working (Chrome)
1. Check that the extension is loaded in `chrome://extensions`
2. Verify native messaging is set up:
   ```bash
   ls -la ~/Library/Application\ Support/Google/Chrome/NativeMessagingHosts/
   cat ~/Library/Application\ Support/Google/Chrome/NativeMessagingHosts/com.centrifugue.stemextractor.json
   ```
3. Ensure the extension ID in the manifest matches your loaded extension

### "Sign in to confirm you're not a bot", 403, or 429 errors

YouTube rejects unauthenticated requests, so Centrifugue passes yt-dlp cookies
from a browser that is signed in. It detects this automatically: every
Firefox-family profile (Zen, Firefox, forks) is scanned for YouTube login
cookies, and the one with a real session wins. Chromium browsers are not
scanned automatically.

If downloads fail with a sign-in or 403 error:

1. **Sign in to YouTube** in Zen or Firefox, then retry — detection needs a
   profile with an actual session.
2. **Check which profile was picked**:
   ```bash
   python3 -c "import sys; sys.path.insert(0,'native-host'); \
   from centrifugue_cookies import find_profiles, score_profile; \
   [print(score_profile(p), p) for p in find_profiles()]"
   ```
   A profile scoring `0` has no usable session.
3. **Override it** by setting `cookies_from_browser` in
   `~/.centrifugue/config.json` to any yt-dlp browser spec, e.g. `"chrome"`,
   `"brave"`, or `"firefox:/path/to/profile"`.
4. **Update yt-dlp**: `brew upgrade yt-dlp`

A **429 Too Many Requests** usually means the wrong (signed-out) profile was
used and YouTube rate-limited the retries. Fix the cookie source and wait a
few minutes before trying again.

## License

MIT License

## Credits

- [Demucs](https://github.com/facebookresearch/demucs) by Meta Research
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) for video downloading
- [FFmpeg](https://ffmpeg.org/) for audio processing
- [Basic Pitch](https://github.com/spotify/basic-pitch) by Spotify for audio-to-MIDI
