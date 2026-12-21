import subprocess
import sys

from .media import CONVERTED, ffmpeg_to, is_fresh, work_dir


def convert(cap, cfg):
    """1080p constant-frame-rate copy for Kdenlive; the original is only read."""
    out = work_dir(cap.path.parent) / f"{cap.path.stem}{CONVERTED}.mp4"
    if is_fresh(out, cap.path):
        return out
    fit = (f"scale={cfg.width}:{cfg.height}:force_original_aspect_ratio=decrease,"
           f"pad={cfg.width}:{cfg.height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={cfg.fps}")
    source = ["-i", cap.path, "-map", "0:v:0", "-map", "0:a?"]
    tail = ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    try:
        return ffmpeg_to(out, ["-vaapi_device", cfg.vaapi_device, *source,
                               "-vf", f"{fit},format=nv12,hwupload",
                               "-c:v", "h264_vaapi", "-qp", "20", "-g", "60", *tail])
    except subprocess.CalledProcessError:
        print("Graphics-chip encoding failed; using the slower software encoder.", file=sys.stderr)
        return ffmpeg_to(out, [*source, "-vf", f"{fit},format=yuv420p",
                               "-c:v", "libx264", "-crf", "18", "-preset", "fast", "-g", "60", *tail])
