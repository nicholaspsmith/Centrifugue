"""The `.gp5` writer, checked by reading back what it wrote.

Needs PyGuitarPro, which lives in venv-basicpitch and not in the host's
Python: without it these tests are skipped.

    uvx --python 3.13 --with pyguitarpro==0.11 pytest -q
"""

import json
from pathlib import Path

import pytest

import centrifugue_tab as tab
import centrifugue_tab_worker as worker

guitarpro = pytest.importorskip("guitarpro")

FIXTURES = Path(__file__).parent / "fixtures"
SETTINGS = {key: tab.DEFAULT_SETTINGS[key]
            for key in ("grid", "triplets", "max_stretch", "weights")}
GLIDE_UP = [0] * 8 + [1, 2, 3, 4, 5] + [6] * 12       # a whole step, in thirds


def _event(beat, beats, pitch, amplitude=0.5, bends=None, bpm=143.55):
    second = 60.0 / bpm
    return [beat * second, (beat + beats) * second, pitch, amplitude, bends]


RIFF = [_event(0, 1, 38), _event(1, 0.5, 41), _event(1.5, 0.5, 43),
        _event(2, 1, 50), _event(2, 1, 57), _event(2, 1, 62),
        _event(3.5, 1, 64, bends=GLIDE_UP), _event(5, 2, 20)]


def _job(tmp_path, stem, events, tuning="standard"):
    role = tab.role_of(stem)
    notes = tmp_path / f"{stem}.notes.json"
    notes.write_text(json.dumps({"stem": stem, "bend_steps_per_semitone": 3,
                                 "events": events}))
    return {"stem": stem, "role": role, "notes": str(notes),
            "output": str(tmp_path / f"{stem}_144bpm_Dmin.gp5"),
            "tuning": tuning,
            "strings": list(tab.tunings_for(role)[tuning])}


def _request(jobs, combined=None, title="A Song"):
    return {"tempo": 143.55, "title": title, "settings": SETTINGS,
            "jobs": jobs, "combined": combined}


def _played(track):
    return [note for measure in track.measures
            for beat in measure.voices[0].beats for note in beat.notes
            if note.type == guitarpro.NoteType.normal]


def _assert_bars_are_full(song):
    for track in song.tracks:
        for measure in track.measures:
            assert sum(beat.duration.time
                       for beat in measure.voices[0].beats) == tab.BAR


def test_a_written_tab_reads_back_with_its_tempo_tuning_and_notes(tmp_path):
    job = _job(tmp_path, "guitar", RIFF, tuning="drop_d")
    files, failed, combined = worker.write_tabs(_request([job]), guitarpro)

    assert failed == [] and combined is None
    assert files == [{"stem": "guitar", "filename": "guitar_144bpm_Dmin.gp5",
                      "note_count": 7, "dropped_note_count": 1,
                      "bend_count": 1, "lowest_pitch": None}]

    song = guitarpro.parse(job["output"])
    assert song.versionTuple == (5, 1, 0)
    assert (song.title, song.tempo) == ("A Song", 144)
    track = song.tracks[0]
    assert track.name == "Guitar"
    assert [string.value for string in track.strings] == [
        64, 59, 55, 50, 45, 38]
    assert track.channel.instrument == 30

    notes = _played(track)
    assert len(notes) == 7
    # Every note sounds the pitch it was given, on a string of this tuning
    assert sorted(track.strings[note.string - 1].value + note.value
                  for note in notes) == [38, 41, 43, 50, 57, 62, 64]
    bends = [note.effect.bend for note in notes if note.effect.bend]
    assert len(bends) == 1
    assert bends[0].type == guitarpro.BendType.bend
    assert bends[0].value == 100                     # a whole step
    assert max(point.value for point in bends[0].points) == 4
    # The bent note starts on the last eighth and is tied over the barline
    ties = [note for beat in track.measures[1].voices[0].beats
            for note in beat.notes if note.type == guitarpro.NoteType.tie]
    assert len(ties) == 1
    _assert_bars_are_full(song)
    assert not list(tmp_path.glob("*.tmp"))


