"""One frame-exact timeline for portrait and landscape video, optional human narration and draft captions."""
from __future__ import annotations

import io
from array import array
import json
import math
import re
import subprocess
import sys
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
              *, cut: str | None = None, changed_sources: frozenset[str] | set[str] = frozenset(), duration_limit: int | None = None):
    max_seconds, max_shots, _ = limits(format)
    if duration_limit is not None:
        max_seconds = min(max_seconds, duration_limit)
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
                or changed_sources.intersection(beat.get("citations") or [])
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
                       "Fix changed, missing or disputed sources, unsupported wording, or empty narration.")
    if cursor + CREDIT_FRAMES > max_seconds * render.FPS:
        raise KitError(f"This selection exceeds {max_seconds // 60} minute{'s' if max_seconds != 60 else ''} with credits. Choose a shorter shot range.")
    title = _text(package.get("title")) or "Global Pulse Studio"
    sources = render.cited_sources([scene["shot"] for scene in selected])
    return {"title": title, "scenes": selected, "sources": sources, "pending": pending,
            "credits_start": cursor, "total": cursor + CREDIT_FRAMES, "format": format, "edited": cut is not None, "max_seconds": max_seconds}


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


def _documents(plan, missing, language='en'):
    read = [_text(plan["title"]), "", "Record each block separately and align its first word to the start cue.",
            "The MP4 is silent. Do not read the timestamps. The optional captions are a timing guide;",
            "adjust them after recording. The last five seconds are for credits.", ""]
    if plan.get("narrated"):
        read[2:5] = ["Your recorded takes start at the cues below. Longer takes extend their shots.",
                     "Voiceover levels are balanced without changing timing. Captions follow the script, not a transcription.",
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
    last_act = None
    for scene in plan["scenes"]:
        shot, start, frames = scene["shot"], scene["start"], scene["frames"]
        if plan["edited"] and _act_number(scene) != last_act:
            read.extend([f"{_cue(start)} · {_chapter_title(scene, language)}", ""])
            last_act = _act_number(scene)
        read.extend([f"{_cue(start)}–{_cue(start + frames)} · Shot {shot['shot_number']}", scene["narration"], ""])
        caption_seconds = scene.get("audio_seconds", _seconds(frames))
        chunks = render.caption_chunks(scene["narration"])
        for chunk, (a, b) in zip(chunks, render.chunk_times(chunks, caption_seconds)):
            if chunk and b > a:
                caption_index += 1
                srt.append(f"{caption_index}\n{render._clock(_seconds(start) + a)} --> {render._clock(_seconds(start) + b)}\n{chunk}\n")
        if shot.get("media_asset") and shot["shot_number"] not in missing:
            credit = _text(shot["media_asset"].get("source_credit"))
            if "https://commons.wikimedia.org/?curid=" in credit:
                title = _text(shot["media_asset"].get("caption"))
                credit = f"{title} · {credit}" if title else credit
            desc.append(f"Shot {shot['shot_number']}: {credit or 'Add credit and verify permission before publishing.'}")
    read.append(f"{_cue(plan['credits_start'])}–{_cue(plan['total'])} · Credits only.")
    desc.extend(["", "Confirm you can publish each visual; add any missing license links or attributions."])
    return "\n".join(read) + "\n", "\n".join(srt), "\n".join(desc) + "\n"


def _staged_visual(shot, bounds):
    """Fit the whole source, including map legends and original photo edges."""
    from PIL import Image, ImageOps

    if path := (shot.get("media_asset") or {}).get("file_path"):
        try:
            with Image.open(path, formats=["JPEG", "PNG", "WEBP"]) as asset:
                source = ImageOps.exif_transpose(asset).convert("RGB")
                return ImageOps.contain(source, bounds, Image.Resampling.LANCZOS)
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
    return None


def _scene_frame(title, scene, wide, language):
    """Lead with the picture, not a repeated headline. Keep UI-safe space on shorts."""
    from PIL import Image, ImageDraw

    hi = language == "hi"
    size = (render.WIDTH, render.HEIGHT) if wide else (WIDTH, HEIGHT)
    x, top, right, bottom = (96, 128, 1824, 908) if wide else (72, 316, 936, 1432)
    visual = _staged_visual(scene["shot"], (right - x, bottom - top))
    image = Image.new("RGB", size, render.BLACK if visual is not None else render.GRAPHITE)
    draw = ImageDraw.Draw(image)
    label_y = 68 if wide else 215
    draw.rectangle((x, label_y + 10, x + 30, label_y + 14), fill=render.ACCENT)
    heading = (title if scene["start"] == 0 else _text(scene["shot"].get("act_title"))) or title
    if visual is not None:
        left = x + (right - x - visual.width) // 2
        y = top + (bottom - top - visual.height) // 2
        image.paste(visual, (left, y))
        draw.text((x + 48, label_y), render._fit(heading, render._font(30, True), right - x - 48),
                  font=render._font(30, True), fill=render.INK, anchor="lt")
        credit = _text((scene["shot"].get("media_asset") or {}).get("source_credit"))
        if "https://commons.wikimedia.org/?curid=" in credit:
            credit = credit.split(" · https://commons.wikimedia.org/?curid=", 1)[0] + " · Wikimedia Commons"
        if credit:
            lines = render._limited_lines(credit, 25 if wide else 26, right - x, 2)
            render._lines(draw, lines, x, min(y + visual.height + 20, bottom + 20), 25 if wide else 26,
                          render.MUTED, step=34)
    else:
        # A planned shot without footage should never look like archival evidence.
        label = "दृश्य चाहिए" if hi else "VISUAL NEEDED"
        draw.text((x + 48, label_y), label, font=render._font(30, True), fill=render.ACCENT, anchor="lt")
        draw.line((x, top, right, top), fill=(86, 95, 88), width=2)
        lines = render._limited_lines(heading, 78, right - x, 3, bold=True)
        cursor = render._lines(draw, lines, x, top + 96, 78, render.INK, bold=True, step=102)
        cue = _text(scene["shot"].get("broll"))
        if cue:
            lines = render._limited_lines(cue, 38, right - x, 3)
            render._lines(draw, lines, x, cursor + 42, 38, render.MUTED, step=54)
    return image, visual is not None


def _act_number(scene):
    return scene["shot"].get("act_index") or 1


def _chapter_title(scene, language):
    name = _text(scene["shot"].get("act_title"))
    return re.sub(r"^(?:act|chapter|अंक)\s+(?:\d+|[ivxlcdm]+)\b\s*(?:[:.·–—-]\s*)?", "", name, flags=re.I).strip() or (
        f"अध्याय {_act_number(scene)}" if language == "hi" else f"Chapter {_act_number(scene)}"
    )


def _editorial_title(frame, label, title, wide, *, opener=False):
    """Typeset over the existing shot, inside vertical playback safe areas."""
    from PIL import ImageDraw

    image = frame.copy()
    draw = ImageDraw.Draw(image)
    x, right = (96, 1824) if wide else (72, 936)
    top = (332 if opener else 565) if wide else (548 if opener else 955)
    size = (87 if opener else 66) if wide else (71 if opener else 59)
    step = round(size * 1.23)
    lines = render._limited_lines(title, size, right - x - 88, 3, bold=True)
    draw.rectangle((x, top, right, top + 109 + step * len(lines)), fill=render.BLACK)
    draw.rectangle((x + 35, top + 36, x + 62, top + 40), fill=render.ACCENT)
    draw.text((x + 78, top + 25), label, font=render._font(27, True), fill=render.ACCENT, anchor="lt")
    render._lines(draw, lines, x + 35, top + 80, size, render.INK, bold=True, step=step)
    return image


def _picture_beats(frames, *, opening, chapter, visual):
    """Split picture only: do not add or move a frame of narration or captions."""
    if opening and visual and frames >= 72:
        return [("picture", 15), ("hook", 24), ("chapter", min(frames - 39, 55)),
                ("picture", max(0, frames - 94))]
    if chapter:
        hold = min(frames, 65)
        return [("chapter", hold), ("picture", frames - hold)]
    return [("picture", frames)]


def _portrait_credits(sources, language):
    from PIL import Image, ImageDraw

    hi = language == "hi"
    image = Image.new("RGB", (WIDTH, HEIGHT), render.PAPER)
    d = ImageDraw.Draw(image)
    d.rectangle((72, 225, 111, 230), fill=render.PRINT_ACCENT)
    d.text((131, 211), "Global Pulse Studio", font=render._font(30, True), fill=render.PRINT, anchor="lt")
    d.line((72, 283, 936, 283), fill=render.RULE, width=2)
    d.text((72, 373), "स्रोत" if hi else "Sources", font=render._font(86, True),
           fill=render.PRINT, anchor="lt")
    for i, source in enumerate(sources[:5]):
        lines = render._limited_lines(_source_label(source), 35, 807, 2)
        render._lines(d, lines, 72, 542 + i * 126, 35, render.PRINT, step=49)
    if len(sources) > 5:
        more = "पूरे स्रोत विवरण में हैं" if hi else "Full sources in the description"
        d.text((72, 1230), more, font=render._font(34), fill=render.PRINT_MUTED, anchor="lt")
    return image


def _level_take(pcm: bytes) -> bytes:
    """Narrow level differences between takes, with headroom and no timing changes."""
    if not pcm:
        return pcm
    samples = array("h")
    samples.frombytes(pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    # Measure only active samples so pauses and trimmed room noise do not drive the gain.
    active_square, active_count, peak = 0, 0, 0
    for value in samples:
        magnitude = abs(value)
        peak = max(peak, magnitude)
        if magnitude >= 328:  # -40 dBFS
            active_square += value * value
            active_count += 1
    if not active_count:
        return pcm
    rms = math.sqrt(active_square / active_count)
    gain = min(2.0, 32768 * 10 ** (-20 / 20) / rms, 26028 / peak)  # +6 dB max, -2 dBFS peak
    edge = min(len(samples) // 2, SAMPLE_RATE // 200)  # 5 ms to avoid clicks at cut boundaries
    for i, value in enumerate(samples):
        envelope = min(1.0, min(i, len(samples) - 1 - i) / edge) if edge else 1.0
        samples[i] = round(value * gain * envelope)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples.tobytes()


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
    max_seconds = min(max_seconds, plan.get("max_seconds", max_seconds))
    scenes, cursor, silent = [], 0, []
    with path.open("wb") as mix:
        for scene in plan["scenes"]:
            number = scene["shot"]["shot_number"]
            pcm = _decode_take(ffmpeg, number, takes[number], path.with_name("take-input")) if number in takes else b""
            if not pcm:
                silent.append(number)
            frames = max(scene["frames"], (len(pcm) + BYTES_PER_FRAME - 1) // BYTES_PER_FRAME)
            if cursor + frames + CREDIT_FRAMES > max_seconds * render.FPS:
                raise KitError(f"With the recording for shot {number}, this export exceeds {max_seconds // 60} minute{'s' if max_seconds != 60 else ''}. "
                               "Use a shorter take or a smaller shot range.")
            scenes.append({**scene, "start": cursor, "frames": frames,
                           "audio_seconds": len(pcm) / (SAMPLE_RATE * 2)})
            mix.write(_level_take(pcm))
            mix.write(bytes(frames * BYTES_PER_FRAME - len(pcm)))
            cursor += frames
        mix.write(bytes(CREDIT_FRAMES * BYTES_PER_FRAME))
    return {**plan, "scenes": scenes, "credits_start": cursor, "total": cursor + CREDIT_FRAMES, "narrated": True, "silent_scenes": silent}


def render_zip(plan, language: str, takes: dict[int, bytes] | None = None, *,
               max_output: int | None = None, post_drafts: dict | None = None) -> bytes:
    status = render.toolchain_status()
    if not status["available"]:
        raise render.RenderUnavailable(status["missing"])
    labels = [plan["title"]] + [_source_label(s) for s in plan["sources"]]
    labels += [_text(s["shot"].get(key)) for s in plan["scenes"] for key in ("act_title", "broll")]
    labels += [s["narration"] for s in plan["scenes"]]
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
        part_count = 0
        last_act = None
        for i, (scene, frames) in enumerate(entries):
            beats = [("picture", frames)]
            if wide and scene is None:
                image = render._end_card([s["shot"] for s in plan["scenes"]],
                                         render.LABELS.get(language, render.LABELS["en"]))
            elif scene is None:
                image = _portrait_credits(plan["sources"], language)
            else:
                image, has_visual = _scene_frame(plan["title"], scene, wide, language)
                if not has_visual:
                    missing.append(scene["shot"]["shot_number"])
                act = _act_number(scene)
                credit = _text((scene["shot"].get("media_asset") or {}).get("source_credit"))
                eligible = has_visual and bool(credit) and "ai-generated" not in credit.lower()
                if plan["edited"]:
                    beats = _picture_beats(frames, opening=i == 0, chapter=act != last_act, visual=eligible)
                last_act = act
            for kind, length in beats:
                if not length:
                    continue
                picture = image
                if kind == "hook":
                    picture = _editorial_title(image, "Global Pulse Studio", plan["title"], wide, opener=True)
                elif kind == "chapter":
                    number = _act_number(scene)
                    label = f"अध्याय {number:02d}" if language == "hi" else f"CHAPTER {number:02d}"
                    picture = _editorial_title(image, label, _chapter_title(scene, language), wide)
                frame = root / f"frame-{part_count}.png"
                picture.save(frame)
                render._run([ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-loop", "1", "-framerate", str(render.FPS),
                             "-i", str(frame), "-frames:v", str(length), "-an", "-c:v", "libx264", "-preset",
                             "veryfast", "-tune", "stillimage", "-crf", "20", "-maxrate", "4500k", "-bufsize", "9000k",
                             "-pix_fmt", "yuv420p", str(root / f"part-{part_count}.mp4")])
                part_count += 1
        concat = root / "segments.txt"
        concat.write_text("".join(f"file 'part-{i}.mp4'\n" for i in range(part_count)), encoding="utf-8")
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
        read, srt, desc = _documents(plan, missing, language)
        if plan["edited"] and srt.strip():
            captions = root / "captions.srt"
            captions.write_text(srt, encoding="utf-8")
            captioned = root / "captioned.mp4"
            render._run([ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-i", str(video),
                         "-i", str(captions), "-map", "0:v", "-map", "0:a?", "-map", "1:s",
                         "-c", "copy", "-c:s", "mov_text", "-disposition:s:0", "0",
                         "-metadata:s:s:0", f"language={'hin' if language == 'hi' else 'eng'}",
                         "-movflags", "+faststart", str(captioned)])
            captioned.replace(video)
        if max_output is not None and video.stat().st_size > max_output:
            raise KitError("This rough export is too large. Queue a shorter cut.")
        result = io.BytesIO()
        with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as kit:
            kit.write(video, video.name, compress_type=zipfile.ZIP_STORED)
            kit.writestr("recording-script.txt", read)
            kit.writestr("caption-guide.srt", srt, compress_type=zipfile.ZIP_STORED)
            kit.writestr("youtube-description.txt", desc)
            if post_drafts:
                kit.writestr("post-drafts.json", json.dumps(post_drafts, ensure_ascii=False, indent=2))
            if max_output is not None:
                kit.writestr("README.txt", "Rough export only. Review the video, captions, sources and rights before posting. Nothing has been posted.\n")
        if max_output is not None and result.tell() > max_output:
            raise KitError("This rough export is too large. Queue a shorter cut.")
        return result.getvalue()
