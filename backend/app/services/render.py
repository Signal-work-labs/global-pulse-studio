"""Render a rough-cut MP4 from a production package.

The production package (:mod:`app.services.production`) says which lines made the timeline and what each
one cites. This module turns it into a 1920x1080 H.264/AAC video:

- a title card, then one segment per line, then a sources card;
- each line shows its staged image with a slow zoom, or the B-roll cue when no image is staged yet;
- the narration appears as captions at the bottom, split into short pieces timed through the line;
- with narration audio, each line lasts as long as its voice (plus a short pause), so cards follow the voice.

Text is drawn with Pillow using the bundled Noto Sans Devanagari, which covers English and Hindi. Hindi needs
Pillow's Raqm layout, which in turn needs the FriBiDi library on the machine (``apt-get install libfribidi0``);
without it Devanagari comes out broken, so Hindi renders are refused instead. Blocked ``[NEEDS SOURCE]`` lines
never enter the render, matching the timeline and captions.
"""
from __future__ import annotations

import functools
import io
import math
import re
import shutil
import subprocess
import tempfile
import wave
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.services.production import format_runtime
from app.services.scriptwriter import NEEDS_SOURCE

WIDTH = 1920
HEIGHT = 1080
FPS = 30
PAUSE_SECONDS = 0.4  # breath after each narrated line
TITLE_SECONDS = 2.6
TITLE_FADE_SECONDS = 0.24
END_MAX_SECONDS = 6.0
END_MIN_SECONDS = 2.6
SOURCE_ROWS = 8
ZOOM = 0.035  # restrained push-in; locator maps stay still
SAMPLE_RATE = 24000  # Gemini TTS output; silence is written at the same rate

GRAPHITE = (24, 27, 26)
BLACK = (14, 16, 15)
INK = (249, 247, 239)
MUTED = (189, 196, 189)
PAPER = (237, 234, 224)
PRINT = (29, 33, 31)
PRINT_MUTED = (73, 80, 75)
RULE = (182, 184, 174)
ACCENT = (243, 137, 91)
PRINT_ACCENT = (160, 67, 40)
MARGIN = 108

MAP_CREDIT = "Basemap: Natural Earth"  # geomap.CREDIT starts with this
FONT_FILE = Path(__file__).resolve().parent.parent / "data" / "fonts" / "NotoSansDevanagari.ttf"

LABELS = {
    "en": {
        "act": "Act {n}", "visual": "Visual needed", "draft": "Draft rough cut", "sources": "Sources",
        "more": "+{n} more in the source sheet", "state": "state media", "facts": "Fact list",
        "none": "No sources attached to these scenes",
    },
    "hi": {
        "act": "अंक {n}", "visual": "दृश्य चाहिए", "draft": "ड्राफ़्ट रफ़ कट", "sources": "स्रोत",
        "more": "+{n} और, सोर्स शीट में", "state": "सरकारी मीडिया", "facts": "तथ्य सूची",
        "none": "इन दृश्यों के लिए कोई स्रोत नहीं जोड़ा गया है",
    },
}

INSTALL_HINT = (
    "Rendering needs ffmpeg and Pillow (for example `apt-get install ffmpeg` or `brew install ffmpeg`, and "
    "`pip install 'pillow>=10.0.0'`). Hindi also needs FriBiDi (`apt-get install libfribidi0`). Restart afterwards."
)


class RenderError(Exception):
    """Base class for render problems the router turns into HTTP responses."""


class RenderUnavailable(RenderError):
    """ffmpeg, Pillow or (for Hindi) FriBiDi is missing from this machine."""

    def __init__(self, missing: List[str]):
        self.missing = missing
        super().__init__(f"Missing render dependency: {', '.join(missing)}")


class NothingToRender(RenderError):
    """Every beat is blocked on a missing source, or the script has no timed beats."""


class RenderFailed(RenderError):
    """ffmpeg was available but the encode failed."""

    def __init__(self, log: str):
        self.log = log
        super().__init__("ffmpeg could not assemble the video.")


def toolchain_status() -> Dict[str, Any]:
    """Report whether the render toolchain is usable, without importing Pillow globally."""
    ffmpeg = shutil.which("ffmpeg")
    try:
        from PIL import features
        pillow, hindi = True, bool(features.check("raqm"))
    except Exception:  # pragma: no cover - depends on the environment
        pillow, hindi = False, False
    missing = [name for name, ok in (("ffmpeg", ffmpeg), ("Pillow", pillow)) if not ok]
    return {"available": not missing, "ffmpeg": ffmpeg, "pillow": pillow, "hindi_text": hindi, "missing": missing}


