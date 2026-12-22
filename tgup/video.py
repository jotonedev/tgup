import logging
import mimetypes
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any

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


async def _run_ffmpeg_thumbnail(video_path: Path, output_path: Path, **output_options: Any) -> None:
    ffmpeg = (
        FFmpeg().option("y").input(video_path).output(output_path, codec="mjpeg", **output_options)
    )
    await ffmpeg.execute()


async def extract_thumbnail(video_path: Path) -> bytes | None:
    """
    Extract the thumbnail from the video file.
    If it does not exist, create it from the first frame of the video.

    Args:
        video_path: Path to the video file.

    Returns:
        The thumbnail encoded in jpeg format.
    """
    # Check if the video file exists
    if not video_path.exists():
        raise FileNotFoundError(f"Video file {video_path} does not exist.")

    # Create tempfile
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as temp_file:
        temp_file_path = Path(temp_file.name)

    try:
        # Check if the `attached_pic` exists
        try:
            log.debug(f"Extracting thumbnail from {video_path}")
            await _run_ffmpeg_thumbnail(video_path, temp_file_path, map="disp:attached_pic")
        except FFmpegError as e:
            log.warning("Video does not contain an attached picture (thumbnail), generating one.")
            _log_ffmpeg_error(e)
        else:
            log.info(f"Extracted thumbnail from {video_path}")
            return temp_file_path.read_bytes()

        # Create a thumbnail from the first frame of the video
        try:
            log.debug(f"Creating thumbnail from {video_path}")
            await _run_ffmpeg_thumbnail(video_path, temp_file_path, map="0:v:0", vframes=1)
        except FFmpegError as e:
            log.exception(
                f"Unable to create thumbnail from {video_path}", exc_info=e, stack_info=True
            )
            _log_ffmpeg_error(e)
            return None

        return temp_file_path.read_bytes()
    finally:
        temp_file_path.unlink(missing_ok=True)
