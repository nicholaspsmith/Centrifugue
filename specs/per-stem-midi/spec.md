# Per-Stem MIDI

**Date:** 2026-12-19
**Status:** Implemented
**Depends on:** `roformer-weights-upgrade` (the `guitar` and `piano` stems)

## Problem

A separated stem is audio. To double a bass line with a synth, re-voice a
chord part or lift a vocal melody, the notes have to be worked out by ear or
by a second tool. Spotify's Basic Pitch transcribes polyphonic audio to MIDI
with pitch bends, runs locally, and is Apache-2.0.

## Goals

- After separation and key/BPM detection, each pitched stem gets a `.mid`
  beside it, written at the detected tempo so it lines up with the stem's
  `.alc` at any project tempo.
- MIDI never costs the user their stems. Turned off, not installed, or
  failing, the job still completes and `info.json` says what happened.
- Existing folders can be given MIDI after the fact.

## Non-Goals

- Drum transcription. Basic Pitch is a pitch model; drums are skipped.
- MIDI tracks inside the generated `.als` (follow-up, beads `cf-jo7`).
- Melodyne-grade monophonic pitch editing.
- Cleaning up the transcription (quantising, merging notes, key snapping).

## Behaviour

### Where it runs

Basic Pitch lives in its own venv, `venv-basicpitch`, created by
`install.sh` with Python 3.11 (3.10 also works). On those versions it
installs CoreML only, with no TensorFlow. Its pins conflict with the Demucs
venv's, so it is never installed there. The host starts one worker process
per folder under that interpreter; the model loads once and transcribes
every stem.

### What gets transcribed

`midi.stems` in the config, default `bass`, `vocals`, `other`, `guitar`,
`piano`; a stem that is not in the folder is skipped. `drums` is refused
even when listed.

| Stem | Changes from Basic Pitch's defaults |
|------|-------------------------------------|
| `bass` | `maximum_frequency` 400 Hz, `minimum_note_length` 180 ms, `melodia_trick` on |
| `vocals` | `multiple_pitch_bends` on, so each note keeps its own bend curve. Basic Pitch then writes one track per pitch (18 on the test vocal); off gives one track, and overlapping notes lose their bends (42% there) |
| others | none |

The vocal layout is the one setting with a control in the extension: the
popup's Settings has **Vocal MIDI**, with **Bend every note** (the default)
and **Single track**. It shows what the config holds and saves the choice
as `midi.params.vocals.multiple_pitch_bends` through the existing
`set_config` message, so it applies to every later job and backfill, from
the popup or the button on the page. A job that is already running keeps
the setting it started with.

Every run passes the full parameter set explicitly, so a Basic Pitch
upgrade cannot silently change results and `info.json` records exactly
what produced each file.

### Tempo

The file is written at the detected BPM, unrounded: the same value the
`.alc` warps the audio with. Live places MIDI notes by beat, so a note at
second *t* lands on the same beat as the audio at second *t* whatever the
project tempo. With no detected BPM (analysis off, or it found nothing)
the file is written at 120 and `info.json` records `tempo_source:
"default"`; notes are still at the right second, they just no longer
track a warped clip.

### Files

`bass_124bpm_Fmin.flac` gets `bass_124bpm_Fmin.mid`. A stem that was not
renamed gets `bass.mid`. In a fresh job the files are written into the
staging folder and published with everything else in one rename. A backfill
writes each file under a temporary name and renames it into place.

When `analyze` renames stems, each `.mid` is renamed with its audio and the
filenames recorded in `info.json` follow. When the tempo it finds differs
from the one the MIDI was written at, the files `info.json` records are
transcribed again, because their beats no longer match. A `.mid` with no
record is never rewritten: it may be the user's own. Nor is anything
rewritten when the new analysis found no tempo.

### Config

```json
"midi": {
  "enabled": true,
  "stems": ["bass", "vocals", "other", "guitar", "piano"],
  "params": {
    "bass": {"maximum_frequency": 400, "minimum_note_length": 180,
             "melodia_trick": true},
    "vocals": {"multiple_pitch_bends": true}
  }
}
```

Accepted parameters: `onset_threshold` and `frame_threshold` (between 0
and 1), `minimum_note_length` (ms), `minimum_frequency` and
`maximum_frequency` (Hz, or `null`), `multiple_pitch_bends`,
`melodia_trick`. Anything malformed falls back on its own: a bad value
costs that one setting, a bad `stems` list falls back to the default
list, and a `midi` block that is not an object is treated as absent.

### info.json

A `midi` object, with every key always present:

| Field | Type | Notes |
|-------|------|-------|
| `enabled` | bool | The config setting. |
| `reason` | string\|null | Why no file was written; `null` when at least one was. |
| `backend` | string\|null | `basic-pitch`; `null` when disabled. |
| `basic_pitch` | string\|null | Installed version. |
| `tempo_used` | float\|null | Tempo written into the files. |
| `tempo_source` | string\|null | `analysis` or `default`. |
| `files[]` | object[] | `stem`, `filename`, `note_count`, `params`. |
| `failed[]` | object[] | `stem`, `error` for stems that could not be transcribed. |

`schema_version` stays 1: the change only adds a key, and readers of
version 1 are unaffected.

### Progress

A `finalizing` stage message, "Transcribing MIDI...", after "Detecting key
and BPM...".

### Backfill

`centrifugue_host.py midi [folder...]` transcribes existing folders, using
the BPM already in each folder's `info.json`. Stems that already have a
`.mid` are left alone and only the missing ones are written; `--force`
redoes them all. `--dry-run` reports what it would do.

## Error handling

| Failure | Result |
|---------|--------|
| `midi.enabled` is false | No worker started; `reason: "disabled in config"` |
| `venv-basicpitch` missing | Stems delivered; `reason` says to run `install.sh` |
| Worker cannot load Basic Pitch | Stems delivered; `reason` carries the error |
| Worker crashes or times out | Stems delivered; files it finished are recorded (it reports after each stem), the rest are in `failed[]`, leftover temporary files are removed |
| One stem fails | The others are written; the failure is listed in `failed[]` |
| A config value is malformed, infinite or absurd | That one setting falls back to its default |
| `install.sh` finds no Python 3.10/3.11 and no `uv` | Warning; everything else installs |

## Acceptance

- A fresh job writes `.mid` for bass, vocals and other.
- A stem's `.alc` and `.mid` dropped into a Live Set at another tempo line
  up.
- With MIDI disabled, with the venv missing, and with the worker failing,
  the stems are still delivered and `info.json` records why.
- Unit tests cover parameter selection, config fallbacks, `.mid` renaming,
  the `info.json` block and tempo passthrough, with the worker mocked.
