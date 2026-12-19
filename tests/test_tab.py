"""Tab arranging: rhythm, fingering, bends, tunings and the info block.

No model runs here. The notes are made up, and the worker subprocess is
replaced by a function that writes the result file the real one would.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import centrifugue_config as config
import centrifugue_midi as midi
import centrifugue_tab as tab
import centrifugue_tab_worker as tab_worker

INFO_KEYS = {"enabled", "reason", "backend", "pyguitarpro", "tempo_used",
             "tempo_in_file", "grid", "triplets", "files", "combined",
             "failed", "warnings"}
GUITAR = tab.GUITAR_TUNINGS["standard"]
BASS = tab.BASS_TUNINGS["standard"]
SETTINGS = tab.tab_settings({})
BEAT = tab.TICKS


def _event(beat, beats, pitch, amplitude=0.5, bends=None, bpm=120.0):
    """A Basic Pitch note event that starts on `beat` at `bpm`."""
    second = 60.0 / bpm
    return [beat * second, (beat + beats) * second, pitch, amplitude, bends]


def _note(start, end, pitch, amplitude=0.5):
    return {"start": start, "end": end, "pitch": pitch,
            "amplitude": amplitude, "bend": None}


def _chords(*groups, bend=None):
    """One chord every half beat; later notes of a chord are louder."""
    chords = []
    for index, group in enumerate(groups):
        pitches = sorted(group if isinstance(group, (list, tuple)) else [group])
        chords.append({"tick": index * 480, "notes": [
            {"pitch": pitch, "amplitude": 0.5 + 0.01 * place,
             "end": index * 480 + 480, "bend": bend}
            for place, pitch in enumerate(pitches)]})
    return chords


def _fingered(strings, *groups, settings=SETTINGS, bend=None):
    chords = _chords(*groups, bend=bend)
    dropped = tab.assign_frets(chords, strings, settings)
    return dropped, [[(note["string"], note["fret"]) for note in chord["notes"]]
                     for chord in chords]


def _ticks(beat):
    length = tab.BAR // beat["value"]
    if beat["dotted"]:
        length = length * 3 // 2
    if beat["triplet"]:
        length = length * 2 // 3
    return length


# -- settings ---------------------------------------------------------------

def test_settings_default_when_the_block_is_missing_or_wrong():
    for broken in (None, {}, {"tab": "nope"}, {"tab": []}):
        assert tab.tab_settings(broken) == tab.DEFAULT_SETTINGS


def test_the_shipped_config_carries_the_tab_defaults():
    assert config.DEFAULT_CONFIG["tab"] == tab.DEFAULT_SETTINGS


def test_settings_fall_back_per_field():
    settings = tab.tab_settings({"tab": {
        "enabled": False, "grid": 7, "triplets": 1, "max_stretch": "4",
        "guitar_tuning": "nope", "bass_tuning": "bass_drop_d",
        "weights": {"shift": 2, "high_fret": -1, "open_string": -0.5,
                    "string_cross": float("inf"), "nope": 3}}})
    assert settings["enabled"] is False
    assert settings["grid"] == 16
    assert settings["triplets"] is False
    assert settings["max_stretch"] == 4
    assert settings["guitar_tuning"] == "standard"
    assert settings["bass_tuning"] == "bass_drop_d"
    assert settings["weights"] == {"shift": 2.0, "high_fret": 0.2,
                                   "open_string": -0.5, "string_cross": 0.3}


def test_a_guitar_cannot_take_a_bass_tuning():
    settings = tab.tab_settings({"tab": {"guitar_tuning": "bass_5_string",
                                         "bass_tuning": "drop_d"}})
    assert settings["guitar_tuning"] == "standard"
    assert settings["bass_tuning"] == "standard"


def test_drums_are_never_tabbed_even_when_asked_for():
    settings = tab.tab_settings({"tab": {"stems": ["drums", "bass", "bass"]}})
    assert settings["stems"] == ["bass"]


def test_a_bad_stem_list_falls_back_whole():
    assert tab.tab_settings({"tab": {"stems": ["bass", 3]}})["stems"] == [
        "guitar", "other", "bass"]


# -- tunings ----------------------------------------------------------------

def test_tuning_presets_are_the_open_strings_highest_first():
    assert tab.GUITAR_TUNINGS == {
        "standard": (64, 59, 55, 50, 45, 40),            # E B G D A E
        "drop_d": (64, 59, 55, 50, 45, 38),
        "d_standard": (62, 57, 53, 48, 43, 38),
        "drop_c": (62, 57, 53, 48, 43, 36),
        "drop_b": (61, 56, 52, 47, 42, 35),
        "b_standard_7": (64, 59, 55, 50, 45, 40, 35),
    }
    assert tab.BASS_TUNINGS == {
        "standard": (43, 38, 33, 28),                    # G D A E
        "bass_drop_d": (43, 38, 33, 26),
        "bass_5_string": (43, 38, 33, 28, 23),
    }


def test_a_preset_knows_which_instrument_it_is_for():
    assert tab.tuning_roles("standard") == ["guitar", "bass"]
    assert tab.tuning_roles("drop_b") == ["guitar"]
    assert tab.tuning_roles("bass_5_string") == ["bass"]
    assert tab.tuning_roles("nope") == []


def test_a_lower_tuning_is_suggested_only_when_the_notes_need_one():
    assert tab.suggest_tuning("guitar", "standard", 40) is None
    assert tab.suggest_tuning("guitar", "standard", None) is None
    assert tab.suggest_tuning("guitar", "standard", 38) == "drop_d"
    assert tab.suggest_tuning("guitar", "standard", 35) == "drop_b"
    assert tab.suggest_tuning("bass", "standard", 23) == "bass_5_string"
    # Lower than any preset reaches: nothing to suggest
    assert tab.suggest_tuning("guitar", "standard", 20) is None


# -- which stems ------------------------------------------------------------

def _stems(tmp_path, *names):
    stems = {}
    for name in names:
        path = tmp_path / f"{name}_120bpm_Amin.flac"
        path.write_bytes(b"\x00")
        stems[name] = path
    return stems


def test_other_stands_in_only_when_there_is_no_guitar_stem(tmp_path):
    six = _stems(tmp_path, "guitar", "other", "bass", "vocals")
    jobs, warnings = tab.plan_jobs(six, SETTINGS)
    assert [job["stem"] for job in jobs] == ["guitar", "bass"]
    assert warnings == []

    four = _stems(tmp_path, "other", "bass", "vocals", "drums")
    jobs, warnings = tab.plan_jobs(four, SETTINGS)
    assert [job["stem"] for job in jobs] == ["other", "bass"]
    assert [w["stem"] for w in warnings] == ["other"]
    assert "no guitar stem" in warnings[0]["message"]


def test_asking_for_other_by_name_overrides_the_guitar_stem(tmp_path):
    stems = _stems(tmp_path, "guitar", "other", "bass")
    jobs, _ = tab.plan_jobs(stems, SETTINGS, only=["other"])
    assert [job["stem"] for job in jobs] == ["other"]


def test_jobs_carry_the_role_the_tuning_and_where_the_tab_goes(tmp_path):
    stems = _stems(tmp_path, "guitar", "bass")
    jobs, _ = tab.plan_jobs(stems, SETTINGS, tunings={"guitar": "drop_d"})
    guitar, bass = jobs
    assert (guitar["role"], guitar["tuning"]) == ("guitar", "drop_d")
    assert guitar["strings"] == [64, 59, 55, 50, 45, 38]
    assert guitar["output"] == str(tmp_path / "guitar_120bpm_Amin.gp5")
    assert (bass["role"], bass["tuning"]) == ("bass", "standard")
    assert bass["strings"] == [43, 38, 33, 28]


# -- quantizer --------------------------------------------------------------

def test_onsets_snap_to_the_nearest_sixteenth():
    # 120 BPM: a beat is half a second, a sixteenth 0.125 s
    placed, _ = tab.quantize([_note(0.26, 0.49, 60), _note(0.99, 1.52, 62)],
                             120.0)
    assert [(n["start"], n["end"]) for n in placed] == [(480, 960), (1920, 2880)]


def test_the_grid_is_configurable():
    note = [_note(0.13, 0.5, 60)]
    assert tab.quantize(note, 120.0, grid=16)[0][0]["start"] == 240
    assert tab.quantize(note, 120.0, grid=8)[0][0]["start"] == 480
    assert tab.quantize(note, 120.0, grid=4)[0][0]["start"] == 0


def test_a_note_is_never_shorter_than_one_slot():
    placed, _ = tab.quantize([_note(0.5, 0.51, 60)], 120.0)
    assert (placed[0]["start"], placed[0]["end"]) == (960, 1200)


def test_the_tempo_decides_where_a_second_lands():
    placed, _ = tab.quantize([_note(1.0, 1.5, 60)], 90.0)
    assert placed[0]["start"] == 1440            # 1.5 beats


def test_triplets_are_found_only_when_asked_for():
    third = 0.5 / 3
    notes = [_note(index * third, (index + 1) * third, 60 + index)
             for index in range(3)]
    placed, beats = tab.quantize(notes, 120.0, triplets=True)
    assert beats == {0}
    assert [n["start"] for n in placed] == [0, 320, 640]

    placed, beats = tab.quantize(notes, 120.0)
    assert beats == set()
    assert [n["start"] for n in placed] == [0, 240, 720]


def test_straight_sixteenths_are_not_mistaken_for_triplets():
    notes = [_note(index * 0.125, (index + 1) * 0.125, 60) for index in range(8)]
    placed, beats = tab.quantize(notes, 120.0, triplets=True)
    assert beats == set()
    assert [n["start"] for n in placed] == [index * 240 for index in range(8)]


def test_onsets_in_one_slot_form_one_chord():
    chords = tab.group_chords([
        dict(_note(0, 480, 64), start=0), dict(_note(0, 480, 60), start=0),
        dict(_note(0, 480, 60, amplitude=0.9), start=0),
        dict(_note(0, 480, 67), start=480)])
    assert [chord["tick"] for chord in chords] == [0, 480]
    assert [note["pitch"] for note in chords[0]["notes"]] == [60, 64]
    # The same pitch twice in a slot is one note, the louder one
    assert chords[0]["notes"][0]["amplitude"] == 0.9


# -- note values ------------------------------------------------------------

def test_lengths_become_single_note_values_where_one_fits():
    assert tab.note_values(0, 3840) == [(3840, 1, False)]
    assert tab.note_values(0, 960) == [(960, 4, False)]
    assert tab.note_values(1200, 240) == [(240, 16, False)]


def test_a_value_and_its_half_are_written_dotted():
    assert tab.note_values(0, 1440) == [(1440, 4, True)]
    assert tab.note_values(0, 2880) == [(2880, 2, True)]
    assert tab.note_values(0, 720) == [(720, 8, True)]


def test_a_length_that_crosses_a_beat_splits_on_the_beat():
    # An eighth starting on the last sixteenth of a beat would hide the
    # next beat: two tied sixteenths show it
    assert tab.note_values(720, 480) == [(240, 16, False), (240, 16, False)]
    assert tab.note_values(480, 960) == [(480, 8, False), (480, 8, False)]
    assert tab.note_values(0, 2400) == [(1920, 2, False), (480, 8, False)]


def test_syncopation_inside_a_beat_is_one_note():
    # sixteenth-eighth-sixteenth, and sixteenth-dotted eighth
    assert tab.note_values(240, 480) == [(480, 8, False)]
    assert tab.note_values(240, 720) == [(720, 8, True)]
    # ...but an eighth a thirty-second in is on nobody's grid
    assert tab.note_values(120, 480) == [(240, 16, False), (240, 16, False)]


def test_every_length_on_the_grid_is_filled_exactly():
    step = tab.BAR // 32
    for position in range(0, tab.BAR, step):
        for length in range(step, tab.BAR - position + 1, step):
            values = tab.note_values(position, length)
            assert sum(ticks for ticks, _, _ in values) == length
            for ticks, value, dotted in values:
                assert value in (1, 2, 4, 8, 16, 32, 64)
                assert ticks == tab.BAR // value * (3 if dotted else 2) // 2


def test_a_length_off_the_grid_is_refused():
    with pytest.raises(ValueError):
        tab.note_values(0, 100)


# -- bars, rests and ties ---------------------------------------------------

def _fingered_chord(tick, end, string=1, fret=0, bend=None):
    return {"tick": tick, "notes": [{"pitch": 64, "amplitude": 0.5, "end": end,
                                     "string": string, "fret": fret,
                                     "bend": bend}]}


def test_a_note_across_the_barline_is_tied_into_the_next_bar():
    bend = {"type": "bend", "value": 4, "points": [[0, 0], [6, 4], [12, 4]]}
    bars = tab.layout([_fingered_chord(3360, 4320, string=3, fret=7, bend=bend)])
    assert len(bars) == 2
    last, first = bars[0][-1], bars[1][0]
    assert (last["value"], last["rest"]) == (8, False)
    assert last["notes"] == [{"string": 3, "fret": 7, "tie": False,
                              "bend": bend}]
    # The tied half is the same string and fret, and does not bend again
    assert first["notes"] == [{"string": 3, "fret": 7, "tie": True,
                               "bend": None}]
    assert first["value"] == 8


def test_gaps_are_filled_with_rests_and_every_bar_is_full():
    bars = tab.layout([_fingered_chord(960, 1440), _fingered_chord(5760, 7200)])
    assert len(bars) == 2
    for bar in bars:
        assert sum(_ticks(beat) for beat in bar) == tab.BAR
    assert [beat["rest"] for beat in bars[0]] == [True, False, True, True]
    assert [(beat["value"], beat["dotted"], beat["rest"])
            for beat in bars[1]] == [(2, False, True), (4, True, False),
                                     (8, False, True)]


def test_nothing_to_play_is_still_one_bar_of_rest():
    assert tab.layout([]) == [[{"value": 1, "dotted": False, "triplet": False,
                                "rest": True, "notes": []}]]


def test_a_one_slot_gap_is_not_worth_a_rest():
    bars = tab.layout([_fingered_chord(0, 240), _fingered_chord(480, 960)])
    assert [(beat["value"], beat["rest"]) for beat in bars[0][:2]] == [
        (8, False), (8, False)]

    bars = tab.layout([_fingered_chord(0, 240), _fingered_chord(720, 960)])
    assert [(beat["value"], beat["rest"]) for beat in bars[0][:3]] == [
        (16, False), (8, True), (16, False)]


def test_one_voice_cuts_a_ringing_note_at_the_next_onset():
    bars = tab.layout([_fingered_chord(0, 1920), _fingered_chord(480, 960)])
    assert [(beat["value"], len(beat["notes"])) for beat in bars[0][:2]] == [
        (8, 1), (8, 1)]


def test_a_triplet_beat_is_three_triplet_eighths():
    chords = [_fingered_chord(tick, tick + 320) for tick in (0, 320, 640)]
    bars = tab.layout(chords, triplet_beats={0})
    assert [(beat["value"], beat["triplet"]) for beat in bars[0][:3]] == [
        (8, True)] * 3
    assert sum(_ticks(beat) for beat in bars[0]) == tab.BAR


def test_a_long_note_is_cut_at_the_edge_of_a_triplet_beat():
    chords = [_fingered_chord(0, 1280), _fingered_chord(1280, 1600),
              _fingered_chord(1600, 1920)]
    bars = tab.layout(chords, triplet_beats={1})
    assert [(beat["value"], beat["triplet"], beat["notes"][0]["tie"])
            for beat in bars[0][:4]] == [
        (4, False, False), (8, True, True), (8, True, False), (8, True, False)]
    assert sum(_ticks(beat) for beat in bars[0]) == tab.BAR


# -- strings and frets ------------------------------------------------------

def test_an_open_position_riff_stays_in_open_position():
    dropped, frets = _fingered(GUITAR, 40, 43, 45, 47, 50, 52)
    assert dropped == 0
    assert frets == [[(6, 0)], [(6, 3)], [(5, 0)], [(5, 2)], [(4, 0)], [(4, 2)]]


def test_a_bass_line_uses_the_four_strings():
    _, frets = _fingered(BASS, 28, 28, 31, 33, 35, 33, 31, 28)
    assert frets == [[(4, 0)], [(4, 0)], [(4, 3)], [(3, 0)], [(3, 2)],
                     [(3, 0)], [(4, 3)], [(4, 0)]]


def test_a_high_run_does_not_jump_about_the_neck():
    _, frets = _fingered(GUITAR, 76, 74, 72, 71, 69, 72, 74, 76)
    played = [fret for chord in frets for _, fret in chord]
    assert min(played) >= 8 and max(played) - min(played) <= 4


def test_power_chords_take_neighbouring_strings():
    _, frets = _fingered(GUITAR, [40, 47, 52], [43, 50, 55], [45, 52, 57])
    assert frets == [[(6, 0), (5, 2), (4, 2)], [(6, 3), (5, 5), (4, 5)],
                     [(5, 0), (4, 2), (3, 2)]]


def test_an_open_chord_gets_its_usual_shape():
    _, frets = _fingered(GUITAR, [40, 47, 52, 56, 59, 64])
    assert frets == [[(6, 0), (5, 2), (4, 2), (3, 1), (2, 0), (1, 0)]]


def test_no_two_notes_of_a_chord_share_a_string():
    groups = ([40, 47, 52], [45, 52, 57, 60, 64], [50, 57, 62, 66],
              [43, 47, 50, 55, 59, 67], [41, 60], [52, 55, 59])
    _, frets = _fingered(GUITAR, *groups)
    for chord, group in zip(frets, groups):
        strings = [string for string, _ in chord]
        assert len(set(strings)) == len(strings) == len(group)
        for (string, fret), pitch in zip(chord, sorted(group)):
            assert GUITAR[string - 1] + fret == pitch


def test_a_chord_stays_inside_the_stretch_limit_when_it_can():
    for stretch in (2, 4):
        settings = dict(SETTINGS, max_stretch=stretch)
        _, frets = _fingered(GUITAR, [41, 60], [45, 52, 57, 60, 64],
                             [48, 55, 60], settings=settings)
        for chord in frets:
            fretted = [fret for _, fret in chord if fret]
            assert max(fretted) - min(fretted) <= stretch


def test_a_chord_no_hand_can_span_is_still_written():
    # F2 and F5 are twelve frets apart at the least: penalised, not dropped
    dropped, frets = _fingered(GUITAR, [41, 77])
    assert dropped == 0
    assert frets == [[(6, 1), (1, 13)]]


def test_notes_outside_the_instrument_are_dropped_and_counted():
    events = [_event(0, 1, 30), _event(1, 1, 45), _event(2, 1, 100),
              _event(3, 1, 52)]
    arranged = tab.arrange(events, 120.0, GUITAR, SETTINGS)
    assert arranged["note_count"] == 2
    assert arranged["dropped_note_count"] == 2


def test_a_chord_with_more_notes_than_strings_loses_its_quietest():
    dropped, frets = _fingered(BASS, [28, 33, 38, 43, 48])
    assert dropped == 1
    # The quietest was the lowest; what is left is one note to a string
    assert [BASS[string - 1] + fret for string, fret in frets[0]] == [
        33, 38, 43, 48]


def test_two_notes_that_need_the_same_string_lose_the_quieter():
    dropped, frets = _fingered(GUITAR, [40, 41])
    assert dropped == 1
    assert frets == [[(6, 1)]]


def test_a_chord_that_loses_every_note_is_removed():
    chords = _chords([41])
    chords[0]["notes"][0]["pitch"] = 10          # below the low string
    assert tab.assign_frets(chords, GUITAR, SETTINGS) == 1
    assert chords == []


def test_a_bent_note_is_not_put_on_an_open_string():
    bend = {"type": "bend", "value": 4, "points": []}
    assert _fingered(GUITAR, 45)[1] == [[(5, 0)]]
    assert _fingered(GUITAR, 45, bend=bend)[1] == [[(6, 5)]]


def test_the_open_string_weight_moves_notes_off_open_strings():
    settings = tab.tab_settings({"tab": {"weights": {"open_string": 5}}})
    assert _fingered(GUITAR, 45, settings=settings)[1] == [[(6, 5)]]


def test_a_lower_tuning_reaches_lower_notes():
    seven = tab.GUITAR_TUNINGS["b_standard_7"]
    dropped, frets = _fingered(seven, 35, 38, 40)
    assert dropped == 0
    assert frets == [[(7, 0)], [(7, 3)], [(6, 0)]]
    _, frets = _fingered(tab.GUITAR_TUNINGS["drop_d"], [38, 45, 50])
    assert frets == [[(6, 0), (5, 0), (4, 0)]]


# -- bends ------------------------------------------------------------------

GLIDE_UP = [0] * 8 + [1, 2, 3, 4, 5] + [6] * 12       # a whole step, in thirds


def test_a_steady_note_has_no_bend():
    assert tab.read_bend([0] * 30) == (0, None)
    assert tab.read_bend([1] * 30) == (0, None)
    assert tab.read_bend(None) == (0, None)
    assert tab.read_bend([]) == (0, None)


def test_a_whole_step_rise_is_a_full_bend():
    shift, bend = tab.read_bend(GLIDE_UP)
    assert shift == 0
    assert (bend["type"], bend["value"]) == ("bend", 4)
    assert bend["points"][0] == [0, 0] and bend["points"][-1] == [12, 4]


def test_a_half_step_rise_is_a_half_bend():
    _, bend = tab.read_bend([0] * 8 + [1, 2] + [3] * 10)
    assert (bend["type"], bend["value"]) == ("bend", 2)


def test_less_than_a_quarter_step_is_not_a_bend():
    assert tab.read_bend([0] * 10 + [1] * 10) == (0, None)
    _, bend = tab.read_bend([0] * 10 + [1] + [2] * 10)
    assert (bend["type"], bend["value"]) == ("bend", 1)


def test_the_fret_is_where_the_string_rests():
    # Basic Pitch named the note by where the bend arrived: the fret is two
    # semitones lower and the bend goes up to the pitch it heard
    shift, bend = tab.read_bend([step - 6 for step in GLIDE_UP])
    assert shift == -2
    assert (bend["type"], bend["value"]) == ("bend", 4)


def test_a_fall_from_a_held_pitch_is_a_prebend_released():
    shift, bend = tab.read_bend(GLIDE_UP[::-1])
    assert shift == 0
    assert (bend["type"], bend["value"]) == ("prebend_release", 4)
    assert bend["points"][0] == [0, 4] and bend["points"][-1] == [12, 0]


def test_up_and_back_down_is_a_bend_and_release():
    curve = [0] * 6 + [1, 2, 3, 4, 5] + [6] * 6 + [5, 4, 3, 2, 1] + [0] * 6
    _, bend = tab.read_bend(curve)
    assert (bend["type"], bend["value"]) == ("bend_release", 4)
    assert bend["points"][0] == [0, 0] and bend["points"][-1] == [12, 0]


def test_bend_points_run_left_to_right_inside_the_editor():
    for curve in (GLIDE_UP, GLIDE_UP[::-1],
                  [0] * 6 + [1, 2, 3] * 1 + [3] * 6 + [2, 1] + [0] * 6):
        _, bend = tab.read_bend(curve)
        columns = [column for column, _ in bend["points"]]
        assert columns == sorted(set(columns))
        assert columns[0] == 0 and columns[-1] == 12
        assert all(0 <= height <= bend["value"] for _, height in bend["points"])


def test_vibrato_is_not_a_bend():
    wobble = ([0] * 5 + [2] * 5) * 3
    assert tab.read_bend(wobble) == (0, None)


def test_a_jump_is_not_a_bend():
    assert tab.read_bend([0] * 10 + [6] * 10) == (0, None)


def test_a_short_note_has_no_bend():
    assert tab.read_bend([0, 1, 2, 3, 4, 5, 6]) == (0, None)


def test_more_than_two_whole_steps_is_not_a_bend():
    climb = [0] * 8 + list(range(1, 15)) + [14] * 8
    assert tab.read_bend(climb) == (0, None)


def test_a_sharp_attack_that_settles_is_not_a_released_bend():
    assert tab.read_bend([2] * 6 + [1] + [0] * 14) == (0, None)


def test_the_bend_scale_follows_what_the_notes_file_says():
    # The same curve in quarter-tone steps is half as far again
    _, bend = tab.read_bend([0] * 8 + [1, 2, 3] + [4] * 12,
                            steps_per_semitone=2)
    assert bend["value"] == 4


# -- arranging --------------------------------------------------------------

def test_arrange_counts_what_it_wrote():
    events = [_event(0, 1, 52), _event(0, 1, 59), _event(1, 0.5, 57),
              _event(2, 1, 62, bends=GLIDE_UP), _event(3.5, 1, 64)]
    arranged = tab.arrange(events, 120.0, GUITAR, SETTINGS)
    assert arranged["note_count"] == 5
    assert arranged["dropped_note_count"] == 0
    assert arranged["bend_count"] == 1
    assert len(arranged["bars"]) == 2
    first = arranged["bars"][0][0]
    assert len(first["notes"]) == 2 and first["value"] == 4
    for bar in arranged["bars"]:
        assert sum(_ticks(beat) for beat in bar) == tab.BAR


def test_the_lowest_pitch_ignores_a_stray_ghost_note():
    events = [_event(0, 1, 20)] + [_event(beat, 1, 38) for beat in (1, 2, 3)]
    arranged = tab.arrange(events, 120.0, GUITAR, SETTINGS)
    assert arranged["lowest_pitch"] == 38
    assert arranged["dropped_note_count"] == 4


def test_arrange_of_nothing_is_an_empty_bar():
    arranged = tab.arrange([], 120.0, GUITAR, SETTINGS)
    assert arranged["note_count"] == 0 and arranged["lowest_pitch"] is None
    assert len(arranged["bars"]) == 1


# -- the info block ---------------------------------------------------------

def _fake_worker(payload=None, returncode=0, stderr="", seen=None):
    """Stand in for subprocess.run: answer the way the worker would."""
    def run(command, **kwargs):
        request = json.loads(Path(command[2]).read_text())
        if seen is not None:
            seen.update(command=command, request=request)
        if payload is not None:
            answer = payload(request) if callable(payload) else payload
            Path(command[3]).write_text(json.dumps(answer))
        return SimpleNamespace(returncode=returncode, stdout="", stderr=stderr)
    return run


def _all_ok(request, lowest=40):
    combined = request.get("combined")
    return {"pyguitarpro": "0.11", "error": None, "failed": [],
            "combined": Path(combined["output"]).name if combined else None,
            "files": [{"stem": job["stem"],
                       "filename": Path(job["output"]).name,
                       "note_count": 12, "dropped_note_count": 1,
                       "bend_count": 2, "lowest_pitch": lowest}
                      for job in request["jobs"]]}


def _notes(tmp_path, *names):
    notes = {}
    for name in names:
        path = tmp_path / f"{name}.notes.json"
        path.write_text(json.dumps({"stem": name, "events": []}))
        notes[name] = path
    return notes


def _never(*args, **kwargs):
    raise AssertionError("the worker must not start")


def test_info_block_always_has_every_key():
    assert set(tab.info_block(True)) == INFO_KEYS
    assert set(tab.info_block(False, reason="disabled in config")) == INFO_KEYS


def test_a_disabled_block_names_no_backend(tmp_path):
    block = tab.write_tabs(_stems(tmp_path, "bass"),
                           {"tab": {"enabled": False}}, 120.0, "python", {},
                           run=_never)
    assert set(block) == INFO_KEYS
    assert (block["enabled"], block["backend"]) == (False, None)
    assert block["reason"] == "disabled in config"
    assert block["files"] == [] and block["tempo_used"] is None


def test_a_missing_venv_is_reported_not_raised(tmp_path):
    block = tab.write_tabs(_stems(tmp_path, "bass"), {}, 120.0, None, {},
                           run=_never)
    assert block["enabled"] is True
    assert block["reason"] == midi.NOT_INSTALLED


def test_no_detected_tempo_means_no_tab(tmp_path):
    stems = _stems(tmp_path, "bass")
    block = tab.write_tabs(stems, {}, None, "python",
                           _notes(tmp_path, "bass"), run=_never)
    assert block["reason"] == "no tempo detected; run analyze first"
    assert block["tempo_used"] is None and block["grid"] == 16
    assert tab.will_run({}, "python", None) is False
    assert tab.will_run({}, "python", 120.0) is True
    assert tab.will_run({}, None, 120.0) is False


def test_a_folder_with_nothing_to_tab_says_so(tmp_path):
    block = tab.write_tabs(_stems(tmp_path, "vocals", "drums"), {}, 120.0,
                           "python", {}, run=_never)
    assert block["reason"] == "no guitar or bass stems"
    assert block["tempo_used"] == 120.0


def test_a_stem_without_note_events_carries_the_reason(tmp_path):
    stems = _stems(tmp_path, "guitar", "bass")
    block = tab.write_tabs(stems, {}, 120.0, "python", {},
                           problems={"guitar": "bad audio"}, run=_never)
    assert block["files"] == []
    assert block["failed"] == [
        {"stem": "guitar", "error": "bad audio"},
        {"stem": "bass", "error": "Basic Pitch gave no note events"}]
    assert block["reason"] == "bad audio"


def test_the_worker_gets_the_tempo_the_tunings_and_the_settings(tmp_path):
    stems = _stems(tmp_path, "guitar", "bass", "vocals")
    notes = _notes(tmp_path, "guitar", "bass")
    seen = {}
    block = tab.write_tabs(
        stems, {"tab": {"guitar_tuning": "drop_d", "grid": 8}}, 143.55,
        "python", notes, title="A Song", combined=tmp_path / "a-song.gp5",
        run=_fake_worker(_all_ok, seen=seen))

    request = seen["request"]
    assert seen["command"][1].endswith("centrifugue_tab_worker.py")
    assert (request["tempo"], request["title"]) == (143.55, "A Song")
    assert request["settings"]["grid"] == 8
    assert request["settings"]["max_stretch"] == 4
    assert [(job["stem"], job["strings"][-1], job["notes"])
            for job in request["jobs"]] == [
        ("guitar", 38, str(notes["guitar"])), ("bass", 28, str(notes["bass"]))]
    # Every stem's tab is offered to the combined file; the worker skips
    # the ones that are not there
    assert request["combined"] == {
        "output": str(tmp_path / "a-song.gp5"),
        "sources": [str(tab.tab_path(stems[name]))
                    for name in ("guitar", "bass", "vocals")]}

    assert set(block) == INFO_KEYS
    assert (block["enabled"], block["reason"]) == (True, None)
    assert (block["backend"], block["pyguitarpro"]) == ("pyguitarpro", "0.11")
    assert (block["tempo_used"], block["tempo_in_file"]) == (143.55, 144)
    assert (block["grid"], block["triplets"]) == (8, False)
    assert block["combined"] == "a-song.gp5"
    assert block["files"] == [
        {"stem": "guitar", "filename": "guitar_120bpm_Amin.gp5",
         "tuning": "drop_d", "note_count": 12, "dropped_note_count": 1,
         "bend_count": 2, "suggested_tuning": None},
        {"stem": "bass", "filename": "bass_120bpm_Amin.gp5",
         "tuning": "standard", "note_count": 12, "dropped_note_count": 1,
         "bend_count": 2, "suggested_tuning": None}]
    assert block["failed"] == [] and block["warnings"] == []


def test_a_title_guitar_pro_cannot_hold_is_made_safe():
    # GP5 text is Windows-1252; PyGuitarPro raises on anything else
    assert tab.gp_text("A Song") == "A Song"
    assert tab.gp_text("Café Tacvba – Eres") == "Café Tacvba – Eres"
    assert tab.gp_text("Dvořák: Humoresque") == "Dvorák: Humoresque"
    assert tab.gp_text("Riff 🎸  in   D") == "Riff in D"
    assert tab.gp_text("ＦＵＬＬ width") == "FULL width"
    assert len(tab.gp_text("x" * 400)) == 255
    for text in ("Кино - Группа крови", "日本語の曲", "🎸🎸", "", None):
        tab.gp_text(text).encode("cp1252")


def test_a_title_with_nothing_left_falls_back_on_the_folder_name():
    assert tab.gp_text("日本語の曲", "nihongo_no_kyoku") == "nihongo_no_kyoku"
    assert tab.gp_text("Кино - Группа крови", "kino") == "kino"
    assert tab.gp_text("日本語の曲") == ""
    assert tab.gp_text("X 日本語", "fallback") == "X"


def test_the_worker_is_sent_a_title_it_can_write(tmp_path):
    seen = {}
    tab.write_tabs(
        _stems(tmp_path, "bass"), {}, 120.0, "python", _notes(tmp_path, "bass"),
        title="日本語の曲", combined=tmp_path / "nihongo_no_kyoku.gp5",
        run=_fake_worker(_all_ok, seen=seen))
    assert seen["request"]["title"] == "nihongo_no_kyoku"


def test_a_combined_file_that_fails_is_a_warning(tmp_path):
    def answer(request):
        return dict(_all_ok(request), combined=None,
                    combined_error="disk full")

    block = tab.write_tabs(
        _stems(tmp_path, "bass"), {}, 120.0, "python", _notes(tmp_path, "bass"),
        combined=tmp_path / "a-song.gp5", run=_fake_worker(answer))
    assert [f["stem"] for f in block["files"]] == ["bass"]
    assert (block["reason"], block["combined"]) == (None, None)
    assert block["warnings"] == [{
        "stem": None,
        "message": "the file with every tab track was not written: disk full"}]


def test_a_tuning_is_suggested_but_never_applied(tmp_path):
    stems = _stems(tmp_path, "guitar")
    block = tab.write_tabs(
        stems, {}, 120.0, "python", _notes(tmp_path, "guitar"),
        run=_fake_worker(lambda request: _all_ok(request, lowest=35)))
    assert block["files"][0]["tuning"] == "standard"
    assert block["files"][0]["suggested_tuning"] == "drop_b"
    assert block["warnings"] == [{
        "stem": "guitar",
        "message": "this stem goes below the standard tuning; drop_b would "
                   "reach its low notes"}]


def test_a_tuning_for_one_folder_overrides_the_config(tmp_path):
    stems = _stems(tmp_path, "guitar", "bass")
    seen = {}
    block = tab.write_tabs(
        stems, {}, 120.0, "python", _notes(tmp_path, "guitar", "bass"),
        tunings={"bass": "bass_5_string"}, only=["bass"],
        run=_fake_worker(_all_ok, seen=seen))
    assert [job["stem"] for job in seen["request"]["jobs"]] == ["bass"]
    assert seen["request"]["jobs"][0]["strings"] == [43, 38, 33, 28, 23]
    assert block["files"][0]["tuning"] == "bass_5_string"


def test_a_worker_without_pyguitarpro_explains_itself(tmp_path):
    stems = _stems(tmp_path, "guitar", "bass")
    why = "PyGuitarPro could not load: No module named 'guitarpro'; run install.sh"
    block = tab.write_tabs(
        stems, {}, 120.0, "python", _notes(tmp_path, "guitar", "bass"),
        run=_fake_worker({"pyguitarpro": None, "files": [], "failed": [],
                          "combined": None, "error": why}, returncode=1))
    assert block["reason"] == why
    assert block["failed"] == [{"stem": "guitar", "error": why},
                               {"stem": "bass", "error": why}]
    assert block["files"] == [] and block["combined"] is None


def test_one_failed_stem_keeps_the_other(tmp_path):
    stems = _stems(tmp_path, "guitar", "bass")

    def payload(request):
        answer = _all_ok(request)
        answer["files"] = [f for f in answer["files"] if f["stem"] == "bass"]
        answer["failed"] = [{"stem": "guitar", "error": "disk full"}]
        return answer

    block = tab.write_tabs(stems, {}, 120.0, "python",
                           _notes(tmp_path, "guitar", "bass"),
                           run=_fake_worker(payload))
    assert [f["stem"] for f in block["files"]] == ["bass"]
    assert block["failed"] == [{"stem": "guitar", "error": "disk full"}]
    assert block["reason"] is None


def test_a_crashed_worker_is_reported_and_leaves_no_partial_file(tmp_path):
    stems = _stems(tmp_path, "bass")
    partial = Path(str(tab.tab_path(stems["bass"])) + ".tmp")
    partial.write_bytes(b"half")
    block = tab.write_tabs(stems, {}, 120.0, "python",
                           _notes(tmp_path, "bass"),
                           run=_fake_worker(None, returncode=1, stderr="boom"))
    assert block["files"] == []
    assert block["failed"] == [{"stem": "bass",
                                "error": "worker exited 1: boom"}]
    assert not partial.exists()


def test_a_venv_without_pyguitarpro_still_answers(tmp_path, monkeypatch):
    # install.sh has not been run since tabs were added: the worker starts,
    # cannot import the library, and must say so in its result file
    monkeypatch.setitem(sys.modules, "guitarpro", None)
    asked, answer = tmp_path / "jobs.json", tmp_path / "result.json"
    asked.write_text(json.dumps({"tempo": 120.0, "jobs": []}))

    assert tab_worker.main([str(asked), str(answer)]) == 1
    result = json.loads(answer.read_text())
    assert result["files"] == [] and result["pyguitarpro"] is None
    assert result["error"].startswith("PyGuitarPro could not load:")
    assert result["error"].endswith("run install.sh")


def test_recorded_tabs_go_stale_when_the_tempo_moves(tmp_path):
    stems = _stems(tmp_path, "guitar", "bass")
    tab.tab_path(stems["bass"]).write_bytes(b"gp5")
    block = tab.info_block(True, tempo=120.0, files=[
        {"stem": "guitar", "filename": "guitar_120bpm_Amin.gp5"},
        {"stem": "bass", "filename": "bass_120bpm_Amin.gp5"}])
    assert tab.stale_stems(block, 120.0, stems) == []
    # Only a recorded tab that is still on disk is offered for rewriting
    assert tab.stale_stems(block, 96.0, stems) == ["bass"]
    assert tab.existing_tabs(stems) == ["bass"]


def test_the_record_follows_a_rename(tmp_path):
    stems = _stems(tmp_path, "bass")
    tab.tab_path(stems["bass"]).write_bytes(b"gp5")
    block = tab.info_block(True, tempo=120.0, files=[
        {"stem": "bass", "filename": "bass.gp5"}])
    assert tab.follow_renames(block, stems) is True
    assert block["files"][0]["filename"] == "bass_120bpm_Amin.gp5"


def test_a_partial_rerun_keeps_the_other_stems_record():
    old = tab.info_block(
        True, tempo=120.0, combined="song.gp5",
        files=[{"stem": "guitar", "filename": "guitar.gp5"},
               {"stem": "bass", "filename": "bass.gp5"}],
        warnings=[{"stem": "guitar", "message": "old guitar"},
                  {"stem": "bass", "message": "old bass"},
                  {"stem": None, "message": "old combined file"}])
    new = tab.info_block(
        True, tempo=120.0,
        files=[{"stem": "bass", "filename": "bass.gp5", "tuning": "bass_drop_d"}],
        warnings=[{"stem": "bass", "message": "new bass"}])
    merged = tab.merge_blocks(old, new)
    assert [f["stem"] for f in merged["files"]] == ["guitar", "bass"]
    assert merged["files"][1]["tuning"] == "bass_drop_d"
    assert merged["warnings"] == [{"stem": "guitar", "message": "old guitar"},
                                  {"stem": "bass", "message": "new bass"}]
    assert merged["combined"] == "song.gp5"
    assert tab.merge_blocks(None, new) is new