def test_a_bass_tab_has_the_strings_of_its_tuning(tmp_path):
    events = [_event(beat, 1, pitch) for beat, pitch in enumerate((23, 28, 33))]
    job = _job(tmp_path, "bass", events, tuning="bass_5_string")
    worker.write_tabs(_request([job]), guitarpro)

    track = guitarpro.parse(job["output"]).tracks[0]
    assert track.name == "Bass"
    assert [string.value for string in track.strings] == [43, 38, 33, 28, 23]
    assert track.channel.instrument == 33
    assert [(note.string, note.value) for note in _played(track)] == [
        (5, 0), (4, 0), (3, 0)]


def test_triplets_are_written_as_tuplets(tmp_path):
    events = [_event(index / 3, 1 / 3, 60 + index) for index in range(3)]
    job = _job(tmp_path, "guitar", events)
    request = _request([job])
    request["settings"] = dict(SETTINGS, triplets=True)
    worker.write_tabs(request, guitarpro)

    song = guitarpro.parse(job["output"])
    beats = song.tracks[0].measures[0].voices[0].beats
    assert [(beat.duration.value, beat.duration.tuplet.enters,
             beat.duration.tuplet.times) for beat in beats[:3]] == [(8, 3, 2)] * 3
    _assert_bars_are_full(song)


def test_the_combined_file_holds_every_tab_track(tmp_path):
    guitar = _job(tmp_path, "guitar", RIFF)
    bass = _job(tmp_path, "bass", [_event(0, 1, 28), _event(9, 1, 31)])
    wanted = {"output": str(tmp_path / "a-song.gp5"),
              "sources": [guitar["output"], str(tmp_path / "other.gp5"),
                          bass["output"]]}
    files, failed, combined = worker.write_tabs(
        _request([guitar, bass], wanted), guitarpro)

    assert failed == [] and combined == "a-song.gp5"
    song = guitarpro.parse(wanted["output"])
    assert (song.title, song.tempo) == ("A Song", 144)
    assert [track.name for track in song.tracks] == ["Guitar", "Bass"]
    assert [len(track.strings) for track in song.tracks] == [6, 4]
    # The shorter track is padded with rests to the length of the longer
    assert [len(track.measures) for track in song.tracks] == [3, 3]
    assert len(_played(song.tracks[0])) == files[0]["note_count"]
    assert len(_played(song.tracks[1])) == 2
    assert len({track.channel.channel for track in song.tracks}) == 2
    _assert_bars_are_full(song)


@pytest.mark.parametrize("title, written", [
    ("日本語の曲 🎸", ""),
    ("Кино - Группа крови", ""),
    ("Dvořák: Humoresque", "Dvorák: Humoresque"),
    ("x" * 400, "x" * 255),
])
def test_any_title_can_be_written(tmp_path, title, written):
    job = _job(tmp_path, "bass", [_event(0, 1, 28)])
    wanted = {"output": str(tmp_path / "a-song.gp5"),
              "sources": [job["output"]]}
    files, failed, combined = worker.write_tabs(
        _request([job], wanted, title=title), guitarpro)

    assert failed == [] and combined == "a-song.gp5"
    assert guitarpro.parse(job["output"]).title == written
    assert guitarpro.parse(wanted["output"]).title == written


def test_a_combined_file_that_fails_says_why(tmp_path):
    job = _job(tmp_path, "bass", [_event(0, 1, 28)])
    wanted = {"output": str(tmp_path / "missing" / "a-song.gp5"),
              "sources": [job["output"]]}
    reports = []
    files, failed, combined = worker.write_tabs(
        _request([job], wanted), guitarpro,
        checkpoint=lambda *report: reports.append(report))

    assert [f["stem"] for f in files] == ["bass"] and failed == []
    assert combined is None
    assert reports[-1][2] is None and "No such file" in reports[-1][3]


def test_the_combined_file_takes_the_tempo_asked_for(tmp_path):
    job = _job(tmp_path, "bass", [_event(0, 1, 28)])
    worker.write_tabs(_request([job]), guitarpro)
    wanted = {"output": str(tmp_path / "a-song.gp5"),
              "sources": [job["output"]]}
    request = dict(_request([], wanted), tempo=98.2)
    worker.write_tabs(request, guitarpro)
    assert guitarpro.parse(wanted["output"]).tempo == 98


