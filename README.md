# claude-skills

Skills for [Claude Code](https://code.claude.com), shared as a plugin marketplace.

| Plugin | What it does |
|---|---|
| [kdenlive-autocut](plugins/kdenlive-autocut) | Turns a folder of screen recordings into a ready-to-review Kdenlive project: ums, dead air and repeated takes cut, terminal waits sped up, gentle zoom on typed commands, chapters and chapter cards, optional cartoon characters instead of a face cam, and an optional short version. After you render: a check before uploading, captions with names spelled right, an upload pack (titles, description, chapters, tags, thumbnails) and vertical Shorts. It asks once how far to go: just edit, edit and upload pack, or the full YouTube package. It can also make a video without a recording, from photos, prompts and a script. |

## Install

In Claude Code:

```
/plugin marketplace add kurtwp/claude-skills
/plugin install kdenlive-autocut@claude-skills
```

Or from a terminal:

```bash
claude plugin marketplace add kurtwp/claude-skills
claude plugin install kdenlive-autocut@claude-skills
```

Then ask Claude something like "edit the videos in ~/Videos/my-project". Each plugin's README says what it
needs and how to set it up.

## Layout

```
.claude-plugin/marketplace.json   the list of plugins
plugins/<name>/                   one folder per plugin
  .claude-plugin/plugin.json
  skills/<name>/SKILL.md          the instructions Claude follows, with the skill's code beside it
```

## Licence

MIT, see [LICENSE](LICENSE). Some plugins download models with their own licences; their READMEs say which.
