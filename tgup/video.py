import logging
import mimetypes
import sys
from functools import lru_cache
from pathlib import Path

from ffmpeg import FFmpegError
from ffmpeg.asyncio import FFmpeg

__all__ = ["extract_thumbnail", "is_video_mp4", "is_video_type"]

log = logging.getLogger(__name__)


@lru_cache
def get_mime_type(file_path: Path) -> str:
    if sys.version_info >= (3, 13):
        return mimetypes.guess_file_type(file_path)[0] or ""

    return mimetypes.guess_type(file_path)[0] or ""


def is_video_type(file_path: Path) -> bool:
    """
    Check if the file is a video.

    Args:
        file_path: Path to the file.

    Returns:
        True if the file is a video, False otherwise.
    """
    # Get the mime type based on the file extension
    mime_type = get_mime_type(file_path.resolve())

    # Check if mime_type is not None and starts with 'video/'
    return mime_type is not None and mime_type.startswith("video/")


def is_video_mp4(file_path: Path) -> bool:
    """
    Check if the file is a mp4 video.

    Args:
        file_path: Path to the file.

    Returns:
        True if the file is a mp4 video, False otherwise.
    """
    # Get the mime type based on the file extension
    mime_type = get_mime_type(file_path)

    # Check if it's specifically video/mp4
    return mime_type == "video/mp4"


def _log_ffmpeg_error(error: FFmpegError) -> None:
    log.debug(f"FFMPEG error: {error.message}")
    log.debug(f"Arguments to execute ffmpeg: {' '.join(error.arguments)}")


async def extract_thumbnail(video_path: Path) -> bytes | None:
    """
    Extract the first video frame from the video file as JPEG bytes.

    Args:
        video_path: Path to the video file.

    Returns:
        The thumbnail encoded in JPEG format, or None if extraction fails or produces no output.
    """
    # Check if the video file exists
    if not video_path.exists():
        raise FileNotFoundError(f"Video file {video_path} does not exist.")

    ffmpeg = (
        FFmpeg()
        .input(video_path)
        .output("pipe:1", map="0:v:0", f="image2pipe", vcodec="mjpeg", vframes=1)
    )

    try:
        log.debug(f"Extracting thumbnail from {video_path}")
        thumbnail = await ffmpeg.execute()
    except FFmpegError as e:
        log.exception(f"Unable to create thumbnail from {video_path}", exc_info=e, stack_info=True)
        _log_ffmpeg_error(e)
        return None

    if not thumbnail:
        log.warning(f"FFmpeg produced empty thumbnail output for {video_path}")
        return None

    return thumbnail
