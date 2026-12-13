"""One frame-exact timeline for portrait and landscape video, optional human narration and draft captions."""
from __future__ import annotations

import io
import json
import math
import subprocess
import tempfile
import zipfile
from typing import Literal
from pathlib import Path
from urllib.parse import urlsplit

from app.services import render

WIDTH, HEIGHT = 1080, 1920
MAX_SECONDS = 180
MAX_SHOTS = 24
MAX_LONG_SECONDS = 15 * 60
MAX_LONG_SHOTS = 80
MAX_TAKE_SECONDS = 175
KitFormat = Literal["short", "long"]
CREDIT_FRAMES = 5 * render.FPS
MAX_TAKE_BYTES = 8 * 1024 * 1024
MAX_UPLOAD_BYTES = 32 * 1024 * 1024
MAX_LONG_UPLOAD_BYTES = 48 * 1024 * 1024
SAMPLE_RATE = 48_000
BYTES_PER_FRAME = SAMPLE_RATE // render.FPS * 2
REVIEW_VERDICTS = {"contradicted", "not_addressed", "partly_supported", "unverifiable"}


class KitError(ValueError):
    """The requested selection needs an edit before it can be rendered."""


def _text(s):
    return render._clean_text(str(s or ""))


def _seconds(frames):
    return frames / render.FPS


def _cue(frames):
    return render._clock(_seconds(frames)).replace(",", ".")


def limits(format: KitFormat):
    return ((MAX_LONG_SECONDS, MAX_LONG_SHOTS, MAX_LONG_UPLOAD_BYTES) if format == "long"
            else (MAX_SECONDS, MAX_SHOTS, MAX_UPLOAD_BYTES))


def parse_cut(value: str, max_shots: int) -> list[tuple[int, int | None]]:
    """A cut lists [shot number, optional duration in whole frames], in playback order."""
    try:
        rows = json.loads(value)
    except (ValueError, RecursionError) as exc:
        raise KitError("The cut could not be read. Reload the timeline and try again.") from exc
    if not isinstance(rows, list) or not 1 <= len(rows) <= max_shots:
        raise KitError(f"Include 1 to {max_shots} scenes in this cut.")
    seen = set()
    for row in rows:
        if (not isinstance(row, list) or len(row) != 2 or type(row[0]) is not int or row[0] < 1
                or (row[1] is not None and (type(row[1]) is not int or row[1] < render.FPS))):
            raise KitError("Each scene needs a valid shot number and a duration of at least one second.")
        if row[0] in seen:
            raise KitError("Include each scene at most once in this cut.")
        seen.add(row[0])
    return [(number, frames) for number, frames in rows]


def make_plan(package, content, first_shot: int, last_shot: int | None, format: KitFormat = "short",
              *, cut: str | None = None):
    max_seconds, max_shots, _ = limits(format)
    shots = package.get("shots") or []
    beats = [beat for act in (content.get("acts") or []) for beat in (act.get("beats") or [])]
    if cut is None:
        last_shot = len(shots) if last_shot is None else last_shot
        if not (1 <= first_shot <= last_shot <= len(shots)):
            raise KitError("Choose a valid first and last shot from this script.")
        if last_shot - first_shot + 1 > max_shots:
            raise KitError(f"Choose a shorter selection: this format supports up to {max_shots} shots.")
        ordered = [(shot, beat, None) for shot, beat in
                   zip(shots[first_shot - 1:last_shot], beats[first_shot - 1:last_shot], strict=True)]
    else:
        by_number = {shot["shot_number"]: (shot, beat) for shot, beat in zip(shots, beats, strict=True)}
        ordered = []
        for number, frames in parse_cut(cut, max_shots):
            if number not in by_number:
                raise KitError(f"Scene {number} no longer exists. Reload the timeline and try again.")
            ordered.append((*by_number[number], frames))
    selected = []
    pending = []
    blocked = []
    cursor = 0
    for shot, beat, override in ordered:
        number = shot["shot_number"]
        narration = _text(shot.get("narration"))
        citations = shot.get("citations") or []
        verdict = (beat.get("support") or {}).get("verdict")
        if (not shot["included_in_timeline"] or not narration or beat.get("issues")
                or verdict in REVIEW_VERDICTS
                or any(not c["found"] or c.get("status") in {"false", "disputed"} for c in citations)
                or (shot.get("kind") == "fact" and not citations)):
            blocked.append(number)
            continue
        if shot.get("kind") == "fact" and verdict != "supported":
            pending.append(number)
        # Derive cues from whole video frames; keep a minimum per visual for very short reads.
        frames = override if override is not None else max(render.FPS, math.ceil(float(shot["duration_seconds"] or 0) * render.FPS - 1e-6))
        selected.append({"shot": shot, "narration": narration, "start": cursor, "frames": frames})
        cursor += frames
    if blocked:
        raise KitError(f"Review these shots before exporting: {', '.join(map(str, blocked))}. "
                       "Fix missing or disputed sources, unsupported wording, or empty narration.")
    if cursor + CREDIT_FRAMES > max_seconds * render.FPS:
        raise KitError(f"This selection exceeds {max_seconds // 60} minutes with credits. Choose a shorter shot range.")
    title = _text(package.get("title")) or "Global Pulse Studio"
    sources = render.cited_sources([scene["shot"] for scene in selected])
    return {"title": title, "scenes": selected, "sources": sources, "pending": pending,
            "credits_start": cursor, "total": cursor + CREDIT_FRAMES, "format": format, "edited": cut is not None}