def renderable_shots(package: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Timeline beats that can actually be drawn: included and longer than zero seconds."""
    return [
        shot for shot in package.get("shots") or []
        if shot.get("included_in_timeline") and (shot.get("duration_seconds") or 0) > 0
    ]


def has_devanagari(text: str) -> bool:
    return any("ऀ" <= ch <= "ॿ" for ch in text or "")


@functools.lru_cache(maxsize=None)
def _font(size: int, bold: bool = False):
    from PIL import ImageFont

    try:
        font = ImageFont.truetype(str(FONT_FILE), size)
        font.set_variation_by_name("Bold" if bold else "Regular")
        return font
    except Exception:  # pragma: no cover - font file removed
        return ImageFont.load_default(size=size)


def _clean_text(text: str) -> str:
    """Collapse whitespace and remove the inline NEEDS SOURCE marker."""
    cleaned = (text or "").replace(NEEDS_SOURCE, " ")
    return re.sub(r"\s+", " ", cleaned).strip()


def _wrap_text(text: str, font, max_width: int) -> List[str]:
    """Greedy word wrap measured with the actual font; never returns an empty list."""
    words = _clean_text(text).split()
    lines: List[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and font.getlength(candidate) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines or [""]


def _fit(text: str, font, max_width: int) -> str:
    """One line, cut with an ellipsis if it does not fit."""
    if font.getlength(text) <= max_width:
        return text
    while text and font.getlength(text + "…") > max_width:
        text = text[:-1]
    return text.rstrip() + "…"


def shoot_has_broll(shot: Dict[str, Any]) -> bool:
    """True when the beat carries a real B-roll cue."""
    return bool(_clean_text(shot.get("broll") or ""))


shot_has_broll = shoot_has_broll


def _citation_label(citation: Dict[str, Any]) -> str:
    """Compact citation label; unknown IDs and state media stay visible."""
    if not citation.get("found"):
        return f"{citation.get('id')} (unknown)"
    label = citation.get("id") or "?"
    if citation.get("outlet"):
        label = f"{label} · {citation['outlet']}"
    if citation.get("governance_type") == "state_controlled":
        label += " *"
    return label


CAPTION_SIZE = 48
CAPTION_WIDTH = 1380
CAPTION_LINES = 2


def caption_chunks(text: str) -> List[str]:
    """Split narration into captions of at most two lines, starting a new caption at sentence ends where possible."""
    font = _font(CAPTION_SIZE)
    sentences = [s for s in re.split(r"(?<=[.!?।])\s+", _clean_text(text)) if s]
    chunks: List[str] = []
    for sentence in sentences:
        joined = f"{chunks[-1]} {sentence}" if chunks else ""
        if chunks and len(_wrap_text(joined, font, CAPTION_WIDTH)) <= CAPTION_LINES:
            chunks[-1] = joined
            continue
        lines = _wrap_text(sentence, font, CAPTION_WIDTH)
        chunks += [" ".join(lines[i:i + CAPTION_LINES]) for i in range(0, len(lines), CAPTION_LINES)]
    return ["\n".join(_wrap_text(c, font, CAPTION_WIDTH)) for c in chunks] or [""]


def chunk_times(chunks: List[str], duration: float) -> List[Tuple[float, float]]:
    """Share a line's time between its captions by length, as speech roughly does."""
    weights = [max(len(c), 1) for c in chunks]
    total, start, out = sum(weights), 0.0, []
    for w in weights:
        end = start + duration * w / total
        out.append((round(start, 3), round(end, 3)))
        start = end
    return out


def _cover(path: Path):
    """The image scaled and centre-cropped to fill the frame, or None if it cannot be read."""
    from PIL import Image, ImageOps

    try:
        with Image.open(path, formats=["JPEG", "PNG", "WEBP"]) as raw:
            img = ImageOps.exif_transpose(raw).convert("RGB")
    except Exception:
        return None
    scale = max(WIDTH / img.width, HEIGHT / img.height)
    img = img.resize((math.ceil(img.width * scale), math.ceil(img.height * scale)), Image.Resampling.LANCZOS)
    left, top = (img.width - WIDTH) // 2, (img.height - HEIGHT) // 2
    return img.crop((left, top, left + WIDTH, top + HEIGHT))


def _lines(draw, lines: List[str], x: int, y: int, size: int, fill, *, bold: bool = False, step: int) -> int:
    font = _font(size, bold=bold)
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill, anchor="lt")
        y += step
    return y


