# Per-Stem MIDI: Plan

**Goal:** a `.mid` beside each pitched stem, written at the detected tempo,
without ever putting the stems at risk.

**Tech stack:** Basic Pitch 0.4.0 on Python 3.11 in `venv-basicpitch`
(CoreML 9.0; no TensorFlow), called as a subprocess from the host.

## Design

| Piece | Responsibility |
|-------|----------------|
| `native-host/centrifugue_midi.py` | Everything that needs no model: config sanitising, per-stem parameters, job planning, tempo choice, the `midi` block of `info.json`, launching the worker. Pure enough to test with the subprocess replaced. |
| `native-host/centrifugue_midi_worker.py` | The only code that imports Basic Pitch. Loads the model once, transcribes each job, writes each file under a temporary name and renames it. Runs under `venv-basicpitch`. |
| `centrifugue_postprocess.apply_renames` | Carries a stem's `.mid` (and its `.asd`) when the stem is renamed. |
| `centrifugue_host.py` | Glue: the step in the job, the `midi` backfill command, refreshing stale MIDI in `analyze`. |
| `install.sh` | Creates `venv-basicpitch`; a failure there is a warning, not an error. |

### Decisions

- **Result by file, not stdout.** Basic Pitch and CoreML print progress and
  debug lines to stdout, so the worker writes its answer to a JSON file the
  host names.
- **One worker per folder.** Loading the model costs about 3 seconds;
  doing it once per stem would double the cost of a short song.
- **Full parameter set, always.** The host passes all seven Basic Pitch
  settings for every stem rather than only the ones it changes, and
  `info.json` records them.
- **`schema_version` stays 1.** `midi` is a new top-level key; nothing that
  existed changes meaning.
- **`midi` is its own command.** `analyze` only rewrites MIDI that
  `info.json` records and that has gone stale (the tempo changed). Adding
  MIDI to a folder is `midi`, so re-analysing a library never starts an
  unexpected transcription run, and never overwrites a `.mid` the user
  made.
- **The worker reports after every stem.** It replaces its result file
  each time one finishes, so a timeout or crash loses only the stem in
  flight; the host records the rest and marks what is missing as failed.
- **Python 3.11 or 3.10 only.** On newer versions Basic Pitch 0.4.0 asks
  for `tensorflow-macos<2.15.1`, which has no wheels for them.
  `setuptools<81` is pinned because `resampy` imports `pkg_resources`.

## Measurements

M5 Pro, `venv-basicpitch` as created by `install.sh` (Python 3.11.13 via
`uv`, which took 31 seconds).

### Whole jobs

Through `run_worker_mode` with an isolated `HOME`, so the real progress
files, queue and Downloads folder were never touched. The failures were
forced by swapping what the host finds as the Basic Pitch interpreter.

| Job | Result | `midi` in `info.json` |
|-----|--------|-----------------------|
| Fast, 155 s song, MIDI on | 94 s; four MP3 stems; `.mid` for bass (142 notes), vocals (493), other (727) | `tempo_used` 86.13, `tempo_source` `analysis`, `basic_pitch` `0.4.0` |
| Same, `midi.enabled` false | 88 s; four stems, no `.mid` | `reason` "disabled in config" |
| Same, venv missing | 81 s; four stems, no `.mid` | `reason` "venv-basicpitch is not installed; run install.sh" |
| Same, worker exits 1 | 88 s; four stems, no `.mid` | `reason` "worker exited 1"; three stems in `failed[]` |
| 6 Stems, 215 s song, MIDI on | 232 s; six FLAC stems; `.mid` for bass (305), vocals (215), other (68), guitar (529), piano (44) | `tempo_used` 143.55 |

"Transcribing MIDI..." appeared in the progress file for every job where
the step ran and for none where it was off or not installed. Every job
ended `complete`. Transcribing adds about 10 seconds to a four-stem job.

Called directly on a finished folder: a 6-second timeout partway through
recorded the one stem that had finished, listed the other two in
`failed[]` and left no `.mid.tmp` behind; an infinite note length in the
config fell back to the default for that one setting.

### Backfill and re-analysis

On a copy of a finished folder:

- `midi` wrote three files in 17 seconds; run again it skipped the folder.
- With one `.mid` deleted, `midi` wrote only that one and kept the record
  of the other two.
- With the recorded tempo changed, `analyze --force` rewrote all three.
- With the `midi` record removed from `info.json`, `analyze --force`
  left the `.mid` files untouched.

### Alignment

For one track, each MIDI note's start was converted to seconds through
the stem's `.alc` warp (beat 0 at 0.0 s, 86.13 BPM) and compared with the
nearest onset in the audio. Median distance: 60 ms in the first minute,
55 ms in the second, 47 ms after that. A constant offset of about one
analysis frame and no drift, so a `.mid` dropped beside its `.alc` stays
in step for the length of the song. Basic Pitch writes 220 ticks per
beat.

### Pitch bends on vocals

`multiple_pitch_bends` set to true, as the brief asked for vocals, makes
Basic Pitch write one MIDI track per pitch: 18 tracks for the test
vocal. That is how it keeps bends on overlapping notes apart, but it is
awkward to drop on one instrument in Live. Set to false, the file is a
single track and 58% of notes still carry a bend. The default follows
the brief, and the popup's Settings offers the other layout (Nick's call,
2026-12-19: let the user choose).

The control writes the config key that already existed, so the host needed
no new code: `save_config` deep-merges, which three tests in
`test_config.py` now pin (the rest of the block survives, other vocal
settings survive, a broken block is replaced). It is a setting, not a
per-job option like Genre Mode, because it describes how the user works
in their DAW, not the song; that also keeps it out of the queue's job
records.

Checked through the host in an isolated home: `set_config` with single
track, then `midi --force` on a copied folder, gave a vocal file with one
note track; set back, 18. Both runs had 514 notes, and `info.json` recorded
the setting each time. The popup was exercised in a browser against a
stubbed extension API: it shows the stored choice, sends the message on a
click, and returns to the stored choice when the save fails.

## Not done

- MIDI tracks in the generated `.als` (beads `cf-jo7`).
- A check in Live itself. The alignment figures above are computed from the
  files; Live was in use on this machine while this was built.
