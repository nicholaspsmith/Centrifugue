# Per-Stem MIDI: Tasks

## Module

- [x] T1 `centrifugue_midi.py`: settings, per-stem parameters, job planning, tempo, info block
- [x] T2 `centrifugue_midi_worker.py`: load once, transcribe, atomic write, per-stem failures
- [x] T3 Tests with the worker subprocess replaced

## Integration

- [x] T4 `midi` block in the default config
- [x] T5 `apply_renames` carries `.mid`; `set_info_block`
- [x] T6 Job step after analysis, with a progress message; `midi` in `info.json`
- [x] T7 `midi` backfill command with `--dry-run` and `--force`
- [x] T8 `analyze` rewrites MIDI whose tempo has gone stale; `--no-midi`
- [x] T9 `install.sh`: `venv-basicpitch`, non-fatal

## Verification

- [x] T10 Fresh job writes `.mid` for bass, vocals and other
- [x] T11 MIDI disabled, venv missing, worker failing: stems delivered, reason recorded
- [x] T12 Note positions against the stem's `.alc` warp, start to end of a track
- [ ] T13 Drop an `.alc` and its `.mid` into Live at another tempo (Nick)

## Vocal MIDI setting

- [x] T17 Tests: saving the choice keeps the rest of the `midi` block
- [x] T18 Popup Settings, both extensions: **Vocal MIDI**, saved through `set_config`
- [x] T19 Saved choice changes the vocal `.mid` on the next `midi --force`

## Documentation

- [x] T14 README: MIDI section, config, `info.json`, troubleshooting
- [x] T15 `CLAUDE.md`: key files
- [x] T16 File the `.als` MIDI-track follow-up (beads `cf-jo7`)