def _limited_lines(text: str, size: int, width: int, count: int, *, bold: bool = False) -> List[str]:
    font = _font(size, bold=bold)
    lines = _wrap_text(text, font, width)
    if len(lines) > count:
        lines = lines[:count - 1] + [lines[count - 1] + "…"]
    return [_fit(line, font, width) for line in lines]


def _background(shot: Dict[str, Any], labels: Dict[str, str]):
    """Return the artwork, whether to move it, and whether it already has map graphics."""
    from PIL import Image, ImageDraw

    asset = shot.get("media_asset") or {}
    if asset.get("file_path") and Path(asset["file_path"]).is_file():
        img = _cover(Path(asset["file_path"]))
        if img is not None:
            own_chrome = str(asset.get("source_credit") or "").startswith(MAP_CREDIT)
            return img, not own_chrome, own_chrome
    img = Image.new("RGB", (WIDTH, HEIGHT), GRAPHITE)
    draw = ImageDraw.Draw(img)
    draw.line((MARGIN, 312, WIDTH - MARGIN, 312), fill=(81, 88, 82), width=2)
    draw.text((MARGIN, 358), labels["visual"], font=_font(32, bold=True), fill=ACCENT, anchor="lt")
    cue = _limited_lines(shot.get("broll") or "", 56, 1440, 3)
    _lines(draw, cue, MARGIN, 438, 56, INK, step=79)
    number = f"{int(shot.get('shot_number') or 0):02d}"
    draw.text((WIDTH - MARGIN, 358), number, font=_font(31), fill=MUTED, anchor="rt")
    return img, False, False


def _edge_label(draw, xy: Tuple[int, int], text: str, *, right: bool = False, size: int = 29) -> None:
    font = _font(size, bold=True)
    draw.text(xy, text, font=font, fill=INK, anchor="rt" if right else "lt",
              stroke_width=3, stroke_fill=BLACK)


def _sources_label(shot: Dict[str, Any], labels: Dict[str, str]) -> str:
    names: List[str] = []
    for c in shot.get("citations") or []:
        if not c.get("found"):
            continue
        name = labels["facts"] if c.get("kind") == "claim" else (c.get("outlet") or c.get("id"))
        if c.get("governance_type") == "state_controlled":
            name = f"{name} ({labels['state']})"
        if name not in names:
            names.append(name)
    return ", ".join(names)


