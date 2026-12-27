# A video from photos, prompts and a script

A **story folder** holds everything the video is made from:

| File | What it is |
|---|---|
| `story.toml` | what is said, the prompts, pauses and sounds: one `[[scene]]` per scene, each becoming a chapter |
| `scenes.js` | what is shown: one `scene({...})` per `[[scene]]`, in the same order |
| `pics/` | the pictures; a folder in it (`pics/pile/000.jpg` ...) is a numbered set |
| `data.json` | optional: real numbers for tables and charts, as `DATA` in `scenes.js` |
| `cast.js` | optional: your own drawn characters for this video |

**Extra requirements:** Chrome or Chromium, Node.js 22 or newer, and internet for the fonts.

## Steps

1. **Gather the facts.** Look at every picture, and read the prompts and data. Say only what they show. Ask about gaps.
2. `kdenlive-autocut story new "<folder>"` writes a small working example to change. Copy pictures into `pics/`,
   cropped and at most about 2000 pixels wide; never change the originals. Check them for private things
   (addresses, faces, serial numbers) before they go in a video.
3. **Write `story.toml`**, then `story script "<folder>"`: `script.md` and `narration-to-print.pdf`. Show the user the
   script. Wording is cheap to change now.
4. **Write `scenes.js`**, then `story look "<folder>"`: a sheet with a still at the end of every sentence, and
   `PROBLEM` lines for anything cut off. Open every sheet. `story look "<folder>" 3:12.5` shows scene 3 at 12.5 s.
5. `story build "<folder>"` (about 0.7 of the video's length on a fast PC; run it in the background) makes
   `<name>-story.kdenlive`, `.mp4` to watch, and `.srt`. Until there is a recording, a computer voice reads it: tell the user
   it is only a stand-in.
6. **The user's voice:** they read the PDF aloud into one file; after a slip they say the whole sentence again.
   `story build "<folder>" --voice "<file>"`, or `voice = "<file>"` at the top of `story.toml` to keep it.
   Pictures move to their timing. Pass on every `CHECK` line: each is a red guide in the project, a sentence that was not found
   (the computer voice fills it) or was heard differently and should be listened to.
7. After they render in Kdenlive: `check`, `captions` or `pack`, as for any video. The `.mp4` from `build` is ready to use if
   they change nothing in Kdenlive.

Change the story folder and build again, never the `.kdenlive`. An earlier project is moved to `.kdenlive_autocut/`; if the
user has worked on it in Kdenlive, ask before rebuilding. The project plays its clips from `.kdenlive_autocut/story/`.

## story.toml

```toml
title = "I Let AI Sort My Tools"
scheme = "red"              # optional: the presenter's colour scheme
end_screen = false          # optional: leave out the end screen clip from the settings
voice = "me.wav"            # optional: the user's recording

[say_as]                    # the computer voice only
"GitHub" = "git hub"

[prompts.log]
text = "Can you list these tools?"      # on screen, spelling fixed
typed = "can yuo list these tools"     # optional, only in script.md

[[scene]]
title = "The pile"                   # the chapter name
prompts = ["log"]                    # optional: listed in the script
show = ["The workbench, slowly moving."]
say = ["These are my tools. Over two hundred of them.", "And this is what I asked."]   # a string is a paragraph
hold = { 2 = 3.4 }                   # seconds of quiet after sentence 2
sounds = [{ at = "e2+.3", play = "keys" }, { at = "0+.4", play = "shutter", times = 3, every = 0.5, volume = 0.6 }]
```

**Sentences count from 0 in each scene**, through all its paragraphs: a sentence ends at `.`, `?` or `!` followed by a
capital, digit or quote. Write numbers in words, as they are said. A prompt takes about 3 s to type out: hold that long after the
sentence before it. Sounds: `keys` (2.6 s), `shutter`, `ding`, or a sound file in the folder.

## scenes.js

The picture is 1920x1080. Times name sentences, so nothing needs changing when the voice does: `"3+1.2"` is 1.2 s after
sentence 3 begins, `"e3+.3"` is 0.3 s after it ends.

```js
// scene the pile
scene({
  html: PH('0-.4', 'left:110px;top:90px', 1130, 900, 'stack', '2-.1')
      + E('1', 'left:180px;top:800px;font-size:110px', 'Over 200 tools', 'tag', '2-.1')
      + PR('log', 'e2-.1', 'left:120px;top:230px;width:1080px;--z:88px'),
  cv: c => {},                              // optional: draw into canvases, change text
  cast: (c, t, a) => put(presenter(t, a, c(1) > 0 ? 'shrug' : 'wave'), 1580, 1050, 1.1, (c(0) + .3) / .5),
});
```

Start each scene with a `// scene` line: then only changed scenes are drawn again.

| Helper | Shows |
|---|---|
| `E(on, style, html, class, off)` | anything, from `on` until `off`. Classes: `h` title, `tag` label, `card`, `box` frame, `num` big number, `big`; colours `n` navy, `g` gold, `r` red |
| `PH(on, pos, w, h, 'name', off, [zoom from, to, x%, y%, seconds], extra)` | `pics/name.jpg` in a frame, slowly zooming (give the ending for other types) |
| `HL(id, x, y, w, h)` as `extra`, with `op(id, 0..1)` in `cv` | a red frame around part of a photo, in % |
| `PR(prompt, on, style, off, label)` | a prompt typing itself; `--z` is the letter size |
| `TB(id, columns, heads, rows, size, padding)`, with `rowsIn(id, c(2), .4)` in `cv` | a table filling row by row |
| `CV(id, w, h)`, with `ctx(id)`, `rr(...)` in `cv` | a canvas for charts; `seq(id, set, seconds)` plays a numbered set, `IM.set` holds its pictures |
| `presenter(t, a, pose)`, `buddy(t)`, `helper(t, {up, wave, mood})` in `put(who, x, y, size, k)` | the characters, feet at x, y; `k` from 0 to 1 pops them in. Poses `idle wave point thumb shrug` |
| `bub(x, y, text, on, off)` | a speech bubble |

`c(3)` is the seconds since sentence 3 began (negative before), `c('e3')` since it ended, `t` the seconds into the scene, `a`
how far the mouth is open.

- **Show each thing as its words are said**, one new thing per sentence, nothing small: 40 pixels is the least for text.
- Keep the presenter to the right (x about 1500-1700) and content left of x 1300, or the two overlap.
- Real pictures and real numbers only. A chart comes from `data.json`, never from memory.

## Characters

They come from `characters` in the settings (see SKILL.md); without it nobody is shown. A user with drawn characters of
their own sets `cast = "<file>.js"` under `[story]`, or puts `cast.js` in the story folder. It defines `presenter(t, a, pose, o)`,
`helper(t, o)` and `buddy(t, o)`, each returning SVG with the feet at (0,0), the presenter about 650 high, and can use the helpers and
`SCHEME.presenter`.
