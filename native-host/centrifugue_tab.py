"""Guitar Pro tablature from a stem's note events.

Turns Basic Pitch's note events into what a guitarist reads: a rhythm on a
grid, a string and a fret for every note, and bends. Everything in this
module is plain Python on plain data, so the host can plan with it and the
tests can drive it with made-up notes. PyGuitarPro itself is only touched
by `centrifugue_tab_worker.py`, under `venv-basicpitch`.

Like MIDI, a tab is a bonus on top of the stems. Every way this can go
wrong still returns a complete info block saying what happened.
"""

import math
import os
import subprocess
import unicodedata
from collections import Counter
from pathlib import Path

import centrifugue_midi as midi

BACKEND = "pyguitarpro"
SUFFIX = ".gp5"

# Guitar Pro's own resolution: 960 ticks to the quarter note
TICKS = 960
BAR = 4 * TICKS             # 4/4 throughout, first downbeat at 0:00
TRIPLET = TICKS // 3        # one eighth-note triplet
FRET_COUNT = 24

# Open strings as MIDI pitches, highest string first: string 1 is the thin
# one, which is how Guitar Pro numbers them. Listed shallowest first, the
# order a lower tuning is suggested in.
GUITAR_TUNINGS = {
    "standard": (64, 59, 55, 50, 45, 40),
    "drop_d": (64, 59, 55, 50, 45, 38),
    "d_standard": (62, 57, 53, 48, 43, 38),
    "drop_c": (62, 57, 53, 48, 43, 36),
    "drop_b": (61, 56, 52, 47, 42, 35),
    "b_standard_7": (64, 59, 55, 50, 45, 40, 35),
}
BASS_TUNINGS = {
    "standard": (43, 38, 33, 28),
    "bass_drop_d": (43, 38, 33, 26),
    "bass_5_string": (43, 38, 33, 28, 23),
}

GRIDS = (4, 8, 16, 32)      # slots to the bar
DEFAULT_WEIGHTS = {"shift": 1.0, "high_fret": 0.2,
                   "open_string": 0.0, "string_cross": 0.3}
DEFAULT_SETTINGS = {
    "enabled": True,
    "stems": ["guitar", "other", "bass"],
    "guitar_tuning": "standard",
    "bass_tuning": "standard",
    "grid": 16,
    "triplets": False,
    "max_stretch": 4,
    "weights": dict(DEFAULT_WEIGHTS),
}
MAX_STRETCH_LIMIT = 12
WEIGHT_LIMIT = 100.0

# Fingering costs that are not the user's to tune: they mark things a hand
# cannot do, so they only need to outweigh everything that it can.
STRETCH_PENALTY = 100.0     # per fret a chord is wider than max_stretch
OPEN_BEND_PENALTY = 50.0    # an open string cannot be bent
SKIPPED_STRING_PENALTY = 1.0  # a chord with an unplayed string in its middle
MAX_CANDIDATES = 40         # fingerings kept per chord

# Bend reading. Frames are Basic Pitch's, 86 to the second.
QUARTER_STEP = 0.5          # semitones: the smallest bend written
MAX_BEND = 4.0              # semitones, two whole steps: past that, not a bend
MIN_BEND_NOTE = 8           # frames: a note shorter than ~90 ms has no bend
MIN_BEND_FRAMES = 4         # frames a level must hold to count as reached
MAX_BEND_JUMP = 2           # bend steps between frames; more is not a glide
VIBRATO_CROSSINGS = 4       # midpoint crossings that make a curve a wobble
BEND_POSITIONS = 12         # Guitar Pro's bend editor is 12 columns wide


# ---------------------------------------------------------------- settings

def role_of(stem):
    """`bass` is tabbed as a bass; every other stem as a guitar."""
    return "bass" if stem == "bass" else "guitar"


def tunings_for(role):
    return BASS_TUNINGS if role == "bass" else GUITAR_TUNINGS


