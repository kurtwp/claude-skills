---
name: kdenlive-autocut
description: Edit screen recordings (screencasts from OBS or SimpleScreenRecorder) of a technical tutorial, demo or how-to video (software, IT, servers, networking, coding) into a Kdenlive project. Use when the user asks to edit, cut, clean up or assemble a screen-recorded or YouTube video from a folder of captures, or to remove ums, dead air or repeated takes, speed up terminal waits, add a channel icon and subscribe animation, add chapters or a cold-open hook, make a short version, write YouTube chapters, description and tags, zoom in on typed commands, check a rendered video before uploading it, write captions (.srt), put together an upload pack (title, description, chapters, tags, captions, thumbnails), make vertical Shorts, or make a video that has no screen recording, from photos, pictures, prompts and a narration script.
---

# Kdenlive autocut

Turns a folder of captures into `<folder>/<folder name>-edit.kdenlive`, ready for the user to review in Kdenlive.
Original recordings are only read. The converted videos and cleaned voice go in `<folder>/.kdenlive_autocut/` (or `.homelab_edit/`, in folders
edited under the skill's old name), and **the
project plays them from there**: never delete or move that folder while the user still needs the project.

The command is `kdenlive-autocut` in this skill's base directory (the folder this file is in). Below it is written
as `kdenlive-autocut`; call it by its full path.

## First use

- **Requirements:** `ffmpeg` and `ffprobe`, Python 3.12 or newer with `venv`, and Kdenlive 26.x to open the
  project. The first run makes its own Python environment in the skill's folder (numpy and lxml).
- **Settings:** shared defaults are in `config.toml` beside this file. The user's own go in
  `~/.config/kdenlive-autocut/config.toml`, with only what they change under the same `[section]` names. Never edit
  `config.toml` for one user's settings: an update of the skill replaces it.
- **Overlays are off until set:** `icon` (a PNG) and `subscribe` (an MP4 on a green background, or a see-through full-frame .mov shown as it is) under `[paths]`.
  Ask the user once whether they have them; without them the project has no icon or subscribe animation.
- **Transcription:** with `host` under `[asr]` set to `user@address` of a Linux PC with an NVIDIA GPU, it runs
  there; empty, it runs on this computer (much slower, and the first time it downloads several GB: ask first).
  To set up a GPU server once, from the skill's folder:
  ```bash
  ssh user@gpu-pc 'mkdir -p kdenlive-autocut-asr'
  scp kdenlive_autocut/asr_server/setup.sh user@gpu-pc:kdenlive-autocut-asr/
  ssh user@gpu-pc 'bash kdenlive-autocut-asr/setup.sh'
  ```
  It needs passwordless SSH (a key) and installs only inside `~/kdenlive-autocut-asr/` on that PC, without sudo.

## No recording, only photos, prompts and a script

When the video is told with pictures and narration instead of a captured screen, read
[references/story.md](references/story.md) and follow it instead of the steps below: `kdenlive-autocut story
new|script|look|build "<folder>"`. The checks, captions, upload pack and Shorts below work on its render too.

## What to make: ask once

Before anything else, know how far to go. If the request already says (for example "just edit", "only the
Kdenlive project", "with an upload pack", "everything", "with Shorts", "full YouTube package"), do not ask.
Otherwise ask **one** question, with these three choices, and remember the answer for the whole video:

1. **Just edit:** the cleaned-up Kdenlive project, and nothing else. Uses the fewest tokens.
2. **Edit and upload pack:** after the user renders, captions, titles, description, chapters, tags and
   thumbnails in one folder, and the check of the render.
3. **Full YouTube package:** all of that, plus vertical Shorts of the strongest moments.

Say in the same question that a **short version** (a second, quarter-length cut) can be added to any of them, and
make one only when the user asks for it. Ask nothing else up front: no separate questions later about the YouTube
text, the upload pack or Shorts. What each choice means in the steps:

| | Just edit | Edit and upload pack | Full YouTube package |
|---|---|---|---|
| Edit, chapters, icon, subscribe spot, zoom, end screen | yes | yes | yes |
| Hook at the start | no | offer one if a strong moment exists | offer one if a strong moment exists |
| Upload pack after the render (step 6) | no | yes | yes |
| Vertical Shorts (step 7) | no | no | yes |

A hook changes the edit, so it is still offered with its times and why, and added only on a yes; offer it in the
same message as the build report, not as a question of its own. With "just edit", end the final report with one
line saying the upload pack and Shorts can still be made from the render later, without asking. If the user
changes their mind later ("make the pack after all"), just do it.

Lean mode ("lean", "keep it cheap", below) is separate: it can go with any choice.

## Steps

1. **Check the GPU server** if one is set: `ssh -o BatchMode=yes -o ConnectTimeout=5 <host> true`. If it does not
   answer, ask the user to switch it on. Without it, transcription runs on this computer: much slower, so go on
   only if they agree.
2. **Run** `kdenlive-autocut run "<folder>"`. It lists the recordings in order, converts them to 1080p at 30 fps,
   cleans the voice, transcribes, and proposes `edl.json`. Then it stops.
   Allow about 15 minutes per hour of footage with a GPU server; run it in the background.
   - Check the order and the "skipped" list. Finished videos and converted copies are skipped on purpose.
     If something the user wants was skipped, ask before renaming or moving anything.
3. **Review the edit list** (below). Edit `.kdenlive_autocut/edl.json` directly. Then **shape it for viewers**
   (below): chapters, the subscribe spot, and, unless the choice was "just edit", a hook to offer.
4. **Build** with `kdenlive-autocut build "<folder>"`. Give the user the project path and the report it prints,
   and ask them to render when they are happy with it (unless the choice was "just edit").
5. **Short version**, only if the user asked for one: see "Short version" below.
6. **After the user renders** (edit and upload pack, or full package): make the upload pack, which checks the
   render too: see "Before uploading" and "Upload pack" below. It holds the YouTube text, so the separate
   "YouTube text" step is only for when the user asks for it before rendering, or for the short version.
7. **Vertical Shorts** (full package only): see "Vertical Shorts" below, right after the pack.

Never edit the .kdenlive file by hand. Change the edit list and build again. An existing project is moved into
`.kdenlive_autocut/` with its date, but if the user has already worked on it in Kdenlive, ask before rebuilding:
their changes are not carried over.

## Lean mode (fewer tokens)

Use it when the user asks for it ("edit <folder> lean", "keep it cheap") or `lean = true` under `[review]`. Then:
- Run `run`, `build` and `report` with `--lean`: they print a few lines instead of the full report.
- Review with `kdenlive-autocut review "<folder>"` only: the flagged and doubtful segments with the words around them,
  and the chapter outline. Do not read the edit list or the *-words.json files whole; open one only around a
  place `review` shows that you cannot decide from its line.
- No contact sheets, frame checks, preview renders or listening back unless the user asks, or something is
  flagged that only a look can settle.
- Final report: about 5 lines (project path, length, chapters, what to check).
- Make only what the choice in "What to make" covers; a short version only when asked.

The user can also run the slow part themselves, which uses no tokens: `kdenlive-autocut run "<folder>"` in a terminal.

## Reviewing the edit list

One segment per line: `capture`, `start` and `end` in seconds of that recording, `action`
(`keep`, `cut` or `speed`), `speed`, `reason`, `flag`. `flag: true` puts a red "Check" guide in the project.
Compare it with `<recording>-words.json`, whose times come from the transcriber and are often stretched over
pauses; trust the edit list's times over the transcript's.

Look at every flagged segment and every `repeated take`, then:

- **Repeated takes:** cut the earlier, worse attempt all the way to where the good one starts. The proposal only
  catches sentences that start with the same four words, so read the transcript for other restarts
  ("let me try that again", a sentence abandoned and redone). Flag every one you cut. It also fires on short
  phrases that merely repeat ("I'll be right back"); set those back to `keep`.
- **Failed attempts:** look for a recording that starts over what the end of the previous one tried
  ("I got distracted, so let's start over"). Cut the failed attempt as one segment with a clear reason, flagged.
- **Whole topics recorded twice:** do not choose for the user. Tell them which recordings overlap and ask which
  to cut.
- **Order:** the video follows the order in which the edit list first mentions each recording, at first the order of
  recording. To move a recording, move all its lines. Check that nothing is used before it is explained, and ask
  the user before moving anything.
- **Going back to a recording:** with `"order": "as listed"` at the top of the edit list, the segments play in
  list order, so a recording can stop, another play, and the first carry on (a re-recorded part slotted in).
- **`noise inside a word`:** the transcriber stretched a word over an um or throat clear, which was recognised by
  playing the sound alone. It is usually right; check that no word is missing around it.
- **`WARNING: the picture ... stands still`:** OBS sometimes keeps recording an old frame. Compare frames, tell the
  user first thing, and ask whether they will record it again. The sound is still usable.
- **Invented text:** over silence the transcriber writes nonsense ("The first part of the song...", "p p p p").
  It is ignored, but it can hide real speech. Where a transcript looks stuck, or a place says `sound without words`,
  cut that stretch out of the cleaned voice and transcribe it alone before deciding.
- **Passwords and keys:** tell the user where a password, token or key is spoken or shown, unless they have said
  it is a made-up one for the video.
- **Choppy cuts:** if several small cuts fall within a couple of seconds, change some back to `keep`.
- **`sound without words`:** there is sound the transcriber gave no words for. If it might be speech, use `keep`.
- **Clear flags** you are sure about, so that the user only gets markers worth looking at.
- **Covering a frozen picture (ask first):** when the picture stands still but the voice is worth keeping,
  list pictures to show instead in the edit list: `"cover": [{"capture": "<recording>", "start": s, "end": s,
  "picture": "<png>"}]`, times in seconds of that recording, a relative picture path from the recordings folder.
  Use only real material: the user's own graphics, or cards stating exactly what is typed or shown. The voice
  plays on; the short version applies the same covers when given `--edl`.
- **Pauses:** between words, up to `wait_min` (3 s) are shortened to `silence_keep` (0.3 s) even if the screen
  moves. Make them shorter or longer with these settings.
- **Never cut a terminal wait.** Where the screen is changing without speech for longer than that, only `keep` or
  `speed` is allowed. Waits play at 3x, longer ones faster, so that none takes over 6 s (`wait_plays`). When you join
  or add a wait by hand, set its speed the same way: its length divided by 6, rounded up, between 3 and 20.
- **Keep it complete:** segments of a recording must not overlap. A gap is left out of the video, and is
  marked and reported as "missing from the edit list": close it, or make it a `cut` with a reason.
- **"sound goes on after the picture ends":** the recording's picture stopped early. Tell the user what is lost.
- A recording with no speech is flagged and only sped up. Ask the user if it belongs in the video.

`run` leaves an adjusted edit list alone, unless a recording was added or changed. The old one is then kept as
`edl-<date>.json`.

## Shaping it for viewers

Add these to the edit list after the review.

- **Chapters:** add `"chapter": "<name>"` to the segment where each section of the video starts: the
  hardware, each install step, the test, the results, and so on. The first one goes on the first segment
  shown, so it starts at 0:00. YouTube needs at least 3, each at least 10 s long. Keep names short (2 to 5
  words) and say what happens ("Install the NVIDIA driver", not "Part 3"). They become blue guides.
- **Subscribe after the first payoff:** add `"subscribe": true` to the segment just after the first result
  or the moment the video promised, often where the speaker says "hit subscribe". The animation plays there and
  the icon shortly before it, then every 5 minutes as usual. Without a mark, the 5-minute rule applies.
- **Chapter cards:** with `chapter_cards = true` (on by default) each chapter gets a small numbered card
  at the bottom left for `chapter_card_seconds`, in the full and short versions; none for the hook or where the
  chapter starts on a cover picture. Add one short, real fact per chapter in the edit list:
  `"chapter_notes": {"<chapter name>": "<command, part or number shown in the video>"}`. Never invent one.
- **Hook (offer it; none with "just edit"):** look for 10 to 20 s that make people want to stay: a surprising result, a
  failure, "the big one". Tell the user the times and why, and add it only if they say yes, as a list beside
  `segments`: `"hook": [{"capture": "...", "start": 1650.2, "end": 1661.0, "chapter": "Windows wins?!"}]`.
  It plays once at the very start; the video then follows from its beginning. Give it a chapter name so the
  list still starts at 0:00. Check that it starts and ends between sentences.
- **Loudness:** the project plays `-voice-loud.wav`, the cleaned voice brought to -14 LUFS (YouTube's level)
  with peaks under -1.5 dB. Nothing to do; it is made at build time.
- **To try a different cut** without touching the user's project, copy the edit list and use
  `kdenlive-autocut build "<folder>" --edl <copy> --project <folder>/<name>.kdenlive`.
- **Zoom:** `build` zooms in (1.3-1.8x) where something is typed or a setting changes, then eases back out:
  a keyframed Transform effect on the video clip with a purple "Zoom" guide, at most once every 40 s, moments the
  voice points at ("look at", "type") first. It is found from the screen: the biggest patch of change while the
  rest stays still; spots that never stop moving (btop, nvtop, a clock) are left out, and a moment with two
  things changing, or text too wide to keep in view, gets no zoom. It is not always right: tell the user to
  check the purple guides and delete a zoom in Kdenlive (the clip's Transform effect) where it shows the wrong
  spot. Settings in `[zoom]` of `config.toml` (`zoom = false` turns it off).
- **Ideas to suggest, not do automatically:** graphics such as result charts or command cards made from real
  numbers in the video, placed as covers. Ask the user before making any.

## Characters (instead of a face cam)

When `characters` in the settings names a folder of character pictures, or is `"starter"` for the set that comes
with the skill (see the comments in `config.toml` and the README), the
project shows them over the video on the overlay track, each rising in from the bottom edge (the presenter for
10 seconds, `character_seconds`, shortened to make way for the next character, a chapter card or the icon, and at
the end of the video; the helper for 4),
in the bottom corner with less on screen at that moment (so terminal text stays readable):

- **presenter** (the user), **buddy** (e.g. a pet, always the same colours) or **presenter+buddy**: where a face
  cam would greet or guide the viewer.
- **helper**: a small sidekick that pops up when the user points out a possible problem or pitfall.

If a presenter picture has `-mid.png` and `-open.png` beside it (same picture, mouth half and wide open), the
presenter **talks**: `build` makes a short clip in the work folder whose mouth follows the voice heard while it is
on screen (closed in silence, wide open on syllable peaks). Nothing to decide here.

Each new video takes the next colour scheme of the presenter and of the helper, in turn; a project keeps its own
when rebuilt (`.kdenlive_autocut/characters.json`). `build` prints which schemes it used: tell the user.

The first `build` writes suggestions into the edit list as `"characters": [{"who", "capture", "time", "pose",
"note"}]` (time in seconds of that capture; optional `"seconds"` and `"side": "left" | "right"`): presenter and
buddy waving at the start, the presenter pointing at each later chapter, the helper where words such as "be
careful", "make sure" or "error" are said. **These are only a starting point: decide yourself.** Read the
transcript around each one and keep a helper only where the user really warns about something (not "no problem"
or "the issue of the magazine"); add one where a pitfall is explained without those words; keep the presenter
to a few spots that matter (the start, a big step, the end), not every chapter. Then build again. Each
placement gets a yellow guide so the user can find and delete it in Kdenlive. A placement in a cut part, or
where the icon, a chapter card or a caption is showing, is left out and said. If the user wants none in this
video, set `"characters": []` (an empty list is kept; it is not filled with suggestions again).

## Short version

A second project, `<folder>-short.kdenlive`, beside the full edit (which it never changes). It plays only
the sentences a viewer needs, in the order that works best, from the keep-list `.kdenlive_autocut/short.json`
that you write and the user approves. Build the full edit first: the short version uses its edit list to drop
ums and silences inside each kept piece.

1. **Write the keep-list.** Read the transcripts and pick, in this order of importance: every step needed to
   follow along (the command and one sentence on why), the results, the one or two sentences that say what
   the video is, and the ending. Leave out asides, repeats, and talk over waits. Aim for the target that
   `--plan` prints (a quarter of the full edit, at least 4 minutes). The format:
   ```json
   {"hook": [{"capture": "rec.mp4", "start": 630.4, "end": 634.8, "chapter": "Windows wins?!",
              "say": "I don't know why Windows was faster", "why": "the surprise"}],
    "keep": [{"capture": "rec.mp4", "start": 760.0, "end": 790.1, "say": "We want to update the server",
              "why": "step 2", "caption": "sudo apt update && sudo apt upgrade -y", "chapter": "Update",
              "zoom": [459, 120, 1272]},
             {"capture": "rec.mp4", "start": 824.0, "end": 853.0, "wait": true, "why": "the upgrade runs"},
             {"capture": "rec.mp4", "start": 1479.1, "end": 1487.6, "subscribe": true, "why": "after the results"}]}
   ```
   - `start`/`end` are seconds of that recording, between sentences (check against `-words.json`).
   - Pieces play in the listed order, so a section can move (the hardware overview to the start, say).
   - `caption`: the command as typed on screen; only when you are sure of it from the screen or the
     transcript. Leave it out rather than guess, and tell the user which ones you left out.
   - `zoom`: x, y and width of the part of the 1920x1080 picture to fill the screen with (16:9), where
     terminal text would be too small on a phone. Look at a frame first.
   - `wait: true`: picture only, played fast with its end kept (at most `short_wait` seconds), no voice.
     Inside other pieces, waits are cut down to their last seconds the same way.
   - `chapter`, `subscribe` and the hook work as in the full edit. Ask before using a hook.
2. **Show the user the plan:** `kdenlive-autocut short "<folder>" --plan` prints each piece with its position in the
   short version, what is said, why it stays, its caption and zoom, and the length against the target.
   Change the keep-list as they ask.
3. **Build:** `kdenlive-autocut short "<folder>"`. Captions are made as see-through pictures in
   `.kdenlive_autocut/captions/`, and are left out where they would cover the icon or subscribe animation.
4. To check it, render it (see "Good to know") and listen to every join.

## Before uploading: check the render

When the user has rendered the video, run `kdenlive-autocut check "<render>.mp4"` (add `--project` if the
`.kdenlive` is not beside it with the same name; a leading `Ren-` is ignored). It prints FIX / CHECK / SKIPPED / OK
lines with times, and `Result: ready to upload` or how many to fix. It checks:
- loudness near YouTube's -14 LUFS and peaks under -1 dB;
- silent stretches of 3 s or more; black picture, or picture frozen while nothing is heard (a missing or stuck clip);
- a muffled voice (highs far under the mids, as when the voice was cleaned twice);
- private text on screen (email addresses, public IP addresses, phone numbers, passwords, keys and tokens),
  read from a frame every 2 s with `tesseract` if it is installed (else SKIPPED; ask the user before installing it);
- with the project: missing files, guide or placeholder pictures left in (such as `end-screen-guides`), a render
  shorter or longer than the project (rendered before the last change), the end screen's timing (5-20 s at the
  very end, for YouTube's end screen) and whether the chapters fit YouTube's rules.
Pass the result on in plain words. A FIX is worth fixing before upload; a CHECK is for the user to look at.

## Captions

`kdenlive-autocut captions "<render>.mp4"` writes `<render>.srt` from what is said in the finished video (transcribed
on the GPU server like the recordings; the words are kept in `.kdenlive_autocut/render/`, so a second run is quick).
Ums, breaths and stutters are left out, lines are at most 42 characters, two lines a caption. Names are spelled as
in `names` in the settings, also when heard as several words ("nvidia smi" -> nvidia-smi) or slightly wrong
("Olama" -> Ollama); `[captions.sounds_like]` maps what the transcriber writes to what it should say. Read the
captions once: when a product, person or command keeps coming out wrong, add it to the user's own settings
(`~/.config/kdenlive-autocut/config.toml`, `[captions] names` and `[captions.sounds_like]`, which add to the
skill's lists) and run it again. Captions are made in the pack anyway, so this command alone is rarely needed.

## Upload pack

`kdenlive-autocut pack "<render>.mp4"` (add `--project`, `--text <their youtube text.md>`, and
`--thumb "TOP LINE|BOTTOM LINE"`) makes `<name>-upload/` beside the render:
- `video.mp4` (a link to the render), `captions.srt`, `said.txt` (what is said, with times);
- `youtube.md`: the user's own text if given (or the last pack's), with the chapters renewed from the project's
  blue guides; else a template;
- `thumbnail-1/2/3.jpg` (1280x720) and `thumbnails.jpg` to compare: real frames with much detail, spread over the
  video, none under the end screen or an overlay or a button that pops up in a corner, a little darker, with the
  top line big and white and the bottom line yellow;
- `check.txt` (the before-upload check, below) and `UPLOAD.txt` (what goes where in YouTube Studio).

Then fill in `youtube.md` where it is empty: three titles (under 70 characters, a concrete result or number
first), the description and 10-15 tags, from `said.txt` and what is on screen, as in "YouTube text". Choose the
thumbnail text yourself (2-5 words a line, the result or the surprise, not the title repeated) and run `pack` again
with `--thumb` if the first is weak. Look at `thumbnails.jpg` before showing it. Pass on what `check.txt` says.
Screen recordings make busy thumbnails: say so, and offer a photo of the hardware or a chart from the video instead
when there is one.

The end screen: with `end_screen` set in the settings (a 5-20 s clip, never a version with guide boxes), `build`
puts it at the very end of the project, with its sound. A pack for a project that does not end with one says so.

## Vertical Shorts

`kdenlive-autocut vertical "<render>.mp4"` proposes the strongest moments (30-59 s each, at most
`vertical_count`) in `<name>-shorts/shorts.json` and renders `short-1.mp4` ... at 1080x1920: the part of the screen
that holds text or a chart in the middle (a 1080 square at full size when it fits, else smaller), the title on top,
the words in big letters two or three at a time, and a last card "Full video on my channel".
- First run it with `--plan`, then **edit shorts.json**: the proposals score result words ("faster", "percent", a
  number) and steady talk; read what is said in each and move start and end to whole sentences, so a Short starts
  with the claim or question and ends on the answer. Write a title of at most 6 words that makes people stay
  (a result or a question). `crop` is [x, y, width, height] of the 1920x1080 picture, or null for the middle 4:3.
- Then run it without `--plan`: an existing shorts.json is used as it is. Look at a frame of each before showing
  them, and say which moment you would post first.

## YouTube text

The upload pack fills this in after the render. Run it on its own only when the user asks for the text before
rendering, or for the short version. After they have finished their changes in Kdenlive is best.

1. `kdenlive-autocut youtube "<folder>"` (add `--project` and `--edl` for another cut; for the short version
   `--project "<folder>/<folder>-short.kdenlive" --keep "<folder>/.kdenlive_autocut/short.json"`). It reads the blue
   chapter guides from the project as it is now, including any the user moved or added in Kdenlive. It
   writes `<name>-youtube.md` beside the project, with the chapter list in YouTube's form, and
   `.kdenlive_autocut/<name>-said.txt`, with what is said in each chapter. It warns if YouTube would reject the
   chapters.
2. Fill in the rest of `<name>-youtube.md` from `-said.txt` and what is on screen:
   - **3 titles:** say what happens and the result, with no clickbait the video does not back up.
   - **Description:** two or three sentences on what the video shows and for whom, then what you will see,
     the hardware, and the commands used (read them from the screen, not only from the transcript). If the
     video says something is "in the description", it must be there. Leave `LINK` where the user adds links.
   - **Tags:** 10 to 15, comma-separated, from general to specific (`ubuntu, homelab, ollama, ...`).
3. Run `kdenlive-autocut youtube` again: it renews only the chapters, keeps what was written, and warns if the
   tags are over YouTube's 500 characters.

## Good to know

- **Tracks, top to bottom:** overlays, video, cleaned voice (at YouTube loudness), original audio (muted),
  subscribe sound (quiet).
- **Guides:** blue = chapters, green = where each recording starts, red = places to check.
- **To render a project without opening Kdenlive** (for a preview or to listen back), use `melt`, Kdenlive's
  render engine: `melt "<project>" -consumer "avformat:<out>.mp4" vcodec=libx264 preset=veryfast crf=20
  acodec=aac ab=192k real_time=-8`. With the Flatpak of Kdenlive, run it as
  `flatpak run --filesystem=host --command=melt org.kde.kdenlive ...` and write the output under the home folder.
  Measure loudness on the stereo file, not a mono copy (a mono copy reads 3 dB quieter).
- **The voice is cleaned once, gently** (`voice_chain` in `config.toml`): rumble and hum filtered, noise reduced,
  loud and soft phrases evened out a little, then brought to YouTube's loudness. When the sound already has true
  silence between words (a mic OBS cleaned, or a finished render) the hum notches and noise reduction are skipped:
  doing them twice takes the voice with them and sounds hollow. Tone (less boom, more clarity) depends on the mic,
  so it belongs in the user's own `voice_chain`, for example `equalizer=f=250:t=q:w=1:g=-4,equalizer=f=3500:t=q:w=1:g=4,highshelf=f=7500:g=3`
  after the noise reduction.
- **A finished render edited again** (a review of a video this skill already made): its sound was cleaned and
  levelled once already. When its `.kdenlive` project is beside it (a link to the render counts) and the raw voice
  of every recording is still in that project's work folder, `run` rebuilds the voice from the raw recordings with
  `melt`, lines it up with the render and cleans it once ("voice ... rebuilt from the original recordings" is
  printed). If a raw voice is gone, melt is missing, or the project was changed after rendering, it says so and
  uses the render's own sound: tell the user it may sound duller.
- **Breaths** between phrases are softened by 10 dB, with smooth fades, sniffs further, in the voice the project plays (`breath_db` in `config.toml`,
  0 leaves them alone); `build` prints how many. Timing is not changed. They are found by their sound: a hiss
  well under the voice, mostly 0.5-4 kHz, at least 0.18 s, with quiet on one side, so an "s" inside a word is
  left alone. Sniffs are caught too: a hiss of 0.16-0.6 s with quiet just before and after it, however loud,
  unless its energy is above 4 kHz (an "s"); it is turned down to at least 35 dB under the voice, its soft start
  and tail included. If a consonant sounds clipped, set `breath_db` closer to 0 and rebuild after deleting `-voice-loud.wav`.
- **No music is added.** The user adds it in Kdenlive when a video needs it.
- **Overlays** (when set): the icon at 5:00 and every 5 minutes, the subscribe animation 45 seconds after each.
  Videos under 5 minutes get none, unless the edit list marks a subscribe spot.
- **Settings:** after changing one, redo the step it affects:
  `kdenlive-autocut step convert|audio|transcribe|activity|propose "<folder>"`. After `audio`, also redo
  `transcribe` and `propose`. `propose` starts the edit list over. `convert` deletes the converted videos
  before making them again, so close the project in Kdenlive first.
- **Transcription model:** CrisperWhisper keeps the ums, but its licence (CC BY-NC 4.0) is for non-commercial use.
  For a monetized channel or other commercial use, switch to Whisper (below).
- **OBS tip:** in Advanced Audio Properties put the microphone on tracks 1 and 2 and desktop audio on
  track 1 only, then record tracks 1 and 2. The voice can then be cleaned on its own. One track also works.

## Switching the transcription model

1. Install it where transcription runs. On a GPU server:
   `ssh <host> 'MODEL=openai/whisper-large-v3 bash kdenlive-autocut-asr/setup.sh'`. On this computer, delete the
   skill's `.asr-local/` folder; it is installed again the next time.
2. In `~/.config/kdenlive-autocut/config.toml`, under `[asr]`, set `model = "openai/whisper-large-v3"`.
3. `kdenlive-autocut step transcribe "<folder>"`, then `step propose`.

It catches fewer ums than CrisperWhisper.
