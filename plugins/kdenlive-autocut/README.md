# kdenlive-autocut

A Claude Code skill that turns a folder of screen recordings (OBS or SimpleScreenRecorder) into a Kdenlive
project you can review and finish by hand. Made for technical screen-recorded videos: software and IT
tutorials, server and network setups, coding, cloud and DevOps walkthroughs, product demos. In short, anyone
talking over a terminal, an installer, a browser or an app while they work.

You say "edit the videos in ~/Videos/ollama-test", and Claude:

1. converts the recordings to 1080p at 30 fps and cleans up the voice once, gently (hum, noise, even levels, breaths softened and sniffs between phrases, YouTube loudness; a finished render edited again gets its voice rebuilt from the original recordings);
2. transcribes them word by word, keeping the ums, on a GPU machine on your network or on this computer;
3. proposes the cuts: ums, long pauses, repeated takes and failed attempts are cut, and terminal waits
   (installs, downloads) are sped up instead, so nothing that happens on screen is lost;
4. reviews that list with you, adds chapters, and builds `<folder>-edit.kdenlive` with red markers at the
   places worth a look, zooming in gently where you type a command or change a setting (purple markers);
5. a numbered card at each chapter and, if you set them up, your channel icon and a subscribe animation every
   5 minutes; if you ask for it, a short version too (about a quarter of the length, with on-screen commands);
6. after you render, with the upload pack or the full package: an upload pack in one folder (captions .srt with names spelled right, title options,
   description, chapters, tags, three thumbnails from real frames, what goes where in YouTube Studio) and a
   check of the video (loudness, silent gaps, black or stuck picture, a muffled voice, private text on screen,
   missing files, guide pictures left in, end screen, chapters); your end screen clip goes at the very end;
7. with the full package: vertical Shorts of the two or three strongest moments, framed for phones with big captions,
   ending on a card that sends viewers to the full video;
8. if you switch them on: cartoon characters instead of a face cam (a starter set comes with it, or your own: you, a
   pet, and a helper that pops up when you warn about a pitfall), in a new colour scheme for each video.

Your recordings are never changed. Everything it makes goes in a `.kdenlive_autocut/` folder beside them, which
the project plays from.

## A video without a screen recording

Have photos, the prompts you typed and something to say, but no recording? Say "make a video from the photos in
~/Pictures/my-project", and Claude:

1. writes the script with you, and a large-print PDF to read aloud;
2. draws the scenes: your photos with a slow zoom, prompts that type themselves out, tables, charts, and the
   characters below, talking along;
3. builds a Kdenlive project and a video to watch, read by a computer voice, so you can judge it before recording;
4. swaps in your own voice from one recording: it finds each sentence (the last take, if you said it twice),
   takes out ums and long pauses, and moves the pictures to your timing. Sentences it is not sure about get a red marker.

After a change only the scenes that changed are drawn again. This needs Google Chrome or Chromium, Node.js 22 or
newer, and an internet connection for the fonts.

## Characters instead of a face cam (optional)

Off unless you switch it on (and "no characters in this video" turns them off for one video); editing works the same without it. Put this in your own settings file,
`~/.config/kdenlive-autocut/config.toml`:

```toml
[characters]
characters = "starter"                      # the simple set that comes with the plugin
# characters = "~/Pictures/my-characters"   # or your own folder
```

A character rises in from the bottom edge for a few seconds (the presenter 10, the helper 4), in the corner with less on screen: the presenter
where a face cam would greet or guide, a small helper where you warn about a pitfall. Claude suggests the spots
when it reviews the video and you can move or delete each one (yellow guides in Kdenlive). Each new video gets
the next colour scheme. The presenter's mouth moves with your voice (the starter set can talk).

**Bring your own characters:** a folder of transparent PNGs named like this:

| File | What it is |
|---|---|
| `presenter-<scheme>-<pose>.png` | you; poses `wave`, `idle`, `point`, `thumb` (a missing pose falls back to another) |
| `helper-<scheme>-<pose>.png` | the helper; poses `plain`, `wave`, `up` |
| `buddy.png` | optional, e.g. a pet shown beside you; never recoloured |
| `presenter-<scheme>-<pose>-mid.png`, `-open.png` | optional: the same picture with the mouth half and wide open. The presenter then **talks**: the mouth follows your voice while on screen |

`<scheme>` is any lowercase name (`blue`, `green`, `red`…); give each scheme every pose. Feet at the bottom
edge of the picture, trimmed close (mouth pictures exactly the same size as the closed one); about 700 pixels tall for the presenter is plenty. Sizes and timing are
in `config.toml` under `[characters]`. The starter set (drawn for this plugin, MIT like the rest) shows the
layout: `skills/kdenlive-autocut/characters/starter/`.

## Requirements

