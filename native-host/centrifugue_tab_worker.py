"""Write Guitar Pro tabs. Runs under venv-basicpitch, never the host.

    centrifugue_tab_worker.py <request.json> <result.json>

`request.json` is what centrifugue_tab.write_tabs wrote: a tempo, a title,
the arranging settings, a list of {stem, role, notes, output, strings} and
optionally a `combined` file to assemble from the per-stem ones. The
arranging is centrifugue_tab's; this file only turns its bars into
PyGuitarPro objects, which is the one thing that needs the library.

The answer goes to `result.json`, rewritten after every stem.
"""

import json
import os
import sys
from pathlib import Path

import centrifugue_tab as tab

# GP5.1: the newest format PyGuitarPro writes, and one Guitar Pro 8 opens
GP5 = (5, 1, 0)

# General MIDI programs for playback
INSTRUMENTS = {"guitar": 30, "bass": 33}     # distortion guitar, fingered bass
OTHER_INSTRUMENT = 27                        # clean electric

BEND_TYPES = {"bend": "bend", "bend_release": "bendRelease",
              "prebend": "prebend", "prebend_release": "prebendRelease"}


def _bend(gp, bend):
    effect = gp.BendEffect(type=getattr(gp.BendType, BEND_TYPES[bend["type"]]))
    # The effect's own value is in the file's units, 100 to a whole step;
    # the points are in PyGuitarPro's, which are quarter steps
    effect.value = bend["value"] * 25
    effect.points = [gp.BendPoint(position=position, value=value)
                     for position, value in bend["points"]]
    return effect


def _fill(gp, measure, bar):
    voice = measure.voices[0]
    for item in bar:
        duration = gp.Duration(value=item["value"], isDotted=item["dotted"])
        if item["triplet"]:
            duration.tuplet = gp.Tuplet(enters=3, times=2)
        beat = gp.Beat(voice, duration=duration)
        beat.status = gp.BeatStatus.rest if item["rest"] else gp.BeatStatus.normal
        for spec in item["notes"]:
            note = gp.Note(beat, value=spec["fret"], string=spec["string"],
                           type=gp.NoteType.tie if spec["tie"]
                           else gp.NoteType.normal)
            if spec.get("bend"):
                note.effect.bend = _bend(gp, spec["bend"])
            beat.notes.append(note)
        voice.beats.append(beat)


def _rest_bar():
    return [{"value": 1, "dotted": False, "triplet": False, "rest": True,
             "notes": []}]


def build_song(gp, title, tempo, tracks):
    """A Song with one track per entry of `tracks`.

    Each entry is {name, stem, role, strings, bars}; shorter tracks are
    padded with whole-bar rests so every track has every bar.
    """
    song = gp.Song()
    song.title = tab.gp_text(title)
    song.tempo = tab.file_tempo(tempo)
    count = max([len(track["bars"]) for track in tracks] + [1])
    song.measureHeaders = [
        gp.MeasureHeader(number=index + 1,
                         start=gp.Duration.quarterTime + index * tab.BAR)
        for index in range(count)]
    song.tracks = []
    for index, spec in enumerate(tracks):
        track = gp.Track(song, number=index + 1, name=spec["name"],
                         fretCount=tab.FRET_COUNT, measures=[])
        track.strings = [gp.GuitarString(number + 1, value)
                         for number, value in enumerate(spec["strings"])]
        program = (INSTRUMENTS.get(spec["role"]) if spec["stem"] != "other"
                   else OTHER_INSTRUMENT)
        # Two channels a track, as Guitar Pro lays them out; 9 is drums
        channel = index * 2 if index < 4 else index * 2 + 2
        track.channel = gp.MidiChannel(channel=channel,
                                       effectChannel=channel + 1,
                                       instrument=program)
        for number, header in enumerate(song.measureHeaders):
            measure = gp.Measure(track, header)
            _fill(gp, measure, spec["bars"][number]
                  if number < len(spec["bars"]) else _rest_bar())
            track.measures.append(measure)
        song.tracks.append(track)
    return song


