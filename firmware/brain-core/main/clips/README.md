# Status clips

`status_clips.bin` is the pack of her spoken status lines, embedded in the app image by
`../CMakeLists.txt` when it is here. Make it from the repo root with
`scripts/make_status_clips.py` (its docstring has the commands), then build. Without it the
build still works and she shows each status on her face without saying it.

The format is in `../include/sandy_clips.h`. The clips are named by each status's heartbeat
id in `../sandy_status.c`, so `scripts/make_status_clips.py --check` names any status that has
no clip.
