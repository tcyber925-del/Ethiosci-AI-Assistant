# Music bed — showreel-15s

`music.mp3` is the background music bed muxed into the rendered MP4 via the
optional `audio` field in `video.json` (see `motion/WORKFLOW.md` §5).

## Attribution (CC BY 3.0 — attribution required)

- **Track:** Upbeat Forever
- **Artist:** Kevin MacLeod (incompetech.com)
- **License:** [Creative Commons Attribution 3.0 Unported (CC BY 3.0)](https://creativecommons.org/licenses/by/3.0/)
- **Source:** [Wikimedia Commons file page](https://commons.wikimedia.org/wiki/File:Upbeat_Forever_(ISRC_USUAN1500063).mp3)
- **Original:** 194.7s @ 320 kbps

## Derivation

Selected over two alternates (Rafael Krux — *Inspiring Advertising*;
MusicLFiles — *Soft Corporate*) by listening comparison. Trimmed with FFmpeg
from the start (energy is uniform throughout, -13 dB mean) to exactly the
video's 15s, with a 1s fade-out at the end:

```bash
ffmpeg -t 15 -i <original>.mp3 \
  -af "afade=t=out:st=14:d=1" \
  -codec:a libmp3lame -b:a 128k -ar 44100 -ac 2 music.mp3
```

Result: 15.05s, 128 kbps stereo, 242 KB (under the 500 KB
`check-added-large-files` pre-commit limit).

To swap the bed: replace `music.mp3`, update this file's attribution, and
re-render (`node scripts/render.mjs showreel-15s`).