def combine(gp, songs, title, tempo):
    """One Song holding every track of `songs`, which share a tempo."""
    merged = songs[0]
    merged.title = tab.gp_text(title) or merged.title
    merged.tempo = tab.file_tempo(tempo)
    for song in songs[1:]:
        for track in song.tracks:
            while len(merged.measureHeaders) < len(track.measures):
                number = len(merged.measureHeaders)
                header = gp.MeasureHeader(
                    number=number + 1,
                    start=gp.Duration.quarterTime + number * tab.BAR)
                merged.measureHeaders.append(header)
                for existing in merged.tracks:
                    padding = gp.Measure(existing, header)
                    _fill(gp, padding, _rest_bar())
                    existing.measures.append(padding)
            index = len(merged.tracks)
            track.song = merged
            track.number = index + 1
            channel = index * 2 if index < 4 else index * 2 + 2
            track.channel.channel = channel
            track.channel.effectChannel = channel + 1
            for number, header in enumerate(merged.measureHeaders):
                if number < len(track.measures):
                    track.measures[number].header = header
                else:
                    padding = gp.Measure(track, header)
                    _fill(gp, padding, _rest_bar())
                    track.measures.append(padding)
            merged.tracks.append(track)
    return merged


def write_song(gp_write, song, path):
    """Written beside the target and renamed: never a half-written tab."""
    path = Path(path)
    partial = path.with_name(path.name + ".tmp")
    try:
        with open(partial, "wb") as stream:
            gp_write(song, stream, version=GP5)
        os.replace(partial, path)
    except Exception:
        try:
            partial.unlink()
        except OSError:
            pass
        raise


def track_name(job):
    return {"guitar": "Guitar", "bass": "Bass"}.get(
        job["stem"], job["stem"].replace("_", " ").title())


def write_tabs(request, guitarpro, checkpoint=None):
    """Run every job; one stem failing does not stop the rest.

    Returns (files, failed, combined filename or None). `checkpoint` is
    called with those, and with why the combined file failed, as they
    change.
    """
    files, failed = [], []
    tempo, title = request["tempo"], request.get("title")
    for job in request.get("jobs") or []:
        try:
            data = json.loads(Path(job["notes"]).read_text())
            arranged = tab.arrange(
                data["events"], tempo, job["strings"], request["settings"],
                bend_steps=data.get("bend_steps_per_semitone") or 3)
            song = build_song(guitarpro.models, title, tempo, [{
                "name": track_name(job), "stem": job["stem"],
                "role": job["role"], "strings": job["strings"],
                "bars": arranged["bars"]}])
            write_song(guitarpro.write, song, job["output"])
        except Exception as exc:  # noqa: BLE001 - reported per stem
            failed.append({"stem": job["stem"], "error": str(exc)[:300]})
        else:
            files.append({
                "stem": job["stem"],
                "filename": Path(job["output"]).name,
                "note_count": arranged["note_count"],
                "dropped_note_count": arranged["dropped_note_count"],
                "bend_count": arranged["bend_count"],
                "lowest_pitch": arranged["lowest_pitch"],
            })
        if checkpoint:
            checkpoint(files, failed, None, None)

    combined = problem = None
    wanted = request.get("combined")
    if wanted:
        sources = [path for path in wanted["sources"] if os.path.exists(path)]
        try:
            if sources:
                songs = [guitarpro.parse(path) for path in sources]
                write_song(guitarpro.write,
                           combine(guitarpro.models, songs, title, tempo),
                           wanted["output"])
                combined = Path(wanted["output"]).name
        except Exception as exc:  # noqa: BLE001 - the per-stem files stand
            problem = str(exc)[:300] or type(exc).__name__
        if checkpoint:
            checkpoint(files, failed, combined, problem)
    return files, failed, combined


def write_result(path, result):
    """Replace the result file in one step; the host may read it any time."""
    partial = path.with_name(path.name + ".tmp")
    partial.write_text(json.dumps(result))
    os.replace(partial, path)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    request, response = Path(argv[0]), Path(argv[1])
    payload = json.loads(request.read_text())

    result = {"pyguitarpro": None, "files": [], "failed": [],
              "combined": None, "combined_error": None, "error": None}
    try:
        from importlib.metadata import version
        import guitarpro
        result["pyguitarpro"] = version("pyguitarpro")
    except Exception as exc:  # noqa: BLE001 - a venv without it must answer
        result["error"] = (f"PyGuitarPro could not load: {exc}; "
                           "run install.sh")[:300]
        write_result(response, result)
        return 1

    def checkpoint(files, failed, combined, problem):
        write_result(response, dict(result, files=files, failed=failed,
                                    combined=combined, combined_error=problem))

    checkpoint([], [], None, None)
    write_tabs(payload, guitarpro, checkpoint)
    return 0


if __name__ == "__main__":
    sys.exit(main())
