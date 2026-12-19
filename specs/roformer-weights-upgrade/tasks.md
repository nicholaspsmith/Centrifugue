# Newer RoFormer Weights: Tasks

## Dependencies

- [x] T1 Find out why Ultra falls back to MP3 (FFmpeg 9 against torchcodec; beads `cf-r3w`)
- [x] T2 `install.sh`: `demucs>=4.1.0`, drop torchaudio/torchcodec/openunmix
- [x] T3 `install.sh`: `audio-separator[cpu]>=0.49.1` plus `audioread`
- [x] T4 Replay the upgrade on a copy of the live venv; `pip check` clean
- [x] T5 File the interpreter-choice problem (beads `cf-svx`)

## Checkpoint choice

- [x] T6 List what `audio-separator` 0.49.1 can load; record source and licence
- [x] T7 Benchmark Viperx, Kim, Big Beta 6X, Resurrection and SW on three tracks
- [x] T8 Diagnose Resurrection's result (wrong hop in the shipped config; beads `cf-8mh`)
- [x] T9 `centrifugue_separator.py`: candidate list, output-label matching, `first_working`
- [x] T10 Host: walk the candidates, fixed overlap, record the checkpoint that ran
- [x] T11 `install.sh`: pre-download the first candidate, name read from the host
- [x] T12 Tests: candidate order, label matching, fallback order

## 6 Stems

- [x] T13 `sixstem` genre mode running BS-RoFormer SW, falling through to the preset on failure
- [x] T14 Post-processing: guitar and piano in key detection and Live Set track order
- [x] T15 Both popups and both floating menus: fourth option, 2x2 layout
- [x] T16 Tests: six-way split, key sources, track order

## Verification

- [x] T17 Ultra end-to-end with the first candidate failing (fallback chain)
- [x] T18 Ultra end-to-end, new against old, three full tracks
- [x] T19 Ultra Hip Hop and 6 Stems end-to-end
- [ ] T20 Listening A/B (Nick)

## Documentation

- [x] T21 README: models table, 6 Stems, `info.json` fields, troubleshooting
- [x] T22 `CLAUDE.md`: key files, Python floor