- Linux (tested on Ubuntu 26.04), with `ffmpeg`, `ffprobe`, `ssh` and Python 3.12+ with `venv`
- [Kdenlive](https://kdenlive.org) 26.x to open the project (the Flatpak works)
- For fast transcription (optional): a Linux PC with an NVIDIA GPU (8 GB or more) that you can reach with
  `ssh` using a key. Without one, transcription runs on this computer's CPU: it works, but takes several times
  longer than the video.
- Disk space: the converted videos take about as much as the recordings; the transcriber about 5 GB.

## Install

```
/plugin marketplace add kurtwp/claude-skills
/plugin install kdenlive-autocut@claude-skills
```

The first run makes the skill's own Python environment (numpy and lxml).

## Settings

Your settings go in `~/.config/kdenlive-autocut/config.toml`, with only what you change. The defaults, with a
comment on each, are in [config.toml](skills/kdenlive-autocut/config.toml). For example:

```toml
[paths]
icon = "~/Videos/channel/icon.png"           # your channel icon; leave out for none
subscribe = "~/Videos/channel/subscribe.mp4" # a subscribe animation on a green (#60FB02) background
                                              # or a see-through .mov (with transparency), shown full frame as it is
end_screen = "~/Videos/channel/end-screen.mp4" # 5-20 s at the very end, for YouTube's end screen

[captions]
names = ["Proxmox", "Home Assistant"]        # spelled like this in the captions (added to the skill's list)

[captions.sounds_like]
"prox mox" = "Proxmox"                       # what the transcriber writes = what the captions should say

[asr]
host = "me@192.168.1.50"                     # the GPU PC; leave out to transcribe on this computer

[review]
lean = true                                  # shorter reports and fewer checks: uses fewer tokens
```

### Setting up a GPU PC for transcription

Once, from the skill's folder (Claude can do this for you):

```bash
ssh me@192.168.1.50 'mkdir -p kdenlive-autocut-asr'
scp kdenlive_autocut/asr_server/setup.sh me@192.168.1.50:kdenlive-autocut-asr/
ssh me@192.168.1.50 'bash kdenlive-autocut-asr/setup.sh'
```

It installs PyTorch and the model inside `~/kdenlive-autocut-asr/` on that PC only, without sudo. Each recording's
voice is copied there, transcribed, and deleted again.

## Transcription model and its licence

The default model is [CrisperWhisper](https://huggingface.co/nyrahealth/CrisperWhisper), because it writes
down the ums and false starts that other models leave out, which is what makes the cuts precise. Its licence,
**CC BY-NC 4.0, is for non-commercial use only**. If your channel is monetized or the work is otherwise
commercial, switch to OpenAI's Whisper (MIT licence), which catches fewer ums:

```toml
[asr]
model = "openai/whisper-large-v3"
```

and on the GPU PC: `ssh me@192.168.1.50 'MODEL=openai/whisper-large-v3 bash kdenlive-autocut-asr/setup.sh'`.

## Using it

- "Edit the videos in ~/Videos/my-project": Claude first asks one question, how far to go:
  - **Just edit:** the cleaned-up Kdenlive project only (fewest tokens);
  - **Edit and upload pack:** after you render, captions, titles, description, chapters, tags and thumbnails;
  - **Full YouTube package:** all of that plus vertical Shorts.

  A short version can be added to any of them. Say it in the request and Claude skips the question:
  "just edit the videos in ~/Videos/my-project", "edit ~/Videos/my-project with the upload pack",
  "edit ~/Videos/my-project, full YouTube package with a short version".
- "Edit ~/Videos/my-project lean": the same with fewer checks and short reports, which uses fewer tokens.
- For a video you have already rendered (any time, whatever you chose at the start):
  - "Check ~/Videos/my-project/final.mp4 before I upload it": loudness, gaps, a stuck picture, private text on
    screen, the end screen and the chapters;
  - "Make the upload pack for ~/Videos/my-project/final.mp4": captions, titles, description, chapters, tags,
    thumbnails and the check, in one folder;
  - "Make Shorts from ~/Videos/my-project/final.mp4": Claude proposes the moments, then renders them;
  - "Make captions for ~/Videos/my-project/final.mp4": only the .srt file.
- Characters: switch them on once in your settings (below). Claude then places them in every edit and tells you
  where; while reviewing you can say "put the helper where I warn about the firewall", "fewer characters" or
  "no characters in this video".
- The slow part uses no tokens at all if you run it yourself in a terminal, then ask Claude to review and build:
  ```bash
  ~/.claude/plugins/.../skills/kdenlive-autocut/kdenlive-autocut run ~/Videos/my-project
  ```
  (`claude plugin list` shows where the plugin is installed.)

Commands: `run`, `review`, `build`, `report`, `short`, `youtube` and `step` for a folder of recordings; `story` for a
video without one; `check`, `captions`, `pack` and `vertical` for a rendered video. `kdenlive-autocut --help` lists them.

## Tests

```bash
cd skills/kdenlive-autocut
python3 -m venv .venv && .venv/bin/pip install numpy lxml pytest
.venv/bin/python -m pytest -q
```

The tests make their own tiny test videos, so they need `ffmpeg` but no recordings and no GPU.

## Licence

MIT, see [LICENSE](LICENSE). The transcription model is downloaded separately under its own licence (above).
