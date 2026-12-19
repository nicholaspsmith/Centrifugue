# Guitar Pro Tab Export

**Date:** 2026-12-19
**Status:** Implemented
**Depends on:** `per-stem-midi` (Basic Pitch in `venv-basicpitch`), `roformer-weights-upgrade` (the `guitar` stem)

## Problem

Getting a tab out of a separated guitar or bass stem means uploading it to a
third-party audio-to-tab service. The notes are already being transcribed
locally for the MIDI files; what is missing is turning them into something a
guitarist reads: a rhythm on a grid, a string and fret for every note, the
right tuning, and bends.

## Goals

- Each guitar and bass stem gets a `.gp5` beside it that opens in Guitar
  Pro 8: playable fingerings, the configured tuning, the detected tempo,
  bends where the audio has them.
- One more `.gp5` per folder holds all the tab tracks together.
- Tabs never cost the user their stems. Turned off, not installed, or
  failing, the job still completes and `info.json` says what happened.
- Existing folders can be given tabs after the fact, with a tuning chosen
  per folder.

## Non-Goals

- Guitar Pro 7/8's `.gp` format, an embedded audio track, drum tabs.
- Articulations other than bends: slides, hammer-ons, palm mutes, let ring.
- A second voice. Everything is written in voice 1.
- Time signatures other than 4/4, and a first downbeat anywhere but 0:00
  (the assumption the `.alc` files already make).

## Behaviour

### Where the notes come from

Basic Pitch's raw note events, not the `.mid`: start and end in seconds,
MIDI pitch, amplitude, and one pitch-bend value per analysis frame in
thirds of a semitone. The MIDI worker already has them in hand after each
prediction, so it writes them to a scratch JSON file when asked, and one
Basic Pitch run serves both the `.mid` and the tab. A stem that gets a tab
but no MIDI (MIDI turned off, or the stem not in `midi.stems`) is run for
its notes alone.

### Which stems

`tab.stems` in the config, default `guitar`, `other`, `bass`.

- `guitar` when the folder has one (6 Stems).
- `other` only when there is no `guitar` stem, with a warning in
  `info.json` that it may hold more than guitar.
- `bass`, as a bass track.

### Rhythm

Onsets and ends snap to a grid at the detected BPM: sixteenths by default
(`tab.grid`: 4, 8, 16 or 32). With `tab.triplets` on, a beat whose onsets
sit closer to eighth-note triplets than to the straight grid is written as
a triplet.

Notes that start in the same grid slot are one chord. The line is written
as a single voice, so a chord sounds until its own end or the next onset,
whichever comes first; a gap of one grid step is absorbed into the note
before it instead of becoming a rest. Notes crossing a barline are tied,
and every length is broken into note values Guitar Pro accepts, dotted
ones included. Each value starts on its own grid (a quarter on a beat, an
eighth on a half beat) so beats stay readable, except that a value may sit
half its length off the grid inside one beat: sixteenth, eighth, sixteenth
is written as that, not as four tied sixteenths.

### Strings and frets

A Viterbi pass over the chord sequence. Each chord's candidates are every
way to put its notes on different strings within the fret range, with
lower notes on lower strings. Costs, all weighted from the config:

| Term | Default | Meaning |
|------|---------|---------|
| `shift` | 1.0 | per fret the hand moves between consecutive chords |
| `high_fret` | 0.2 | per fret of average height on the neck |
| `open_string` | 0.0 | per open string; negative favours them |
| `string_cross` | 0.3 | per string crossed between consecutive chords |

A chord wider than `max_stretch` frets (default 4) costs 100 per fret
over: a penalty, not a ban, but one that only another wide chord or a
hand-crafted weight can outbid. A bent note on an open
string costs 50. A chord that leaves a string unplayed in its middle costs
1, which is what makes a power chord come out on three neighbouring
strings instead of a fretted root under two open ones.

The hand's position is part of the state: a single note can be reached
from several positions, so a run that stays within one costs no shift.

A note outside the tuning's range is dropped and counted. So is the
quietest note of a chord that cannot be fingered at all (two notes that
only exist on the same string) or that has more notes than strings. Not
counted: a note too short to reach the grid, and a second note of the same
pitch in the same slot, which is the same note heard twice.

### Bends

Per note, from its bend curve:

1. The size of a bend is the distance between the lowest and the highest
   level the curve holds for at least four frames (a sixth of the note,
   if that is longer). The lowest held level is where the fret is: a
   string rests at its fretted pitch and a bend only goes up from it, so
   a curve that sits a semitone off for the whole note moves the note.
2. No bend is written for a note shorter than eight frames (about 90 ms),
   a rise under a quarter step or over two whole steps, a curve that
   jumps more than two thirds of a semitone between frames (the tracker
   hopping to another partial), a curve that crosses its own midpoint
   four times or more (vibrato), or a fall of less than a semitone from
   the start of the note (a picked string starts sharp and settles).
3. What is left is written as a bend, bend-and-release, pre-bend or
   pre-bend-and-release, by where the curve starts and ends, with the
   rise rounded to a quarter step.

The rules are strict on purpose. Read naively, a third of the notes on a
real stem carry a "bend", almost all of it tuning and tracker noise.

### Tuning

`tab.guitar_tuning` and `tab.bass_tuning`, both `standard` by default.

