# Guitar Pro Tab Export: Plan

**Goal:** a `.gp5` beside each guitar and bass stem that opens in Guitar
Pro 8 with a playable fingering, the right tuning and the detected tempo,
without ever putting the stems at risk.

**Tech stack:** PyGuitarPro 0.11 (pure Python, one dependency) in
`venv-basicpitch`, beside Basic Pitch 0.4.0, called as a subprocess from
the host.

## Design

| Piece | Responsibility |
|-------|----------------|
| `native-host/centrifugue_tab.py` | Everything that needs no library: config sanitising, tunings, job planning, the bend reader, the quantiser, note values and ties, the fingering search, the `tab` block of `info.json`, launching the worker. Imported by the host and by the worker. |
| `native-host/centrifugue_tab_worker.py` | The only code that imports PyGuitarPro. Arranges each stem's notes, builds a `Song`, writes it under a temporary name and renames it; builds the combined file from the per-stem files on disk. Runs under `venv-basicpitch`. |
| `centrifugue_midi_worker.py` | Also writes each stem's raw note events to a JSON file when a job asks for it, and can run a stem for its notes alone. |
| `centrifugue_midi.py` | `collect_notes` (notes without MIDI), `run_json_worker` (the request/result-file protocol, now shared by both workers), `problems` so a tab can say why a stem has no notes. |
| `centrifugue_postprocess.apply_renames` | Carries a stem's `.gp5` when the stem is renamed. |
| `centrifugue_host.py` | Glue: the step in the job, the `tab` command, refreshing stale tabs in `analyze`. |
| `install.sh` | Installs PyGuitarPro into `venv-basicpitch` on every run, so existing installs get it; a failure is a warning. |
| Popups | A guitar and a bass tuning in Settings, saved through `set_config`. |

### Decisions

- **Note events, not the `.mid`.** The MIDI file has already lost the
  per-frame bend curve to 14-bit pitch-wheel messages on a shared channel,
  and for vocals-style multi-track files the notes are spread over tracks.
  The worker has the events in hand; writing them out costs nothing and
  keeps Basic Pitch in one place.
- **One Basic Pitch run for both.** The MIDI step is handed the list of
  note files the tab step wants. Only when MIDI is off, or a tab stem is
  not a MIDI stem, does a second run happen, and then for notes alone.
- **Arranging happens in the worker, in a module with no dependencies.**
  The quantiser and the fingering search are pure functions over lists, so
  the tests run them under any Python with no venv, and the round-trip
  tests alone need PyGuitarPro.
- **Quantise at the detected tempo, store the rounded one.** GP5 holds an
  integer tempo. Placing notes at the rounded tempo would walk every onset
  off its beat over the length of the song; placing them at the detected
  tempo keeps the bars right and leaves a small, constant playback-speed
  difference, which `info.json` records as `tempo_used` against
  `tempo_in_file`.
- **No tab without a tempo.** MIDI falls back to 120 BPM because its notes
  are still at the right second. A tab is bars and beats; at a guessed
  tempo it is noise with barlines.
- **960 ticks to the quarter, as GP5 counts.** A sixteenth is 240, a
  triplet eighth 320, so every value the writer needs is an integer.
- **Fingering is a Viterbi pass whose state includes the hand.** A
  candidate is a fingering plus the fret the index finger sits at, so a
  scale run inside one position is free and a jump is paid for once. The
  40 cheapest candidates per chord are kept; a song arranges in about
  20 ms.
- **Bends are read conservatively.** See Measurements: the first reader
  put a bend on a third of all notes.
- **Bend units checked against Guitar Pro, not the format notes.** See
  Measurements.
- **The combined file is built from the per-stem files.** Redoing one stem
  (`tab --stem bass --tuning bass_5_string`) rebuilds the combined file
  with the other tracks as they were, without arranging them again.
- **Tuning in the popup is a setting, not a per-job option.** It describes
  the player's instrument more than the song, and a per-job field would
  have to travel through the queue and both extensions' job records. One
  song in another tuning is `tab --tuning`, and the tuning each tab was
  written in is recorded, so `analyze` keeps it when it rewrites.
- **Titles are made safe before they reach PyGuitarPro.** GP5 strings
  are Windows-1252 and the library raises on anything else, which an
  independent review caught: a Japanese or Cyrillic video title failed
  every tab in the folder. `gp_text` keeps what the code page has, strips
  accents it lacks, and falls back on the folder's name.
- **`schema_version` stays 1.** `tab` is a new top-level key.

## Measurements

M5 Pro. PyGuitarPro 0.11 in the `venv-basicpitch` that `install.sh`
creates.

### Guitar Pro 8.1.3

A calibration file written by the worker (one bar per case) was opened in
Guitar Pro 8:

- It read "Standard tuning", quarter = 100.
- Bends written with values 25, 50, 100 and 150 were labelled ¼, ½, full
  and 1½. Bend-and-release, pre-bend and pre-bend-and-release drew as
  those shapes.