def _url(value):
    """Only ordinary external web addresses belong in a copyable publishing description."""
    if not isinstance(value, str) or not value or any(c.isspace() for c in value):
        return ""
    try:
        parts = urlsplit(value)
        return value if parts.scheme in {"https", "http"} and parts.hostname and not parts.username else ""
    except ValueError:
        return ""


def _source_label(source):
    label = " · ".join(filter(None, (_text(source.get("outlet")),
                                     _text(source.get("title")) or _text(source.get("text")))))
    label = label or _text(source["id"])
    if source.get("governance_type") == "state_controlled":
        label += " (state-controlled source)"
    return label


def _documents(plan, missing):
    read = [_text(plan["title"]), "", "Record each block separately and align its first word to the start cue.",
            "The MP4 is silent. Do not read the timestamps. The optional captions are a timing guide;",
            "adjust them after recording. The last five seconds are for credits.", ""]
    if plan.get("narrated"):
        read[2:5] = ["Your recorded takes start at the cues below. Longer takes extend their shots.",
                     "The captions use the script, not a transcription. Review them before uploading.",
                     "The last five seconds are silent for credits."]
    if silent := plan.get("silent_scenes"):
        read.extend(["No voiceover was added for these scenes: " + ", ".join(map(str, silent)), ""])
    if plan["pending"]:
        read.extend(["Check these factual shots against their sources before publishing: "
                     + ", ".join(map(str, plan["pending"])), ""])
    if missing:
        read.extend(["No readable staged visual (title card used): " + ", ".join(map(str, missing)), ""])
    desc = [_text(plan["title"]), "", "Reporting sources:"]
    for source in plan["sources"]:
        desc.append(_source_label(source) + (" — " + link if (link := _url(source.get("url"))) else ""))
    if not plan["sources"]:
        desc.append("No sources attached to the selected shots.")
    desc.extend(["", "Visual credits:"])
    srt, caption_index = [], 0
    for scene in plan["scenes"]:
        shot, start, frames = scene["shot"], scene["start"], scene["frames"]
        read.extend([f"{_cue(start)}–{_cue(start + frames)} · Shot {shot['shot_number']}", scene["narration"], ""])
        caption_seconds = scene.get("audio_seconds", _seconds(frames))
        chunks = render.caption_chunks(scene["narration"])
        for chunk, (a, b) in zip(chunks, render.chunk_times(chunks, caption_seconds)):
            if chunk and b > a:
                caption_index += 1
                srt.append(f"{caption_index}\n{render._clock(_seconds(start) + a)} --> {render._clock(_seconds(start) + b)}\n{chunk}\n")
        if shot.get("media_asset") and shot["shot_number"] not in missing:
            credit = _text(shot["media_asset"].get("source_credit"))
            desc.append(f"Shot {shot['shot_number']}: {credit or 'Add credit and verify permission before publishing.'}")
    read.append(f"{_cue(plan['credits_start'])}–{_cue(plan['total'])} · Credits only.")
    desc.extend(["", "Confirm you can publish each visual; add any missing license links or attributions."])
    return "\n".join(read) + "\n", "\n".join(srt), "\n".join(desc) + "\n"