def tuning_roles(name):
    """What a tuning preset is for: guitar, bass, both, or nothing."""
    return [role for role in ("guitar", "bass") if name in tunings_for(role)]


def tab_settings(config):
    """Sanitise the `tab` block of the config. Never raises."""
    raw = (config or {}).get("tab")
    if not isinstance(raw, dict):
        raw = {}

    def flag(name):
        value = raw.get(name)
        return value if isinstance(value, bool) else DEFAULT_SETTINGS[name]

    stems = raw.get("stems")
    if (not isinstance(stems, list)
            or not all(isinstance(name, str) and name for name in stems)):
        stems = list(DEFAULT_SETTINGS["stems"])
    stems = [name for name in dict.fromkeys(stems)
             if name not in midi.UNPITCHED_STEMS]

    def tuning(name, presets):
        value = raw.get(name)
        if isinstance(value, str) and value in presets:
            return value
        return DEFAULT_SETTINGS[name]

    grid = raw.get("grid")
    if isinstance(grid, bool) or grid not in GRIDS:
        grid = DEFAULT_SETTINGS["grid"]

    stretch = raw.get("max_stretch")
    if not (midi._is_number(stretch) and float(stretch).is_integer()
            and 1 <= stretch <= MAX_STRETCH_LIMIT):
        stretch = DEFAULT_SETTINGS["max_stretch"]

    weights = dict(DEFAULT_WEIGHTS)
    given = raw.get("weights")
    if isinstance(given, dict):
        for name in DEFAULT_WEIGHTS:
            value = given.get(name)
            # Only an open string can be a bonus; the rest are distances
            floor = -WEIGHT_LIMIT if name == "open_string" else 0.0
            if midi._is_number(value) and floor <= value <= WEIGHT_LIMIT:
                weights[name] = float(value)

    return {
        "enabled": flag("enabled"),
        "stems": stems,
        "guitar_tuning": tuning("guitar_tuning", GUITAR_TUNINGS),
        "bass_tuning": tuning("bass_tuning", BASS_TUNINGS),
        "grid": int(grid),
        "triplets": flag("triplets"),
        "max_stretch": int(stretch),
        "weights": weights,
    }


def gp_text(text, fallback=""):
    """`text` as a GP5 file can hold it, or `fallback` when little is left.

    GP5 strings are Windows-1252 and at most 255 bytes, and PyGuitarPro
    raises on anything else, which would cost a song with a Japanese or
    Cyrillic title its tabs. Accents the code page lacks are stripped,
    everything else it lacks is left out.
    """
    kept = []
    for char in str(text or ""):
        for piece in (char, *unicodedata.normalize("NFKD", char)):
            try:
                piece.encode("cp1252")
            except UnicodeEncodeError:
                continue
            kept.append(piece)
            if piece == char:
                break
    cleaned = " ".join("".join(kept).split())[:255]
    if any(char.isalnum() for char in cleaned):
        return cleaned
    return gp_text(fallback) if fallback else ""


def tab_path(audio_path):
    """`bass_124bpm_Fmin.flac` -> `bass_124bpm_Fmin.gp5`, beside the audio."""
    return Path(audio_path).with_suffix(SUFFIX)


def file_tempo(tempo):
    """GP5 stores a whole number of beats a minute."""
    return max(1, int(round(tempo)))


def plan_jobs(stems, settings, only=None, tunings=None):
    """(jobs, warnings): one job per stem in the folder that gets a tab.

    `other` stands in for the guitar only when there is no guitar stem,
    unless `only` asks for it by name. `tunings` overrides the configured
    preset per role, for one folder.
    """
    jobs, warnings = [], []
    for name in settings["stems"]:
        if name not in stems:
            continue
        if only is not None and name not in only:
            continue
        # Naming `other` outright overrides the guitar stem standing in
        if name == "other" and "guitar" in stems and only is None:
            continue
        role = role_of(name)
        tuning = (tunings or {}).get(role) or settings[f"{role}_tuning"]
        audio = Path(stems[name])
        jobs.append({
            "stem": name,
            "role": role,
            "audio": str(audio),
            "output": str(tab_path(audio)),
            "tuning": tuning,
            "strings": list(tunings_for(role)[tuning]),
        })
        if name == "other":
            warnings.append({
                "stem": name,
                "message": "no guitar stem in this folder: the tab is "
                           "written from `other`, which may hold more "
                           "than guitar"})
    return jobs, warnings