- A triplet beat, a dotted eighth with a sixteenth, and a chord tied
  across a barline all displayed as written.

Guitar Pro's own **File → Export → GP5** of that document is kept as
`tests/fixtures/gp8_bends.gp5` and parsed in a test: the bend types and
values come back as written (25/50/100/150). Guitar Pro moves the points
inside a bend to its own preset shape, so the test pins types and values,
not point positions.

The combined file from a real six-stem song opened with two tracks: guitar
in "Dropped B", bass with five strings (B E A D G) on a bass clef, quarter
= 144, 126 bars. **Track → Add Audio File…** put the guitar stem under the
score starting at bar 1, the first notes of the tab under the first sound
in the waveform (bar 3).

### Real stems

| Stem | Tuning | Events | Notes | Dropped | Bends | Bars |
|------|--------|-------:|------:|--------:|------:|-----:|
| guitar, 143.55 BPM | `drop_b` | 529 | 523 | 6 | 4 | 124 |
| bass, same song | `bass_5_string` | 305 | 305 | 0 | 4 | 126 |
| other, 86.13 BPM | `standard` | 727 | 720 | 3 | 0 | 56 |
| bass, same song | `standard` | 142 | 136 | 6 | 1 | 55 |

Arranging takes 20 to 30 ms a stem; the worker's start-up dominates. With
the first bend reader the same guitar stem had 126 bends; with the rules
in the spec, nine across all four stems.

In standard tuning the first song's guitar and bass each lost notes below
the lowest string, and `info.json` suggested `drop_b` and `bass_5_string`.

### Fingering

Checked by hand on shapes a player would recognise: E, G, A, C, E and B
power chords come out as root-fifth-octave on three neighbouring strings;
drop-D power chords as one-fret bars; a scale run stays in position; an
open low string under a melody note stays open instead of climbing the
next string. A chord with a string left out of its middle costs a flat 1:
without it, a fretted root under two open strings beat the usual shape.

### Whole jobs

Through `run_worker_mode` with an isolated `HOME` and a stand-in for
yt-dlp that copies a 45-second clip, so nothing was downloaded and the
real progress files, queue and output folder were never touched. Demucs,
Basic Pitch and PyGuitarPro were real.

| Job | Result | `tab` in `info.json` |
|-----|--------|----------------------|
| 6 Stems, tabs on | complete in 57 s; `guitar_….gp5`, `bass_….gp5` and the combined file | files for guitar (72 notes) and bass (88), `combined` set |
| Same, `tab.enabled` false | stems and three `.mid`, no `.gp5` | `reason` "disabled in config" |
| Same, venv missing | stems only | `reason` "venv-basicpitch is not installed; run install.sh" |
| Same, venv without PyGuitarPro | stems and MIDI | `reason` "PyGuitarPro could not load: No module named 'guitarpro'; run install.sh"; both stems in `failed[]` |
| Same, tab worker exits 1 | stems and MIDI, no `.tmp` left | `reason` "worker exited 1" |
| Same, analysis off | stems and MIDI at 120 | `reason` "no tempo detected; run analyze first" |

"Writing tabs..." appeared in the progress file for the jobs where the
step ran. Every job ended `complete`.

### Backfill and re-analysis

On copies of finished folders:

- `tab` on a folder with no recorded tempo: "no tempo recorded; run
  analyze first". `--tuning nope`: exit 2 with the list of presets.
- `tab` wrote the tabs and the combined file; run again it skipped the
  folder.
- `tab --force --stem bass --tuning bass_5_string` rewrote only the bass
  tab; the record kept the guitar's entry and the combined file still had
  both tracks.
- With the tempo range changed so `analyze --force` found 199 instead of
  99 BPM, the MIDI and the tabs were rewritten and renamed, the bass kept
  its five strings, and the combined file was rebuilt (parsed back: 199
  BPM, 37 bars, six and five strings).
- `analyze --force --no-tab` left the tabs' contents alone and still
  pointed the record at their new names.

### Installer and popup

The install step was run against a fresh Python 3.11 venv: PyGuitarPro
0.11 and `attrs` installed, the import check passed. `install.sh` itself
was not run from the worktree, since it rewrites the browsers'
native-messaging manifests.

The popup was exercised in a browser against a stubbed extension API: the
selects show the stored tunings, a change sends
`{tab: {guitar_tuning: …}}` through `set_config`, a failed save puts the
select back, and an unknown stored value reads as Standard.

## Not done

- Articulations other than bends: slides, hammer-ons and pull-offs, palm
  mutes, let-ring, vibrato as an effect (beads `cf-7my`).
- Listening to the tab against the stem in Guitar Pro; the audio track was
  loaded and lines up by eye.
- A click-through in the installed extensions; the popup code ran against
  a stub.
- A per-job tuning in the popup. The setting plus `tab --tuning` cover it.
- Auto-applying the suggested tuning, by design.
