# Guitar Pro Tab Export: Tasks

## Notes

- [x] T1 MIDI worker writes each stem's note events on request; notes-only jobs
- [x] T2 `collect_notes`, `problems`, and the worker protocol shared as `run_json_worker`

## Module

- [x] T3 `centrifugue_tab.py`: settings, tunings, job planning, tuning suggestion
- [x] T4 Quantiser, chord grouping, note values, ties, triplets
- [x] T5 Fingering search with stretch, shift, high-fret, open-string and string-cross costs
- [x] T6 Bend reader
- [x] T7 `centrifugue_tab_worker.py`: build, atomic write, combined file, per-stem failures
- [x] T8 Tests on synthetic note events; round trip through PyGuitarPro

## Integration

- [x] T9 `tab` block in the default config
- [x] T10 `apply_renames` carries `.gp5`
- [x] T11 Job step after MIDI, with a progress message; `tab` in `info.json`
- [x] T12 `tab` command with `--dry-run`, `--force`, `--tuning`, `--stem`
- [x] T13 `analyze` rewrites tabs whose tempo has gone stale, in their recorded tuning; `--no-tab`
- [x] T14 `install.sh`: PyGuitarPro into `venv-basicpitch`, non-fatal
- [x] T15 Popup Settings, both extensions: guitar and bass tuning

## Verification

- [x] T16 Calibration file in Guitar Pro 8: tuning, tempo, bend sizes and shapes, triplet, tie
- [x] T17 Guitar Pro 8's own GP5 export of it, parsed in a test
- [x] T18 Real song in Guitar Pro 8: two tracks, tempo, drop-B guitar, five-string bass
- [x] T19 Fresh job writes guitar, bass and combined tabs
- [x] T20 Tabs disabled, venv missing, PyGuitarPro missing, worker failing, no tempo: stems delivered, reason recorded
- [x] T21 Backfill, `--force` with a tuning, re-analysis at a new tempo
- [ ] T22 Play a tab against its stem in Guitar Pro 8's audio track (Nick)

## Documentation

- [x] T23 README: tabs section, config, `info.json`, troubleshooting
- [x] T24 `CLAUDE.md`: key files
- [x] T25 File the articulations follow-up (beads `cf-7my`)
