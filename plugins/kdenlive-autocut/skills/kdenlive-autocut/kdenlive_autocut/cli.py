"""kdenlive-autocut run FOLDER | build FOLDER | report FOLDER | youtube FOLDER | step NAME FOLDER |
check VIDEO | captions VIDEO | pack VIDEO | vertical VIDEO | story new|script|look|build FOLDER"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

from .activity import RATE, activity
from .audio import clean_voice, extract_voice, hidden, split_hidden, tighten, unheard
from .config import load_config
from .convert import convert
from .cuts import propose, write_edl
from .kdenlive import FPS, build, layout, project_path
from .media import CONVERTED, discover, is_fresh, skipped_files, work_dir
from .report import mmss, report, review
from .transcribe import listen, transcribe
from .short import build_short, keep_path, plan, short_layout, short_path
from .youtube import chapters, project_length, said, tag_problems, write_youtube, youtube_chapters

# step -> the files it makes for each recording (removed first when the step is run by name)
OUTPUTS = {
    "convert": [f"{CONVERTED}.mp4"],
    "audio": ["-voice-raw.wav", "-voice-clean.wav"],
    "transcribe": ["-words.json", "-sounds.json"],
    "activity": ["-activity.json"],
    "propose": [],
}


def _made(cap, ending):
    return work_dir(cap.path.parent) / f"{cap.path.stem}{ending}"


def _voice(cap, cfg):
    return clean_voice(extract_voice(cap, cfg), cfg)


def do_step(name, captures, cfg):
    if name == "propose":
        return _propose(captures, cfg)
    for cap in captures:
        print(f"{name}: {cap.path.name}", flush=True)
        if name == "convert":
            convert(cap, cfg)
        elif name == "audio":
            _voice(cap, cfg)
        elif name == "transcribe":
            transcribe(_made(cap, "-voice-clean.wav"), cfg)
        elif name == "activity":
            activity(_made(cap, f"{CONVERTED}.mp4"), cfg)


def _propose(captures, cfg):
    """Write a fresh edit list; an existing one is kept beside it under a dated name."""
    segments = []
    for cap in captures:
        voice = _made(cap, "-voice-clean.wav")
        words = transcribe(voice, cfg)
        words = split_hidden(words, listen(voice, hidden(words, voice, cfg), cfg))
        words = tighten(words, voice, cfg)
        changes = activity(_made(cap, f"{CONVERTED}.mp4"), cfg)
        segments += propose(words, changes, cap.duration, cfg, cap.path.name, unheard(words, voice, cfg))
    edl = work_dir(captures[0].path.parent) / "edl.json"
    if edl.exists():
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(edl.stat().st_mtime))
        os.replace(edl, edl.with_name(f"edl-{stamp}.json"))
    write_edl(edl, segments)


def _frozen_from(cap, cfg):
    """The second from which the picture never changes again, if that is most of the recording and over a minute."""
    local = activity(_made(cap, f"{CONVERTED}.mp4"), cfg).local
    last = max((i for i, change in enumerate(local) if change >= cfg.small_change), default=0)
    still = len(local) - last
    return last / RATE if still > max(60 * RATE, len(local) / 2) else None


def _captures(folder):
    if not folder.is_dir():
        raise ValueError(f"not a folder: {folder}")
    captures = discover(folder)
    if not captures:
        raise ValueError(f"no recordings (.mp4 or .mkv) found in {folder}")
    return captures


def run(folder, cfg, lean=False):
    captures = _captures(folder)
    print("Recordings, in order:")
    for c in captures:
        print(f"  {c.order}. {c.path.name}  ({mmss(c.duration)}, {c.audio_streams} audio track(s))")
    for path, why in skipped_files(folder):
        print(f"  skipped: {path.name} ({why})")
    for c in captures:
        if not c.audio_streams:
            raise ValueError(f"{c.path.name} has no sound; move it out of the folder or add it by hand in Kdenlive")
    for name in ("convert", "audio", "transcribe", "activity"):
        do_step(name, captures, cfg)
    for c in captures:
        since = _frozen_from(c, cfg)
        if since is not None:
            print(f"WARNING: the picture of {c.path.name} stands still from {mmss(since)} to the end. "
                  "Was the screen capture stuck?")
    edl = work_dir(folder) / "edl.json"
    if is_fresh(edl, *(_made(c, e) for c in captures for e in ("-words.json", "-activity.json"))):
        print("Keeping the existing edit list. (To start it over: step propose)")
    else:
        do_step("propose", captures, cfg)
    print(f"\n{report(folder, lean=lean)}\n\nEdit list: {edl}\nReview it (review lists only what needs a decision), then run: build")


def step(name, folder, cfg):
    captures = _captures(folder)
    for cap in captures:
        for ending in OUTPUTS[name]:
            _made(cap, ending).unlink(missing_ok=True)
    do_step(name, captures, cfg)


def youtube(folder, project=None, edl=None, keep=None, cfg=None):
    """Write <name>-youtube.md beside the project, with the chapters as the project has them now.

    With keep (the short version's keep-list) the spoken text follows the short version.
    """
    project = Path(project).absolute() if project else project_path(folder)
    if not project.exists():
        raise ValueError(f"{project} does not exist; run build first")
    total = project_length(project)
    found = chapters(project)
    lines, warnings = youtube_chapters(found, total)
    name = project.stem.removesuffix("-edit")
    md = write_youtube(project.with_name(f"{name}-youtube.md"), lines, name)
    spoken = work_dir(folder) / f"{name}-said.txt"
    pieces = short_layout(folder, keep, cfg, edl)[0] if keep else None
    spoken.write_text(said(folder, edl, found, pieces))
    print(f"YouTube text: {md}\nWhat is said in each chapter: {spoken}\n\nChapters:")
    print("\n".join(f"   {line}" for line in lines) or "   (none: add blue chapter guides first)")
    for problem in warnings + tag_problems(md.read_text()):
        print(f"WARNING: {problem}")


def _render_command(a):
    """captions, pack and vertical: they work on a finished video."""
    video = a.video.expanduser().absolute()
    project = a.project.expanduser().absolute() if getattr(a, "project", None) else None
    try:
        if not video.exists():
            raise ValueError(f"{video} does not exist")
        cfg = load_config()
        if a.command == "captions":
            from .captions import write_captions
            out = a.out.expanduser().absolute() if a.out else video.with_suffix(".srt")
            found = write_captions(video, cfg, out)
            print(f"Captions: {out} ({len(found)} captions)")
        elif a.command == "pack":
            from .pack import make_pack
            thumbs = tuple((a.thumb.split("|") + [""])[:2]) if a.thumb else None
            folder, notes, times, report = make_pack(video, cfg, project, a.text and a.text.expanduser().absolute(),
                                                     a.title, thumbs, ocr=not a.no_ocr)
            print(f"Upload pack: {folder}\nThumbnails from " + ", ".join(mmss(t) for t in times) + "\n")
            print(report)
            for note in notes:
                print(f"NOTE: {note}")
        else:
            from .vertical import make_shorts, plan_text
            folder, items = make_shorts(video, cfg, project, plan_only=a.plan)
            print(f"Shorts: {folder}\n{plan_text(items)}")
            if not items:
                print("No moment long enough was found; write shorts.json yourself.")
    except (ValueError, subprocess.CalledProcessError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


def _story(a, cfg):
    from . import story
    folder = a.folder.expanduser().absolute()
    if a.action == "new":
        print("Made:\n" + "\n".join(f"  {p}" for p in story.new_story(folder)))
        return
    if a.action == "script":
        pdf, script, seconds = story.write_script(folder, cfg)
        print(f"To read aloud: {pdf}\nScript: {script}\nAbout {mmss(seconds)}")
        return
    if a.action == "look":
        sheets, problems = story.look(folder, cfg, a.times)
        print("Pictures:\n" + "\n".join(f"  {p}" for p in sheets))
        print("\n".join(f"PROBLEM: {p}" for p in problems) or "Nothing is cut off or outside the picture.")
        return
    project, film, missing = story.build_story(folder, cfg, a.voice, not a.no_video)
    print(f"Project: {project}" + (f"\nVideo to watch: {film}" if film else ""))
    for scene, _, text in missing:
        print(f"CHECK (red guide), scene {scene}: {text}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kdenlive-autocut", description="Turn screen recordings into a Kdenlive project.")
    sub = ap.add_subparsers(dest="command", required=True)
    for name, text in (("run", "prepare everything and propose the edit list, then stop"),
                       ("build", "make the Kdenlive project from the edit list"),
                       ("report", "show what the edit list does"),
                       ("review", "list only what needs a decision, with the words around it"),
                       ("youtube", "write chapters for YouTube from the project, beside it"),
                       ("short", "make the short version from the keep-list .kdenlive_autocut/short.json")):
        p = sub.add_parser(name, help=text)
        p.add_argument("folder", type=Path)
        if name in ("run", "build", "report"):
            p.add_argument("--lean", action="store_true", help="a short report (lean = true in config.toml does this always)")
        if name != "run":
            p.add_argument("--edl", type=Path, help="another edit list than .kdenlive_autocut/edl.json")
        if name in ("build", "youtube", "short"):
            p.add_argument("--project", type=Path, help="another project file than the usual one")
        if name in ("youtube", "short"):
            p.add_argument("--keep", type=Path, help="the short version's keep-list" if name == "youtube"
                           else "another keep-list than .kdenlive_autocut/short.json")
        if name == "short":
            p.add_argument("--plan", action="store_true", help="only show what the keep-list plays, to check it")
    c = sub.add_parser("check", help="check a rendered video before uploading it")
    c.add_argument("video", type=Path)
    c.add_argument("--project", type=Path, help="its Kdenlive project, if not beside it with the same name")
    c.add_argument("--no-ocr", action="store_true", help="do not read the screen for private text")
    k = sub.add_parser("captions", help="write a .srt of what is said in a rendered video, beside it")
    k.add_argument("video", type=Path)
    k.add_argument("--out", type=Path, help="another file than <video>.srt")
    u = sub.add_parser("pack", help="put everything for the YouTube upload of a rendered video in one folder")
    u.add_argument("video", type=Path)
    u.add_argument("--project", type=Path, help="its Kdenlive project, if not beside it with the same name")
    u.add_argument("--text", type=Path, help="your YouTube text (titles, description, tags) to start from")
    u.add_argument("--title", help="the title the thumbnail text is made from")
    u.add_argument("--thumb", help='the thumbnail text, as "TOP LINE|BOTTOM LINE"')
    u.add_argument("--no-ocr", action="store_true", help="do not read the screen for private text in the check")
    v = sub.add_parser("vertical", help="make vertical Shorts from a rendered video's strongest moments")
    v.add_argument("video", type=Path)
    v.add_argument("--project", type=Path, help="its Kdenlive project, if not beside it with the same name")
    v.add_argument("--plan", action="store_true", help="only propose the moments (shorts.json), render nothing")
    t = sub.add_parser("story", help="make a video from a script, photos and prompts instead of a recording")
    t.add_argument("action", choices=("new", "script", "look", "build"),
                   help="new: files to start from; script: the narration to print; look: pictures to check; build: the project")
    t.add_argument("folder", type=Path)
    t.add_argument("times", nargs="*", help="look: only these moments, as SCENE:SECONDS (the first scene is 0)")
    t.add_argument("--voice", help="build: a recording of the narration, to use in place of the computer voice")
    t.add_argument("--no-video", action="store_true", help="build: only the Kdenlive project, no .mp4 to watch")
    s = sub.add_parser("step", help="redo one step for every recording")
    s.add_argument("name", choices=OUTPUTS)
    s.add_argument("folder", type=Path)
    a = ap.parse_args(argv)
    if a.command == "check":
        from .check import check_render, format_report
        findings = check_render(a.video.expanduser().absolute(), load_config(),
                                a.project and a.project.expanduser().absolute(), ocr=not a.no_ocr)
        print(format_report(findings))
        return 1 if any(f.status == "fix" for f in findings) else 0
    if a.command in ("captions", "pack", "vertical"):
        return _render_command(a)
    folder = a.folder.expanduser().absolute()
    try:
        cfg = load_config()
        if a.command == "story":
            _story(a, cfg)
            return 0
        lean = getattr(a, "lean", False) or cfg.lean
        if a.command == "run":
            run(folder, cfg, lean)
        elif a.command == "step":
            step(a.name, folder, cfg)
        else:
            _captures(folder)
            if not (work_dir(folder) / "edl.json").exists():
                raise ValueError("there is no edit list yet; use run first")
            edl = a.edl.expanduser().absolute() if getattr(a, "edl", None) else None
            keep = a.keep.expanduser().absolute() if getattr(a, "keep", None) else None
            if a.command == "short":
                if not (keep or keep_path(folder)).exists():
                    raise ValueError(f"there is no keep-list yet: write {keep_path(folder)} first")
                if not a.plan:
                    print(f"Short version: {build_short(folder, cfg, keep, a.project and a.project.expanduser(), edl)}\n")
                print(plan(folder, cfg, keep, edl))
                return 0
            if a.command == "youtube":
                youtube(folder, a.project and a.project.expanduser(), edl, keep, cfg)
                return 0
            if a.command == "review":
                print(review(folder, edl))
                return 0
            if a.command == "build":
                print(f"Project: {build(folder, cfg, edl, a.project and a.project.expanduser())}\n")
            print(report(folder, edl, lean))
    except ValueError as e:
        print(f"kdenlive-autocut: {e}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as e:
        print(f"kdenlive-autocut: {Path(str(e.cmd[0])).name} failed\n{(e.stderr or '').strip()[-2000:]}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