def suggest_tuning(role, tuning, lowest_pitch):
    """A preset that reaches `lowest_pitch`, when this one does not."""
    presets = tunings_for(role)
    if lowest_pitch is None or lowest_pitch >= min(presets[tuning]):
        return None
    for name, strings in presets.items():
        if min(strings) <= lowest_pitch:
            return name
    return None


# ------------------------------------------------------------------- bends

def _median3(values):
    """Knock out single-frame spikes; the ends are left as they are."""
    if len(values) < 3:
        return list(values)
    middle = [sorted(values[i - 1:i + 2])[1] for i in range(1, len(values) - 1)]
    return [values[0]] + middle + [values[-1]]


def _held(curve, frames, highest):
    """The highest (or lowest) level the curve stays at or beyond for
    `frames` frames in a row. One stray frame is not a level."""
    for level in sorted(set(curve), reverse=highest):
        run = 0
        for value in curve:
            beyond = value >= level if highest else value <= level
            run = run + 1 if beyond else 0
            if run >= frames:
                return level
    return curve[0]


def _column(index, length):
    return int(round(BEND_POSITIONS * index / max(1, length - 1)))


def read_bend(bends, steps_per_semitone=3):
    """(pitch shift, bend) for one note's Basic Pitch bend curve.

    `bends` holds one value per analysis frame, in 1/`steps_per_semitone`
    of a semitone from the note's pitch. The bend is None, or
    `{"type", "value", "points"}` with `value` and the points' heights in
    quarter steps and their positions 0..12. The shift is how many
    semitones the note itself moves so that the bend goes up from a fret:
    a string rests at its fretted pitch, so the lowest level the curve
    holds is where the fret is.

    Deliberately hard to please. Measured on real stems, most curves sit a
    step off centre and flicker by another: that is tuning and tracker
    noise, and reading it as bends puts one on a third of all notes.
    """
    if not bends or len(bends) < MIN_BEND_NOTE:
        return 0, None
    curve = _median3(list(bends))
    frames = max(MIN_BEND_FRAMES, len(curve) // 6)
    low, high = _held(curve, frames, False), _held(curve, frames, True)
    rise = (high - low) / steps_per_semitone
    if rise < QUARTER_STEP or rise > MAX_BEND:
        return 0, None
    # A bent string glides. A jump is the tracker hopping to another
    # partial or another note.
    if max(abs(a - b) for a, b in zip(curve, curve[1:])) > MAX_BEND_JUMP:
        return 0, None
    middle = (high + low) / 2
    sides = [value > middle for value in curve if value != middle]
    if sum(1 for a, b in zip(sides, sides[1:]) if a != b) >= VIBRATO_CROSSINGS:
        return 0, None

    edge = max(1, len(curve) // 6)
    starts_high = sum(curve[:edge]) / edge >= middle
    ends_high = sum(curve[-edge:]) / edge >= middle
    # A picked string starts sharp and settles: a small fall from the
    # attack is that, not a pre-bend being let down
    if starts_high and rise < 1.0:
        return 0, None

    value = max(1, int(round(rise * 2)))
    reached = [i for i, level in enumerate(curve) if level >= high]
    first = min(max(_column(reached[0], len(curve)), 1), BEND_POSITIONS)
    last = min(max(_column(reached[-1], len(curve)), 0), BEND_POSITIONS - 1)
    if starts_high and ends_high:
        kind, points = "prebend", [(0, value), (BEND_POSITIONS, value)]
    elif starts_high:
        kind = "prebend_release"
        points = [(0, value), (last, value), (BEND_POSITIONS, 0)]
    elif ends_high:
        kind = "bend"
        points = [(0, 0), (first, value), (BEND_POSITIONS, value)]
    else:
        kind = "bend_release"
        first = min(first, BEND_POSITIONS - 2)
        points = [(0, 0), (first, value), (max(last, first), value),
                  (BEND_POSITIONS, 0)]
    # Two points on one column would draw a vertical line
    tidy = []
    for point in points:
        if tidy and tidy[-1][0] == point[0]:
            tidy[-1] = point
        else:
            tidy.append(point)
    return int(round(low / steps_per_semitone)), {
        "type": kind, "value": value,
        "points": [list(point) for point in tidy]}


# ------------------------------------------------------------------ rhythm

def _triplet_beats(positions, slots):
    """Quarter-note beats whose onsets fit triplets better than the grid.

    `positions` are onsets in beats; `slots` is the straight grid's count
    of slots to the beat.
    """
    by_beat = {}
    for position in positions:
        beat = int(position)
        by_beat.setdefault(beat, []).append(position - beat)

    def miss(fraction, count):
        return abs(fraction * count - round(fraction * count)) / count

    found = set()
    for beat, fractions in by_beat.items():
        straight = sum(miss(fraction, slots) for fraction in fractions)
        triplet = sum(miss(fraction, 3) for fraction in fractions)
        inside = any(round(fraction * 3) in (1, 2) for fraction in fractions)
        if inside and triplet + 0.02 * len(fractions) < straight:
            found.add(beat)
    return found


def quantize(notes, bpm, grid=16, triplets=False):
    """Snap notes to the grid. Returns (notes in ticks, triplet beats).

    Each note keeps its pitch, amplitude and bend and gains `start` and
    `end` in ticks, 960 to the quarter. A note is never shorter than one
    grid slot.
    """
    step = BAR // grid
    per_second = bpm / 60.0                      # beats a second
    triplet_beats = set()
    if triplets:
        triplet_beats = _triplet_beats(
            [note["start"] * per_second for note in notes], TICKS // step or 1)

    def snap(seconds):
        position = seconds * per_second
        beat = int(position)
        size = TRIPLET if beat in triplet_beats else step
        return beat * TICKS + int(round((position - beat) * TICKS / size)) * size

    placed = []
    for note in notes:
        if note["end"] <= note["start"]:
            continue
        start = snap(note["start"])
        size = TRIPLET if start // TICKS in triplet_beats else step
        placed.append(dict(note, start=start,
                           end=max(snap(note["end"]), start + size)))
    return placed, triplet_beats


def group_chords(notes):
    """Notes that start in the same slot are one chord, in time order.

    The same pitch twice in a slot is one note, the louder of the two.
    """
    slots = {}
    for note in notes:
        chord = slots.setdefault(note["start"], {})
        kept = chord.get(note["pitch"])
        if kept is None or note["amplitude"] > kept["amplitude"]:
            chord[note["pitch"]] = note
    return [{"tick": tick,
             "notes": sorted(slots[tick].values(), key=lambda n: n["pitch"])}
            for tick in sorted(slots)]


def note_values(position, length):
    """Break a length inside one bar into note values Guitar Pro accepts.

    `position` is where it starts in the bar, in ticks. Returns
    [(ticks, value, dotted)] with `value` 1 for a whole note down to 64.
    Each value starts on its own grid (a quarter on a beat, an eighth on a
    half beat), which is what keeps the beats readable. The one exception
    is the syncopation every player reads at sight: a value may start
    half its own length off its grid while it stays inside the beat, as
    the eighth does in sixteenth-eighth-sixteenth. A value followed by its
    own half is then written as one dotted note.
    """
    plain = []
    while length > 0:
        for value in (1, 2, 4, 8, 16, 32, 64):
            ticks = BAR // value
            inside = (ticks < TICKS and position % (ticks // 2) == 0
                      and position // TICKS == (position + ticks - 1) // TICKS)
            if ticks <= length and (position % ticks == 0 or inside):
                plain.append((ticks, value))
                position += ticks
                length -= ticks
                break
        else:
            raise ValueError(f"{length} ticks at {position} is off the grid")
    values = []
    for ticks, value in plain:
        if values and not values[-1][2] and values[-1][0] == ticks * 2:
            whole = values.pop()
            values.append((whole[0] + ticks, whole[1], True))
        else:
            values.append((ticks, value, False))
    return values


def _voice(chords, step):
    """One voice: a chord sounds until it ends or the next one starts.

    A gap of a single grid slot is too short to be worth a rest and is
    absorbed into the chord before it.
    """
    for index, chord in enumerate(chords):
        end = max(note["end"] for note in chord["notes"])
        if index + 1 < len(chords):
            following = chords[index + 1]["tick"]
            if end > following or following - end <= step:
                end = following
        chord["end"] = end


def _pieces(start, end, triplet_beats):
    """Cut a span at barlines and at the edges of triplet beats."""
    cuts = {start, end}
    cuts.update(range((start // BAR + 1) * BAR, end, BAR))
    for beat in range(start // TICKS, (end - 1) // TICKS + 1):
        if beat in triplet_beats:
            cuts.update(edge for edge in (beat * TICKS, (beat + 1) * TICKS)
                        if start < edge < end)
    edges = sorted(cuts)
    return list(zip(edges, edges[1:]))


def layout(chords, triplet_beats=(), step=TICKS // 4):
    """Bars of beats for one voice, from fingered chords.

    Returns a list of bars; each bar is a list of beats
    `{"value", "dotted", "triplet", "rest", "notes"}` that fill it exactly.
    A note that runs past a barline, or that needs more than one note
    value, continues as ties.
    """
    _voice(chords, step)
    spans, cursor = [], 0
    for chord in chords:
        if chord["tick"] > cursor:
            spans.append((cursor, chord["tick"], None))
        spans.append((chord["tick"], chord["end"], chord))
        cursor = chord["end"]
    total = max(BAR, math.ceil(cursor / BAR) * BAR)
    if cursor < total:
        spans.append((cursor, total, None))

    bars = [[] for _ in range(total // BAR)]
    for start, end, chord in spans:
        first = True
        for begin, finish in _pieces(start, end, triplet_beats):
            if begin // TICKS in triplet_beats and finish - begin < TICKS:
                # 320 ticks is a triplet eighth, 640 a triplet quarter
                values = [(finish - begin,
                           8 if finish - begin == TRIPLET else 4, False)]
                triplet = True
            else:
                values = note_values(begin % BAR, finish - begin)
                triplet = False
            for _, value, dotted in values:
                notes = []
                if chord:
                    notes = [{"string": note["string"], "fret": note["fret"],
                              "tie": not first,
                              "bend": note.get("bend") if first else None}
                             for note in chord["notes"]]
                bars[begin // BAR].append({
                    "value": value, "dotted": dotted, "triplet": triplet,
                    "rest": chord is None, "notes": notes})
                first = False
    return bars


# --------------------------------------------------------------- fingering

def _fingerings(pitches, strings, fret_count):
    """Every way to play ascending `pitches`, one to a string.

    Lower notes go on lower strings, as chord shapes do; that also keeps
    the count small. Returns tuples of (string, fret), one per pitch.
    """
    def place(index, above):
        if index == len(pitches):
            yield ()
            return
        for string in range(above - 1, 0, -1):
            fret = pitches[index] - strings[string - 1]
            if 0 <= fret <= fret_count:
                for rest in place(index + 1, string):
                    yield ((string, fret),) + rest

    return list(place(0, len(strings) + 1))


def _candidates(notes, strings, settings, fret_count):
    """Scored ways to play one chord: (cost, hand, mean string, fingering).

    `hand` is the fret the index finger sits at. A single note can be
    reached from several hand positions, and each is its own candidate, so
    a run that stays in one position costs no shift.
    """
    weights, stretch = settings["weights"], settings["max_stretch"]
    found = []
    for fingering in _fingerings([n["pitch"] for n in notes], strings,
                                 fret_count):
        fretted = [fret for _, fret in fingering if fret > 0]
        opened = len(fingering) - len(fretted)
        cost = weights["open_string"] * opened
        cost += OPEN_BEND_PENALTY * sum(
            1 for (_, fret), note in zip(fingering, notes)
            if fret == 0 and note.get("bend"))
        used = [s for s, _ in fingering]
        # A shape on neighbouring strings can be strummed; one with a
        # string to mute in its middle is what open strings tempt it into.
        # Flat, not per string: an open bass string under one high note is
        # no harder for being five strings away
        if max(used) - min(used) + 1 > len(used):
            cost += SKIPPED_STRING_PENALTY
        string = sum(used) / len(used)
        if not fretted:
            found.append((cost, None, string, fingering))
            continue
        low, high = min(fretted), max(fretted)
        cost += weights["high_fret"] * sum(fretted) / len(fretted)
        cost += STRETCH_PENALTY * max(0, high - low - stretch)
        hands = range(max(1, high - stretch), low + 1) or [low]
        for hand in hands:
            found.append((cost, hand, string, fingering))
    found.sort(key=lambda candidate: candidate[0])
    return found[:MAX_CANDIDATES]


def assign_frets(chords, strings, settings, fret_count=FRET_COUNT):
    """Give every note a `string` and a `fret`. Returns how many were dropped.

    One Viterbi pass over the chords: the cheapest path through each
    chord's candidates, where moving the hand and crossing strings between
    chords is what a path pays for. A chord that cannot be fingered loses
    its quietest note until it can; a chord left with none is removed.
    """
    weights = settings["weights"]
    dropped = 0
    rows = []
    for chord in list(chords):
        notes = chord["notes"]
        while notes:
            options = _candidates(notes, strings, settings, fret_count)
            if options:
                break
            quietest = min(notes, key=lambda note: note["amplitude"])
            notes = [note for note in notes if note is not quietest]
            dropped += 1
        chord["notes"] = notes
        if not notes:
            chords.remove(chord)
            continue
        rows.append(options)

    totals, backs = [], []
    for row in rows:
        if not totals:
            totals.append([option[0] for option in row])
            backs.append([None] * len(row))
            continue
        before, previous = totals[-1], rows[len(totals) - 1]
        best, back = [], []
        for cost, hand, string, _ in row:
            cheapest, source = None, 0
            for index, (_, was_hand, was_string, _) in enumerate(previous):
                move = weights["string_cross"] * abs(string - was_string)
                if hand is not None and was_hand is not None:
                    move += weights["shift"] * abs(hand - was_hand)
                total = before[index] + move
                if cheapest is None or total < cheapest:
                    cheapest, source = total, index
            best.append(cheapest + cost)
            back.append(source)
        totals.append(best)
        backs.append(back)

    if rows:
        index = min(range(len(totals[-1])), key=totals[-1].__getitem__)
        for position in range(len(rows) - 1, -1, -1):
            fingering = rows[position][index][3]
            for note, (string, fret) in zip(chords[position]["notes"],
                                            fingering):
                note["string"], note["fret"] = string, fret
            index = backs[position][index]
    return dropped


# ----------------------------------------------------------------- arrange

def arrange(events, bpm, strings, settings, bend_steps=3,
            fret_count=FRET_COUNT):
    """Note events -> bars of fingered beats for one track.

    `events` are Basic Pitch's (start s, end s, pitch, amplitude, bends);
    `strings` the open strings, highest first. Returns the bars and the
    counts info.json reports.
    """
    low, high = min(strings), max(strings) + fret_count
    notes, pitches, dropped = [], Counter(), 0
    for start, end, pitch, amplitude, bends in events:
        shift, bend = read_bend(bends, bend_steps)
        pitch = int(pitch) + shift
        pitches[pitch] += 1
        if not low <= pitch <= high:
            dropped += 1
            continue
        notes.append({"start": float(start), "end": float(end),
                      "pitch": pitch, "amplitude": float(amplitude),
                      "bend": bend})

    placed, triplet_beats = quantize(
        notes, bpm, settings["grid"], settings["triplets"])
    chords = group_chords(placed)
    dropped += assign_frets(chords, strings, settings, fret_count)
    bars = layout(chords, triplet_beats, BAR // settings["grid"])

    written = [note for chord in chords for note in chord["notes"]]
    # A pitch heard three times is played, not a stray ghost note
    played = [pitch for pitch, count in pitches.items() if count >= 3]
    return {
        "bars": bars,
        "note_count": len(written),
        "dropped_note_count": dropped,
        "bend_count": sum(1 for note in written if note["bend"]),
        "lowest_pitch": min(played) if played else None,
    }


# ------------------------------------------------------------ host's side

def info_block(enabled, reason=None, version=None, tempo=None, grid=None,
               triplets=None, files=None, combined=None, failed=None,
               warnings=None):
    """The `tab` object for info.json. Every key is always present."""
    return {
        "enabled": bool(enabled),
        "reason": reason,
        "backend": BACKEND if enabled else None,
        "pyguitarpro": version,
        "tempo_used": tempo,
        "tempo_in_file": file_tempo(tempo) if tempo else None,
        "grid": grid,
        "triplets": triplets,
        "files": list(files or []),
        "combined": combined,
        "failed": list(failed or []),
        "warnings": list(warnings or []),
    }


def will_run(config, python, bpm):
    """True when a job is going to spend time writing tabs."""
    return (tab_settings(config)["enabled"] and python is not None
            and midi.resolve_tempo(bpm)[1] == "analysis")


def existing_tabs(stems):
    """Stem names that already have a `.gp5` beside their audio."""
    return [name for name, audio in stems.items()
            if os.path.exists(tab_path(audio))]


def stale_stems(block, bpm, stems):
    """Stems whose recorded tab was written at a tempo that no longer holds."""
    return midi.stale_stems(block, bpm, stems, path_for=tab_path)


def follow_renames(block, stems):
    """Point the recorded filenames at where a rename left the files."""
    return midi.follow_renames(block, stems, path_for=tab_path)


def merge_blocks(old, new):
    """Fold a partial re-run into the block already in info.json."""
    merged = midi.merge_blocks(old, new)
    if isinstance(old, dict) and merged is not new:
        redone = {entry["stem"] for entry in new["files"] + new["failed"]}
        # A warning with no stem is about the combined file, which every
        # run builds again
        kept = [entry for entry in old.get("warnings") or []
                if isinstance(entry, dict) and entry.get("stem")
                and entry["stem"] not in redone]
        merged["warnings"] = kept + new["warnings"]
        merged["combined"] = new["combined"] or old.get("combined")
    return merged


def write_tabs(stems, config, bpm, python, notes, title=None, combined=None,
               problems=None, log=None, timeout=600, run=subprocess.run,
               only=None, tunings=None):
    """Write a `.gp5` beside each guitar and bass stem. Returns the info block.

    `notes` maps stem name -> that stem's note-event file, as the MIDI
    worker wrote it; `problems` maps stem name -> why it has none.
    `combined` is where the file holding every tab track goes. `only`
    restricts the run to those stems and `tunings` overrides the configured
    presets per role.
    """
    def note(message):
        if log:
            log(message)

    settings = tab_settings(config)
    if not settings["enabled"]:
        return info_block(False, reason="disabled in config")
    if python is None:
        note(f"{midi.VENV_NAME} not found; skipping tabs")
        return info_block(True, reason=midi.NOT_INSTALLED)
    tempo, source = midi.resolve_tempo(bpm)
    shape = {"tempo": tempo, "grid": settings["grid"],
             "triplets": settings["triplets"]}
    if source != "analysis":
        return info_block(True, reason="no tempo detected; run analyze first",
                          grid=settings["grid"], triplets=settings["triplets"])

    jobs, warnings = plan_jobs(stems, settings, only, tunings)
    if not jobs:
        return info_block(True, reason="no guitar or bass stems", **shape)

    failed, ready = [], []
    for job in jobs:
        path = (notes or {}).get(job["stem"])
        if path and os.path.exists(path):
            ready.append(dict(job, notes=str(path)))
        else:
            failed.append({"stem": job["stem"],
                           "error": (problems or {}).get(job["stem"])
                           or "Basic Pitch gave no note events"})
    if not ready:
        return info_block(True, reason=failed[0]["error"], failed=failed,
                          warnings=warnings, **shape)

    request = {
        "tempo": tempo,
        "title": gp_text(title, Path(combined).stem if combined else ""),
        "settings": {key: settings[key] for key in
                     ("grid", "triplets", "max_stretch", "weights")},
        "jobs": ready,
        "combined": None,
    }
    if combined:
        # Built from the files on disk, so redoing one stem keeps the
        # others; the worker skips the ones that do not exist
        order = settings["stems"] + sorted(set(stems) - set(settings["stems"]))
        request["combined"] = {
            "output": str(combined),
            "sources": [str(tab_path(stems[name])) for name in order
                        if name in stems]}

    payload, stopped = midi.run_json_worker(
        "centrifugue_tab_worker.py", request, python, timeout, run)
    if stopped:
        note(f"tab {stopped}")
        for target in [job["output"] for job in ready] + (
                [str(combined)] if combined else []):
            try:
                os.unlink(target + ".tmp")
            except OSError:
                pass

    by_stem = {job["stem"]: job for job in ready}
    files = []
    for entry in payload.get("files") or []:
        job = by_stem.get(entry.get("stem"))
        if not job:
            continue
        suggestion = suggest_tuning(job["role"], job["tuning"],
                                    entry.get("lowest_pitch"))
        files.append({
            "stem": job["stem"],
            "filename": entry.get("filename"),
            "tuning": job["tuning"],
            "note_count": entry.get("note_count"),
            "dropped_note_count": entry.get("dropped_note_count"),
            "bend_count": entry.get("bend_count"),
            "suggested_tuning": suggestion,
        })
        if suggestion:
            warnings.append({
                "stem": job["stem"],
                "message": f"this stem goes below the {job['tuning']} "
                           f"tuning; {suggestion} would reach its low notes"})
    if payload.get("combined_error"):
        # The per-stem files stand; `stem` is None because it is about
        # the file that holds them all
        warnings.append({
            "stem": None,
            "message": "the file with every tab track was not written: "
                       + str(payload["combined_error"])})
    failed += [{"stem": entry.get("stem"), "error": entry.get("error")}
               for entry in payload.get("failed") or []
               if entry.get("stem") in by_stem]
    accounted = {entry["stem"] for entry in files + failed}
    cause = payload.get("error") or stopped or "worker gave no result"
    failed += [{"stem": job["stem"], "error": cause}
               for job in ready if job["stem"] not in accounted]
    for entry in failed:
        note(f"tab failed for {entry['stem']}: {entry['error']}")

    return info_block(
        True, version=payload.get("pyguitarpro"), files=files,
        combined=payload.get("combined"), failed=failed, warnings=warnings,
        reason=None if files else cause, **shape)