def test_redoing_one_stem_keeps_the_others_in_the_combined_file(tmp_path):
    guitar = _job(tmp_path, "guitar", RIFF)
    bass = _job(tmp_path, "bass", [_event(0, 1, 28)])
    wanted = {"output": str(tmp_path / "a-song.gp5"),
              "sources": [guitar["output"], bass["output"]]}
    worker.write_tabs(_request([guitar, bass], wanted), guitarpro)

    bass = _job(tmp_path, "bass", [_event(0, 1, 23), _event(1, 1, 28)],
                tuning="bass_5_string")
    worker.write_tabs(_request([bass], wanted), guitarpro)

    song = guitarpro.parse(wanted["output"])
    assert [track.name for track in song.tracks] == ["Guitar", "Bass"]
    assert len(song.tracks[1].strings) == 5
    assert len(_played(song.tracks[1])) == 2


def test_one_stem_failing_does_not_stop_the_rest(tmp_path):
    broken = _job(tmp_path, "guitar", RIFF)
    Path(broken["notes"]).write_text("not json")
    bass = _job(tmp_path, "bass", [_event(0, 1, 28)])
    reports = []
    files, failed, _ = worker.write_tabs(
        _request([broken, bass]), guitarpro,
        checkpoint=lambda files, failed, combined, problem: reports.append(
            ([f["stem"] for f in files], [f["stem"] for f in failed])))

    assert [f["stem"] for f in files] == ["bass"]
    assert [f["stem"] for f in failed] == ["guitar"]
    assert reports == [([], ["guitar"]), (["bass"], ["guitar"])]
    assert not Path(broken["output"]).exists()


def test_a_failed_write_leaves_no_partial_file(tmp_path):
    job = _job(tmp_path, "bass", [_event(0, 1, 28)])
    job["output"] = str(tmp_path / "missing" / "bass.gp5")
    files, failed, _ = worker.write_tabs(_request([job]), guitarpro)
    assert files == [] and failed[0]["stem"] == "bass"

    def refuse(song, stream, version):
        stream.write(b"half")
        raise OSError("disk full")

    target = tmp_path / "bass.gp5"
    with pytest.raises(OSError):
        worker.write_song(refuse, None, target)
    assert list(tmp_path.glob("bass.gp5*")) == []


def test_the_worker_answers_through_its_result_file(tmp_path):
    job = _job(tmp_path, "bass", [_event(0, 1, 28)])
    asked, answer = tmp_path / "jobs.json", tmp_path / "result.json"
    asked.write_text(json.dumps(_request([job])))

    assert worker.main([str(asked), str(answer)]) == 0
    result = json.loads(answer.read_text())
    assert result["error"] is None and result["failed"] == []
    assert result["pyguitarpro"] == "0.11"
    assert [f["filename"] for f in result["files"]] == ["bass_144bpm_Dmin.gp5"]


def test_bend_sizes_match_a_file_guitar_pro_8_wrote():
    # tests/fixtures/gp8_bends.gp5 was exported by Guitar Pro 8.1.3, where
    # its first bar reads 1/4, 1/2, full and 1 1/2. Whatever it stored for
    # those is what this writer must store for the same bends.
    song = guitarpro.parse(str(FIXTURES / "gp8_bends.gp5"))
    theirs = [note.effect.bend
              for beat in song.tracks[0].measures[0].voices[0].beats
              for note in beat.notes]
    assert len(theirs) == 4
    for quarter_steps, bend in zip((1, 2, 4, 6), theirs):
        ours = worker._bend(guitarpro.models, {
            "type": "bend", "value": quarter_steps,
            "points": [[0, 0], [6, quarter_steps], [12, quarter_steps]]})
        assert ours.type == bend.type
        assert ours.value == bend.value
        assert max(p.value for p in ours.points) == max(
            p.value for p in bend.points)
        assert (ours.points[0].position, ours.points[-1].position) == (
            bend.points[0].position, bend.points[-1].position)

    kinds = [note.effect.bend.type
             for beat in song.tracks[0].measures[1].voices[0].beats
             for note in beat.notes if note.effect.bend]
    assert kinds == [worker._bend(guitarpro.models, {
        "type": name, "value": 4, "points": []}).type
        for name in ("bend_release", "prebend", "prebend_release")]