def _overlay(shot: Dict[str, Any], caption: str, labels: Dict[str, str], credit: Optional[str] = None, act_label: bool = True):
    """Hold subtitles close to the words and keep labels clear of staged artwork."""
    from PIL import Image, ImageDraw

    layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    if act_label:  # maps already have title, legend and credit in the artwork
        act = labels["act"].format(n=shot.get("act_index") or 1)
        title = (shot.get("act_title") or "").strip()
        if title:
            act = title if re.match(r"(act|अंक)\b", title, re.IGNORECASE) else f"{act} · {title}"
        draw.rectangle((MARGIN, 61, MARGIN + 28, 64), fill=ACCENT)
        _edge_label(draw, (MARGIN + 44, 48), _fit(act, _font(29, True), 745))
        sources = _sources_label(shot, labels)
        if sources:
            _edge_label(draw, (WIDTH - MARGIN, 48), _fit(sources, _font(29, True), 780), right=True)
    if caption:
        font = _font(CAPTION_SIZE)
        lines = caption.split("\n")
        y = HEIGHT - 141 - (len(lines) - 1) * 62
        for line in lines:
            line = _fit(line, font, CAPTION_WIDTH)
            half = math.ceil(font.getlength(line) / 2)
            draw.rounded_rectangle((WIDTH // 2 - half - 24, y - 10, WIDTH // 2 + half + 24, y + 51),
                                   radius=7, fill=(*BLACK, 231))
            draw.text((WIDTH // 2, y), line, font=font, fill=INK, anchor="mt")
            y += 62
    if credit:
        _edge_label(draw, (MARGIN, HEIGHT - 57), _fit(credit, _font(25, True), 1540), size=25)
    return layer


def _opening_art(shots: List[Dict[str, Any]]):
    """Choose staged artwork only from the scenes in this render."""
    for shot in shots:
        asset = shot.get("media_asset") or {}
        path = asset.get("file_path")
        if path and (image := _cover(Path(path))) is not None:
            credit = str(asset.get("source_credit") or "")
            return image, credit
    return None, ""


def _title_card(package: Dict[str, Any], labels: Dict[str, str], art=None, credit: str = ""):
    from PIL import Image, ImageDraw, ImageOps

    img = Image.new("RGB", (WIDTH, HEIGHT), GRAPHITE)
    draw = ImageDraw.Draw(img)
    draw.rectangle((MARGIN, 114, MARGIN + 46, 120), fill=ACCENT)
    draw.text((MARGIN + 67, 103), "Global Pulse Studio", font=_font(32, True), fill=INK, anchor="lt")
    draw.line((MARGIN, 190, WIDTH - MARGIN, 190), fill=(77, 85, 79), width=2)
    title = package.get("title") or "Global Pulse Studio"
    width, size, min_size = (776, 108, 58) if art is not None else (1590, 118, 76)
    while size > min_size and len(_wrap_text(title, _font(size, True), width)) > 3:
        size = max(min_size, size - 7)
    title_lines = _limited_lines(title, size, width, 3, bold=True)
    bottom = _lines(draw, title_lines, MARGIN, 278, size, INK, bold=True, step=int(size * 1.15))
    if package.get("logline"):
        tagline = _limited_lines(package["logline"], 37, width, 2)
        _lines(draw, tagline, MARGIN, bottom + 37, 37, MUTED, step=51)
    if art is not None:
        right, panel_width, panel_height = WIDTH - MARGIN, 848, 590
        left, top = right - panel_width, 258
        draw.rectangle((left - 1, top - 1, right, top + panel_height), fill=(81, 88, 82))
        draw.rectangle((left, top, right - 1, top + panel_height - 1), fill=BLACK)
        if credit.startswith(MAP_CREDIT):
            # Preserve the complete title, legend and places. Cropping a map would change its meaning.
            image = ImageOps.contain(art, (panel_width, panel_height), Image.Resampling.LANCZOS)
        else:
            image = ImageOps.fit(art, (panel_width, panel_height), Image.Resampling.LANCZOS)
        img.paste(image, (left + (panel_width - image.width) // 2, top + (panel_height - image.height) // 2))
        if credit:
            draw.text((left, top + panel_height + 21), _fit(credit, _font(25), panel_width),
                      font=_font(25), fill=MUTED, anchor="lt")
    draw.line((MARGIN, HEIGHT - 133, WIDTH - MARGIN, HEIGHT - 133), fill=(77, 85, 79), width=2)
    draw.text((MARGIN, HEIGHT - 91), labels["draft"], font=_font(28, True), fill=MUTED, anchor="lt")
    draw.text((WIDTH - MARGIN, HEIGHT - 91), date.today().isoformat(), font=_font(26), fill=MUTED, anchor="rt")
    return img


def cited_sources(shots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Every found source the rendered lines cite, in order of first use."""
    seen: Dict[str, Dict[str, Any]] = {}
    for shot in shots:
        for c in shot.get("citations") or []:
            if c.get("found") and c.get("id") not in seen:
                seen[c["id"]] = c
    return list(seen.values())


def _end_card(shots: List[Dict[str, Any]], labels: Dict[str, str]):
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (WIDTH, HEIGHT), PAPER)
    draw = ImageDraw.Draw(img)
    draw.rectangle((MARGIN, 101, MARGIN + 46, 107), fill=PRINT_ACCENT)
    draw.text((MARGIN, 148), labels["sources"], font=_font(86, True), fill=PRINT, anchor="lt")
    sources, shown = cited_sources(shots), SOURCE_ROWS
    if not sources:
        draw.text((MARGIN, 300), labels["none"], font=_font(39), fill=PRINT_MUTED, anchor="lt")
    for index, source in enumerate(sources[:shown], 1):
        y = 286 + (index - 1) * 76
        draw.line((MARGIN, y, WIDTH - MARGIN, y), fill=RULE, width=2)
        draw.text((MARGIN, y + 24), f"{index:02d}", font=_font(25, True), fill=PRINT_ACCENT, anchor="lt")
        if source.get("kind") == "claim":
            line = f"{labels['facts']}: {source.get('text') or source['id']}"
        else:
            name = source.get("outlet") or source["id"]
            if source.get("governance_type") == "state_controlled":
                name += f" ({labels['state']})"
            line = f"{name} · {source['title']}" if source.get("title") else name
        draw.text((MARGIN + 70, y + 23), _fit(line, _font(32), 1620), font=_font(32), fill=PRINT, anchor="lt")
    if len(sources) > shown:
        draw.text((MARGIN, HEIGHT - 116), labels["more"].format(n=len(sources) - shown),
                  font=_font(29), fill=PRINT_MUTED, anchor="lt")
    return img


def wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data)) as wf:
        return wf.getnframes() / float(wf.getframerate())


def _frames(seconds: float) -> int:
    return max(1, math.ceil(seconds * FPS - 1e-6))


def plan_segments(
    package: Dict[str, Any],
    out_dir: Path,
    *,
    beat_audio: Optional[Dict[int, bytes]] = None,
    language: str = "en",
) -> List[Dict[str, Any]]:
    """Draw every image the video needs and return the segments in order, with frame-exact lengths."""
    shots = renderable_shots(package)
    if not shots:
        raise NothingToRender("Nothing to render: every line is blocked on a missing source or the script has no timed lines.")
    labels = LABELS.get(language, LABELS["en"])
    out_dir = Path(out_dir)

    def still(name: str, img) -> Path:
        path = out_dir / name
        img.save(path, format="PNG")
        return path

    art, credit = _opening_art(shots)
    title_card = _title_card(package, labels, art, credit)
    segments = [{"kind": "title", "frames": _frames(TITLE_SECONDS), "background": still("title.png", title_card), "zoom": False, "overlays": [], "captions": []}]
    for shot in shots:
        n = int(shot.get("shot_number") or 0)
        audio = (beat_audio or {}).get(n)
        frames = _frames(wav_seconds(audio) + PAUSE_SECONDS) if audio else _frames(float(shot["duration_seconds"]))
        bg, zoom, own_chrome = _background(shot, labels)
        credit = ((shot.get("media_asset") or {}).get("source_credit") or None) if zoom else None
        chunks = caption_chunks(shot.get("narration") or "")
        # Captions follow the voice, not the pause after it.
        times = chunk_times(chunks, wav_seconds(audio) if audio else frames / FPS)
        overlays = []
        for i, (chunk, (start, end)) in enumerate(zip(chunks, times)):
            overlays.append((still(f"shot-{n:03d}-{i}.png", _overlay(shot, chunk, labels, credit, act_label=not own_chrome)), start, None if i == len(chunks) - 1 else end))
        segments.append({
            "kind": "shot", "shot_number": n, "frames": frames, "audio": audio,
            "background": still(f"shot-{n:03d}.png", bg), "zoom": zoom, "overlays": overlays,
            "captions": [(c, s, e) for c, (s, e) in zip(chunks, times) if c],
        })
    # The sources slate should hold long enough to read, without six seconds of blank space for one source.
    source_seconds = min(END_MAX_SECONDS, END_MIN_SECONDS + 0.46 * max(0, len(cited_sources(shots)) - 1))
    segments.append({"kind": "end", "frames": _frames(source_seconds), "background": still("end.png", _end_card(shots, labels)), "zoom": False, "overlays": [], "captions": []})
    return segments


def _run(cmd: List[str]) -> None:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RenderFailed(str(exc)) from exc
    if proc.returncode != 0:
        raise RenderFailed((proc.stderr or proc.stdout or "").strip()[-1200:] or f"ffmpeg exited with status {proc.returncode}.")


def _encode_segment(ffmpeg: str, seg: Dict[str, Any], out: Path) -> None:
    seconds = seg["frames"] / FPS
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-loop", "1", "-framerate", str(FPS), "-i", str(seg["background"])]
    for path, _, _ in seg["overlays"]:
        # One frame, read once: overlay repeats an input's last frame, so looping would only re-decode the PNG.
        cmd += ["-i", str(path)]
    graph = (
        f"[0]scale=w='trunc({WIDTH}*(1+{ZOOM}*t/{seconds:.3f})/2)*2':h=-2:eval=frame,crop={WIDTH}:{HEIGHT}[b0]"
        if seg["zoom"] else "[0]null[b0]"
    )
    for i, (_, start, end) in enumerate(seg["overlays"]):
        when = f"gte(t,{start:.3f})" + (f"*lt(t,{end:.3f})" if end is not None else "")
        graph += f";[b{i}][{i + 1}]overlay=enable='{when}'[b{i + 1}]"
    fade = f"fade=t=in:st=0:d={TITLE_FADE_SECONDS}:color=0x181b1a," if seg["kind"] == "title" else ""
    graph += f";[b{len(seg['overlays'])}]{fade}format=yuv420p[v]"
    cmd += [
        "-filter_complex", graph, "-map", "[v]", "-frames:v", str(seg["frames"]), "-r", str(FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", str(out),
    ]
    _run(cmd)


def narration_track(segments: List[Dict[str, Any]]) -> bytes:
    """One mono WAV the length of the video: each line's voice, padded with silence to its segment."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        for seg in segments:
            want = seg["frames"] * SAMPLE_RATE // FPS
            pcm = b""
            if seg.get("audio"):
                with wave.open(io.BytesIO(seg["audio"])) as wf:
                    if (wf.getnchannels(), wf.getsampwidth(), wf.getframerate()) != (1, 2, SAMPLE_RATE):
                        raise RenderFailed("Narration audio is not 24 kHz mono 16-bit, so it cannot be joined.")
                    pcm = wf.readframes(want)
            out.writeframes(pcm + b"\x00\x00" * (want - len(pcm) // 2))
    return buf.getvalue()


def _clock(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def subtitles(segments: List[Dict[str, Any]]) -> str:
    """SRT matching the burned-in captions, for players and editors that want a separate track."""
    out, cursor, n = [], 0.0, 0
    for seg in segments:
        for text, start, end in seg["captions"]:
            n += 1
            out.append(f"{n}\n{_clock(cursor + start)} --> {_clock(cursor + end)}\n{text}\n")
        cursor += seg["frames"] / FPS
    return "\n".join(out)


def render_animatic(
    package: Dict[str, Any],
    *,
    beat_audio: Optional[Dict[int, bytes]] = None,
    language: str = "en",
) -> Dict[str, Any]:
    """Assemble the rough cut. ``beat_audio`` maps shot numbers to narration WAVs; without it the video is silent."""
    status = toolchain_status()
    if not status["available"]:
        raise RenderUnavailable(status["missing"])
    shots = renderable_shots(package)
    if not shots:
        raise NothingToRender("Nothing to render: every line is blocked on a missing source or the script has no timed lines.")
    texts = [package.get("title") or "", package.get("logline") or ""] + [s.get("narration") or "" for s in shots]
    if any(has_devanagari(t) for t in texts) and not status["hindi_text"]:
        raise RenderUnavailable(["FriBiDi (needed to draw Hindi text)"])

    with tempfile.TemporaryDirectory(prefix="gps-render-") as tmp:
        tmp_dir = Path(tmp)
        segments = plan_segments(package, tmp_dir, beat_audio=beat_audio, language=language)
        listing = []
        for i, seg in enumerate(segments):
            path = tmp_dir / f"seg-{i:03d}.mp4"
            _encode_segment(status["ffmpeg"], seg, path)
            listing.append("file '" + str(path).replace("'", "'\\''") + "'")
        (tmp_dir / "segments.txt").write_text("\n".join(listing) + "\n", encoding="utf-8")
        (tmp_dir / "narration.wav").write_bytes(narration_track(segments))
        (tmp_dir / "captions.srt").write_text(subtitles(segments), encoding="utf-8")
        total = sum(seg["frames"] for seg in segments) / FPS

        out = tmp_dir / "rough-cut.mp4"
        _run([
            status["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(tmp_dir / "segments.txt"),
            "-i", str(tmp_dir / "narration.wav"), "-i", str(tmp_dir / "captions.srt"),
            "-map", "0:v", "-map", "1:a", "-map", "2:s",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-c:s", "mov_text",
            "-metadata:s:s:0", f"language={'hin' if language == 'hi' else 'eng'}",
            "-t", f"{total:.3f}", "-movflags", "+faststart", str(out),
        ])
        video = out.read_bytes()

    return {
        "video": video,
        "duration_seconds": round(total, 3),
        "duration_timecode": format_runtime(total),
        "shots": len(shots),
        "narration_mode": "tts" if beat_audio else "silent",
        "width": WIDTH,
        "height": HEIGHT,
        "fps": FPS,
    }