def _portrait(title, scene=None, sources=()):
    """Keep photos and map legends intact; leave room for mobile playback UI."""
    from PIL import Image, ImageDraw, ImageOps

    paper = scene is None
    image = Image.new("RGB", (WIDTH, HEIGHT), render.PAPER if paper else render.GRAPHITE)
    d = ImageDraw.Draw(image)
    ink = render.PRINT if paper else render.INK
    accent = render.PRINT_ACCENT if paper else render.ACCENT
    d.rectangle((86, 223, 123, 228), fill=accent)
    d.text((142, 210), "Global Pulse Studio", font=render._font(30, True), fill=ink, anchor="lt")
    d.line((86, 284, 922, 284), fill=render.RULE if paper else (86, 95, 88), width=2)
    if paper:
        d.text((86, 399), "Sources", font=render._font(95, True), fill=ink, anchor="lt")
        for i, source in enumerate(sources[:6]):
            d.text((86, 590 + i*106), render._fit(_source_label(source), render._font(37), 830),
                   font=render._font(37), fill=ink, anchor="lt")
        if len(sources) > 6:
            d.text((86, 1260), "Full credits in the description", font=render._font(33), fill=ink, anchor="lt")
        return image, True

    shot = scene["shot"]
    heading = title if scene["start"] == 0 else (_text(shot.get("act_title")) or title)
    for i, line in enumerate(render._limited_lines(heading, 85, 825, 3, bold=True)):
        d.text((86, 426 + i*98), line, font=render._font(85, True), fill=ink, anchor="lt")
    media = shot.get("media_asset") or {}
    raw = None
    if path := media.get("file_path"):
        try:
            with Image.open(path) as asset:
                raw = ImageOps.contain(ImageOps.exif_transpose(asset).convert("RGB"), (836, 720))
        except (OSError, ValueError, Image.DecompressionBombError):
            raw = None
    if raw is not None:
        y = 786
        image.paste(raw, (86 + (836 - raw.width)//2, y))
        credit = _text(media.get("source_credit"))
        if credit:
            for i,line in enumerate(render._limited_lines(credit, 27, 825, 2)):
                d.text((86, y+raw.height+22+i*38), line, font=render._font(27), fill=render.MUTED, anchor="lt")
    else:
        # An editorial title card is a deliberate fallback, not footage of the event.
        d.line((86, 864, 922, 864), fill=(86, 95, 88), width=2)
        d.text((86, 924), f"SHOT {shot['shot_number']:02d}", font=render._font(36, True), fill=accent, anchor="lt")
    return image, raw is not None


def _landscape(title, scene):
    """Compose for a 16:9 frame without cropping archival images or map legends."""
    from PIL import Image, ImageDraw, ImageOps

    shot = scene["shot"]
    image = Image.new("RGB", (render.WIDTH, render.HEIGHT), render.GRAPHITE)
    d = ImageDraw.Draw(image)
    d.rectangle((96, 80, 140, 86), fill=render.ACCENT)
    d.text((160, 69), "Global Pulse Studio", font=render._font(32, True), fill=render.INK, anchor="lt")
    d.line((96, 143, 1824, 143), fill=(86, 95, 88), width=2)
    d.text((96, 294), f"SCENE {shot['shot_number']:02d}", font=render._font(29, True), fill=render.ACCENT, anchor="lt")
    heading = title if scene["start"] == 0 else (_text(shot.get("act_title")) or title)
    media = shot.get("media_asset") or {}
    raw = None
    if path := media.get("file_path"):
        try:
            with Image.open(path) as asset:
                raw = ImageOps.contain(ImageOps.exif_transpose(asset).convert("RGB"), (1072, 690))
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
    for i, line in enumerate(render._limited_lines(heading, 63 if raw else 84, 600 if raw else 1500, 5, bold=True)):
        d.text((96, 377 + i*77), line, font=render._font(63 if raw else 84, True), fill=render.INK, anchor="lt")
    if raw is not None:
        image.paste(raw, (752 + (1072 - raw.width)//2, 197 + (690 - raw.height)//2))
        credit = _text(media.get("source_credit"))
        for i, line in enumerate(render._limited_lines(credit, 26, 1072, 2)) if credit else ():
            d.text((752, 912+i*35), line, font=render._font(26), fill=render.MUTED, anchor="lt")
    return image, raw is not None


def _decode_take(ffmpeg: str, number: int, data: bytes, path: Path) -> bytes:
    """Decode only supported audio containers with bounded duration and runtime."""
    if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        kind = "wav"
    elif data.startswith(b"ID3") or (len(data) > 1 and data[0] == 255 and data[1] & 0xe0 == 0xe0):
        kind = "mp3"
    elif data[4:8] == b"ftyp":
        kind = "mov"  # Voice Memos and other M4A recorders
    else:
        raise KitError(f"Shot {number}: choose a WAV, MP3 or M4A recording.")
    path.write_bytes(data)
    # M4A may store metadata at the end; allow seeking but disable external data references.
    demuxer = ["-enable_drefs", "0"] if kind == "mov" else []
    try:
        proc = subprocess.run(
            [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file,pipe",
             "-f", kind, *demuxer, "-i", str(path), "-map", "0:a:0", "-vn", "-sn", "-dn",
             "-t", str(MAX_TAKE_SECONDS + 1), "-ac", "1", "-ar", str(SAMPLE_RATE),
             "-f", "s16le", "pipe:1"],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=20, check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise KitError(f"Shot {number}: couldn’t read the audio. Try exporting that take as WAV or MP3.") from exc
    if not proc.stdout:
        raise KitError(f"Shot {number}: the recording has no audio.")
    if len(proc.stdout) > MAX_TAKE_SECONDS * SAMPLE_RATE * 2:
        raise KitError(f"Shot {number}: keep each take to {MAX_TAKE_SECONDS} seconds or less.")
    return proc.stdout


def _assemble_voiceover(ffmpeg: str, plan, takes: dict[int, bytes], path: Path):
    expected = {s["shot"]["shot_number"] for s in plan["scenes"]}
    if not takes or takes.keys() - expected or (not plan["edited"] and takes.keys() != expected):
        raise KitError("Add recordings only for scenes in this cut." if plan["edited"] else
                       "Add exactly one recording for each selected shot.")
    max_seconds, _, _ = limits(plan["format"])
    scenes, cursor, silent = [], 0, []
    with path.open("wb") as mix:
        for scene in plan["scenes"]:
            number = scene["shot"]["shot_number"]
            pcm = _decode_take(ffmpeg, number, takes[number], path.with_name("take-input")) if number in takes else b""
            if not pcm:
                silent.append(number)
            frames = max(scene["frames"], (len(pcm) + BYTES_PER_FRAME - 1) // BYTES_PER_FRAME)
            if cursor + frames + CREDIT_FRAMES > max_seconds * render.FPS:
                raise KitError(f"With the recording for shot {number}, this export exceeds {max_seconds // 60} minutes. "
                               "Use a shorter take or a smaller shot range.")
            scenes.append({**scene, "start": cursor, "frames": frames,
                           "audio_seconds": len(pcm) / (SAMPLE_RATE * 2)})
            mix.write(pcm)
            mix.write(bytes(frames * BYTES_PER_FRAME - len(pcm)))
            cursor += frames
        mix.write(bytes(CREDIT_FRAMES * BYTES_PER_FRAME))
    return {**plan, "scenes": scenes, "credits_start": cursor, "total": cursor + CREDIT_FRAMES, "narrated": True, "silent_scenes": silent}


def render_zip(plan, language: str, takes: dict[int, bytes] | None = None) -> bytes:
    status = render.toolchain_status()
    if not status["available"]:
        raise render.RenderUnavailable(status["missing"])
    labels = [plan["title"]] + [_source_label(s) for s in plan["sources"]]
    labels += [_text(s["shot"].get("act_title")) for s in plan["scenes"]]
    labels += [_text((s["shot"].get("media_asset") or {}).get("source_credit")) for s in plan["scenes"]]
    if (language == "hi" or any(render.has_devanagari(text) for text in labels)) and not status["hindi_text"]:
        raise render.RenderUnavailable(["FriBiDi (needed to draw Hindi text)"])
    ffmpeg = status["ffmpeg"]
    missing = []
    wide = plan["format"] == "long"
    suffix = "long" if wide else "short"
    with tempfile.TemporaryDirectory(prefix="gps-recording-kit-") as tmp:
        root = Path(tmp)
        if takes is not None:
            plan = _assemble_voiceover(ffmpeg, plan, takes, root / "voiceover.pcm")
        entries = [(s, s["frames"]) for s in plan["scenes"]] + [(None, CREDIT_FRAMES)]
        for i, (scene, frames) in enumerate(entries):
            if wide and scene is None:
                image = render._end_card([s["shot"] for s in plan["scenes"]],
                                         render.LABELS.get(language, render.LABELS["en"]))
                has_visual = True
            elif wide:
                image, has_visual = _landscape(plan["title"], scene)
            else:
                image, has_visual = _portrait(plan["title"], scene, plan["sources"])
            if scene is not None and not has_visual:
                missing.append(scene["shot"]["shot_number"])
            frame = root / f"frame-{i}.png"
            image.save(frame)
            render._run([ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-loop", "1", "-framerate", str(render.FPS),
                         "-i", str(frame), "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset",
                         "ultrafast", "-crf", "23", "-maxrate", "1500k", "-bufsize", "3000k", "-pix_fmt", "yuv420p",
                         str(root / f"part-{i}.mp4")])
        concat = root / "segments.txt"
        concat.write_text("".join(f"file 'part-{i}.mp4'\n" for i in range(len(entries))), encoding="utf-8")
        video = root / f"silent-{suffix}.mp4"
        render._run([ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-f", "concat", "-safe", "1", "-i", str(concat),
                     "-c", "copy", "-movflags", "+faststart", str(video)])
        if takes is not None:
            narrated = root / f"narrated-{suffix}.mp4"
            render._run([ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-i", str(video),
                         "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-i", str(root / "voiceover.pcm"),
                         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
                         "-movflags", "+faststart", str(narrated)])
            video = narrated
        read, srt, desc = _documents(plan, missing)
        result = io.BytesIO()
        with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as kit:
            kit.write(video, video.name, compress_type=zipfile.ZIP_STORED)
            kit.writestr("recording-script.txt", read)
            kit.writestr("caption-guide.srt", srt)
            kit.writestr("youtube-description.txt", desc)
        return result.getvalue()
