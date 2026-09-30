# Music bed — showreel-15s

`music.mp3` is the background music bed muxed into the rendered MP4 via the
optional `audio` field in `video.json` (see `motion/WORKFLOW.md` §5).

## Attribution (CC BY 4.0 — attribution required)

- **Track:** Inspiring Advertising - Upbeat Summer Corporate
- **Artist:** Rafael Krux
- **License:** [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/)
- **Source:** [Wikimedia Commons file page](https://commons.wikimedia.org/wiki/File:Rafael_Krux_-_Inspiring_Advertising_-_Upbeat_Summer_Corporate_(cc-by)_(filmmusic).mp3)
- **Original:** 164s @ 320 kbps

## Derivation

Trimmed with FFmpeg from the 40s mark (intro is soft; full arrangement from
~20s) to exactly the video's 15s, with a 1s fade-out at the end:

```bash
ffmpeg -ss 40 -t 15 -i <original>.mp3 \
  -af "afade=t=out:st=14:d=1" \
  -codec:a libmp3lame -b:a 128k -ar 44100 -ac 2 music.mp3
```

Result: 15.05s, 128 kbps stereo, 241 KB (under the 500 KB
`check-added-large-files` pre-commit limit).

To swap the bed: replace `music.mp3`, update this file's attribution, and
re-render (`node scripts/render.mjs showreel-15s`).