| Preset | Strings, low to high |
|--------|----------------------|
| `standard` (guitar) | E2 A2 D3 G3 B3 E4 |
| `drop_d` | D2 A2 D3 G3 B3 E4 |
| `d_standard` | D2 G2 C3 F3 A3 D4 |
| `drop_c` | C2 G2 C3 F3 A3 D4 |
| `drop_b` | B1 F#2 B2 E3 G#3 C#4 |
| `b_standard_7` | B1 E2 A2 D3 G3 B3 E4 |
| `standard` (bass) | E1 A1 D2 G2 |
| `bass_drop_d` | D1 A1 D2 G2 |
| `bass_5_string` | B0 E1 A1 D2 G2 |

When the lowest pitch a stem plays at least three times is below the
lowest string, `info.json` names the first preset that would reach it
(`suggested_tuning`) and carries a warning saying so; how many notes were
dropped is in `dropped_note_count`. The suggestion is never applied on its
own.

The popup's Settings has a guitar and a bass tuning. They are saved to
the config and used from the next job on; they are settings, not per-job
options, so they stay out of the queue's job records. A different tuning
for one song is the `tab` command's `--tuning`, and `info.json` records
the tuning each tab was written in, so a later `analyze` that has to
rewrite a tab keeps it.

### Files

`guitar_143bpm_F#min.flac` gets `guitar_143bpm_F#min.gp5`. The folder also
gets `<folder name>.gp5` with every tab track in it. In a fresh job both
are written into the staging folder and published with everything else.

GP5 text is Windows-1252 and PyGuitarPro raises on anything else, so the
title is reduced to what the format can hold (accents it lacks are
stripped, other scripts and emoji left out), and a title with nothing left
gives way to the folder's name.

The file's tempo is the detected BPM rounded to a whole number: GP5 stores
nothing finer. The notes are placed on the grid at the detected tempo, so
the bars are right; played back at the rounded tempo, the file drifts
from the recording by the difference (143.55 against 144 is two thirds
of a second over three and a half minutes). `info.json` records both. The song
title comes from `info.json`.

A `.gp5` is renamed with its stem when `analyze` renames stems. When the
tempo `analyze` finds differs from the one a tab was written at, the tabs
`info.json` records are written again, because their bars no longer match.

Without a detected tempo no tab is written: a grid at a guessed tempo is
not a tab.

### Config

```json
"tab": {
  "enabled": true,
  "stems": ["guitar", "other", "bass"],
  "guitar_tuning": "standard",
  "bass_tuning": "standard",
  "grid": 16,
  "triplets": false,
  "max_stretch": 4,
  "weights": {"shift": 1.0, "high_fret": 0.2, "open_string": 0.0, "string_cross": 0.3}
}
```

Anything malformed falls back on its own, as the `midi` block does.

### info.json

A `tab` object, with every key always present:

```json
"tab": {
  "enabled": true,
  "reason": null,
  "backend": "pyguitarpro",
  "pyguitarpro": "0.11",
  "tempo_used": 143.55,
  "tempo_in_file": 144,
  "grid": 16,
  "triplets": false,
  "files": [
    {"stem": "guitar", "filename": "guitar_144bpm_Bmin.gp5", "tuning": "drop_b",
     "note_count": 812, "dropped_note_count": 3, "bend_count": 9,
     "suggested_tuning": null}
  ],
  "combined": "duality.gp5",
  "failed": [],
  "warnings": []
}
```

### Progress

A fresh job reports `Writing tabs...` at 98% after the MIDI step.

### Backfill

`centrifugue_host.py tab [folders] [--dry-run] [--force] [--tuning PRESET]
[--stem NAME]`. Without `--force` only stems that have no `.gp5` are done.
`--tuning` may be given once for guitar and once for bass; a preset's name
says which it is for, and `standard` sets both; two presets for the same
instrument are refused. Without `--tuning` the configured tunings are
used, as `midi --force` uses the configured Basic Pitch settings.
`--stem` narrows the run to stems in `tab.stems`; any other name is
refused. The command writes tabs even when `tab.enabled` is false: asking
for them is the instruction.

`analyze --no-tab` leaves stale tabs alone.

## Error handling

| Situation | Result |
|-----------|--------|
| `tab.enabled` false | no tabs; `reason: "disabled in config"` |
| `venv-basicpitch` missing | no tabs; reason says to run `install.sh` |
| PyGuitarPro missing from the venv | no tabs; reason says to run `install.sh` |
| No detected tempo | no tabs; reason says to run `analyze` |
| No guitar, other or bass stem | no tabs; `reason: "no guitar or bass stems"` |
| Basic Pitch failed on a stem | that stem in `failed[]` with the cause |
| One stem cannot be written | that stem in `failed[]`; the others are written |
| The all-tracks file cannot be written | the per-stem tabs stand; `combined` is `null` and `warnings[]` says why |
| Worker crashes or times out | finished files are kept and recorded |

None of these changes the job's outcome.

## Acceptance

- Guitar and bass `.gp5` files from a real song open in Guitar Pro 8 at
  the right tempo and tuning.
- Unit tests, with synthetic note events and no model: quantiser, ties,
  duration decomposition, fret assignment, stretch limit, dropped notes,
  tuning presets, a write-and-parse round trip, config fallbacks, the
  `info.json` shape.
