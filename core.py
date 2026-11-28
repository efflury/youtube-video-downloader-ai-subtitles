"""VideoDock: platform-independent URL, metadata, and clipping helpers."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit


@dataclass(frozen=True)
class VideoEntry:
    title: str
    url: str
    video_id: str
    duration: int | None = None
    thumbnail: str = ""
    channel: str = ""


@dataclass(frozen=True)
class DownloadJob:
    video: VideoEntry
    start: float | None = None
    end: float | None = None


QUALITIES = ("En iyi", "2160p", "1440p", "1080p", "720p", "480p", "360p", "Sadece ses (MP3)")

# Reading a browser session is an explicit, opt-in operation. No password or
# cookie contents are stored in the application's settings or project folder.
BROWSER_OPTIONS = ("Kapalı", "Chrome", "Edge", "Firefox", "Brave")


def strip_terminal_codes(value: str) -> str:
    """Remove ANSI SGR controls meant for command terminals from UI text."""
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", str(value)).strip()


def browser_cookie_options(browser: str) -> dict[str, tuple[str | None, ...]]:
    """Return yt-dlp parameters for the selected local browser, or none.

    yt-dlp accesses the browser's own cookie store when an extraction runs.
    The app never exports it to cookies.txt or logs session values.
    """
    if browser == "Kapalı" or not browser:
        return {}
    if browser not in BROWSER_OPTIONS:
        raise ValueError("Desteklenmeyen tarayıcı seçeneği")
    return {"cookiesfrombrowser": (browser.lower(), None, None, None)}



def valid_youtube_url(url: str) -> bool:
    """Accept videos and playlists only from recognizable YouTube hosts."""
    try:
        parsed = urlsplit(url.strip())
        host = (parsed.hostname or "").lower()
        return parsed.scheme in ("https", "http") and (
            host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com")
        ) and bool(parsed.path or parsed.query)
    except ValueError:
        return False


def normalize_input_url(url: str) -> str:
    """Convert YouTube /live/<id> links to canonical /watch?v=<id> links.

    Preserve playlist context when a list parameter is present, and do not
    change unrelated YouTube URLs or guess IDs for non-video paths.
    """
    original = url.strip()
    if not valid_youtube_url(original):
        return original
    parsed = urlsplit(original)
    host = (parsed.hostname or "").lower()
    if host not in ("youtube.com", "www.youtube.com", "m.youtube.com"):
        return original
    path = parsed.path.rstrip("/")
    match = re.fullmatch(r"/live/([A-Za-z0-9_-]{11})", path)
    if match:
        video_id = match.group(1)
        # Share link tracking parameters (`si`, `feature`, etc.) are not needed
        # to retrieve a single public video.
        playlist_id = parse_qs(parsed.query).get("list", [""])[0]
        if playlist_id:
            return f"https://www.youtube.com/watch?v={video_id}&list={playlist_id}"
        return f"https://www.youtube.com/watch?v={video_id}"
    return original


def is_playlist_input(url: str) -> bool:
    """Keep partial-error tolerance only for real playlist requests."""
    parsed = urlsplit(url.strip())
    return parsed.path.rstrip("/") == "/playlist" or bool(parse_qs(parsed.query).get("list", [""])[0])


def youtube_video_url(entry: dict[str, Any]) -> tuple[str, str] | None:
    candidate = str(entry.get("webpage_url") or entry.get("url") or "")
    entry_id = str(entry.get("id") or "")
    if valid_youtube_url(candidate):
        parts = urlsplit(candidate)
        query_id = parse_qs(parts.query).get("v", [""])[0]
        video_id = entry_id or query_id or (parts.path.strip("/") if parts.hostname == "youtu.be" else "")
        return candidate, video_id
    if re.fullmatch(r"[a-zA-Z0-9_-]{11}", entry_id):
        return f"https://www.youtube.com/watch?v={entry_id}", entry_id
    if re.fullmatch(r"[a-zA-Z0-9_-]{11}", candidate):
        return f"https://www.youtube.com/watch?v={candidate}", candidate
    return None


def normalize_videos(info: dict[str, Any]) -> list[VideoEntry]:
    """Transform both a flat playlist and a standalone video into visible rows."""
    if not info:
        return []
    raw_entries = info.get("entries")
    entries = [info] if raw_entries is None else list(raw_entries)
    videos: list[VideoEntry] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        match = youtube_video_url(entry)
        if match is None:
            continue
        url, video_id = match
        duration_raw = entry.get("duration")
        try:
            duration = int(float(duration_raw)) if duration_raw is not None else None
            if duration is not None and duration < 0:
                duration = None
        except (TypeError, ValueError, OverflowError):
            duration = None
        thumbnails = entry.get("thumbnails") or []
        thumbnail = entry.get("thumbnail") or ""
        if not thumbnail and thumbnails:
            thumbnail = next((t.get("url", "") for t in reversed(thumbnails) if isinstance(t, dict) and t.get("url")), "")
        if not thumbnail and re.fullmatch(r"[a-zA-Z0-9_-]{11}", video_id):
            thumbnail = f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg"
        videos.append(VideoEntry(
            title=str(entry.get("title") or f"Video {video_id}"),
            url=url,
            video_id=video_id,
            duration=duration,
            thumbnail=thumbnail,
            channel=str(entry.get("channel") or entry.get("uploader") or ""),
        ))
    return videos


def parse_time(text: str) -> int | None:
    """Parse seconds, MM:SS, or HH:MM:SS. Empty means no clipping."""
    text = text.strip()
    if not text:
        return None
    chunks = text.split(":")
    if not 1 <= len(chunks) <= 3 or any(not c.isdigit() for c in chunks):
        raise ValueError("Zamanı 90, 01:30 veya 00:01:30 biçiminde yaz.")
    nums = [int(c) for c in chunks]
    if len(nums) == 1:
        return nums[0]
    if len(nums) == 2:
        if nums[1] > 59:
            raise ValueError("Saniye değeri 00–59 arasında olmalı.")
        return nums[0] * 60 + nums[1]
    if nums[1] > 59 or nums[2] > 59:
        raise ValueError("Dakika ve saniye değerleri 00–59 arasında olmalı.")
    return nums[0] * 3600 + nums[1] * 60 + nums[2]


def clip_range(start: str, end: str, duration: int | None) -> tuple[int | None, int | None]:
    a, b = parse_time(start), parse_time(end)
    if a is None and b is None:
        return None, None
    if a is None or b is None:
        raise ValueError("Kesit için hem başlangıç hem bitiş süresini doldur.")
    if a >= b:
        raise ValueError("Bitiş süresi başlangıçtan büyük olmalı.")
    if duration is not None and b > duration + 1:
        raise ValueError(f"Kesit videonun süresini aşıyor ({format_duration(duration)}).")
    return a, b


def format_duration(seconds: int | None) -> str:
    if seconds is None:
        return "—"
    seconds = max(0, int(seconds))
    hours, rem = divmod(seconds, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hours:02}:{mins:02}:{secs:02}" if hours else f"{mins:02}:{secs:02}"


def format_selector(quality: str) -> str:
    if quality == "Sadece ses (MP3)":
        return "bestaudio/best"
    if quality == "En iyi":
        return "bv[ext=mp4]+ba[ext=m4a]/bv+ba/b"
    match = re.fullmatch(r"(\d+)p", quality)
    if not match:
        raise ValueError("Bilinmeyen kalite seçeneği")
    height = int(match.group(1))
    # Prefer universally playable MP4+M4A, then a compatible progressive MP4,
    # then the best alternative without exceeding the requested resolution.
    return (
        f"bv[height<={height}][ext=mp4]+ba[ext=m4a]/"
        f"b[height<={height}][ext=mp4]/"
        f"bv[height<={height}]+ba/b[height<={height}]"
    )


def percent_from_hook(info: dict[str, Any]) -> int:
    total = info.get("total_bytes") or info.get("total_bytes_estimate")
    downloaded = info.get("downloaded_bytes")
    if not total or downloaded is None:
        return 0
    return max(0, min(99, int(100 * downloaded / total)))


def is_checked_state(value: Any) -> bool:
    """Handle both int(2) model data and Qt.CheckState.Checked enum values.

    Qt model.data(CheckStateRole) returns an integer on many PySide6 builds,
    while QTableWidgetItem.checkState() returns an enum. Comparing those two
    representations directly can cause checked boxes to LOOK empty and stop
    toggling on Windows; normalize to the standard Qt check-state number.
    """
    return getattr(value, "value", value) == 2


def format_transfer_speed(bytes_per_second: Any) -> str:
    """Format yt-dlp's numeric download speed without terminal ANSI control codes.

    yt-dlp also exposes `_speed_str`, but that display string can contain
    terminal color escape sequences. Never pass it through to Qt labels.
    """
    try:
        speed = float(bytes_per_second)
    except (TypeError, ValueError, OverflowError):
        return ""
    if not math.isfinite(speed) or speed < 0:
        return ""
    units = ("B/sn", "KiB/sn", "MiB/sn", "GiB/sn", "TiB/sn")
    unit_idx = 0
    while speed >= 1024 and unit_idx < len(units) - 1:
        speed /= 1024
        unit_idx += 1
    return f"{speed:.1f} {units[unit_idx]}"


def format_eta(seconds: Any) -> str:
    """Format remaining time for the current video, if yt-dlp knows it."""
    try:
        eta = float(seconds)
    except (TypeError, ValueError, OverflowError):
        return ""
    if not math.isfinite(eta) or eta < 0:
        return ""
    return format_duration(math.ceil(eta))


def format_progress_text(index: int, total: int, percent: int, details: dict[str, Any]) -> str:
    """Generate stable, uncolored UI text from structured progress fields."""
    parts = [f"{index + 1}/{total}", f"%{percent}"]
    speed = format_transfer_speed(details.get("speed"))
    if speed:
        parts.append(f"Hız: {speed}")
    eta = format_eta(details.get("eta"))
    if eta:
        parts.append(f"Kalan: {eta} (bu video)")
    return " • ".join(parts)


def timeline_x_to_seconds(x: float, left: float, right: float, duration: int) -> int:
    """Convert a cursor x-coordinate to a time, clamped inside a timeline.

    Pixel mapping remains well-defined for unknown-length videos and very
    narrow widgets; no division by zero occurs.
    """
    if duration <= 0 or right <= left:
        return 0
    try:
        fraction = (float(x) - float(left)) / (float(right) - float(left))
    except (TypeError, ValueError, OverflowError, ZeroDivisionError):
        return 0
    if not math.isfinite(fraction):
        return 0
    return max(0, min(duration, round(fraction * duration)))


def youtube_embed_html(video_id: str) -> str:
    """Embed a validated YouTube ID through the documented iframe API."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise ValueError("Geçersiz YouTube video kimliği")
    safe_id = json.dumps(video_id)
    return """<!doctype html><html lang='tr'><head>
<meta charset='utf-8'><meta name='referrer' content='strict-origin-when-cross-origin'>
<style>html,body,#player{margin:0;width:100%;height:100%;overflow:hidden;background:#10131b}</style>
</head><body><div id='player'></div>
<script>
let player = null, ready = false, playerError = 0;
function onYouTubeIframeAPIReady() {
  player = new YT.Player('player', {
    width: '100%', height: '100%', videoId: VIDEO_ID,
    playerVars: {playsinline: 1, rel: 0, origin: 'https://www.youtube.com'},
    events: {
      onReady: function() { ready = true; },
      onError: function(event) { playerError = event.data || -1; }
    }
  });
}
window.videoDock = {
  state: function() {
    try { return {ready:ready, t:ready?player.getCurrentTime():0,
      duration:ready?player.getDuration():0, error:playerError}; }
    catch(e) {return {ready:false,t:0,duration:0,error:playerError};}
  },
  seek: function(seconds) { if(ready) player.seekTo(seconds,true); },
  play: function(seconds) {
    if(ready) {player.seekTo(seconds,true); player.playVideo();}
  },
  pause: function() {if(ready) player.pauseVideo();}
};
</script><script src='https://www.youtube.com/iframe_api'></script>
</body></html>""".replace("VIDEO_ID", safe_id)



def preview_sample_range(position: int, duration: int | None, limit: int = 30,
                         clip_end: int | None = None) -> tuple[int, int]:
    """Return a bounded sample near the requested global video position."""
    start = max(0, int(position))
    if duration is not None:
        start = min(start, max(0, int(duration) - 1))
    end = start + max(1, int(limit))
    if duration is not None:
        end = min(end, int(duration))
    if clip_end is not None:
        end = min(end, int(clip_end))
    return start, max(start, end)
