from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from ffmpeg import FFmpegError

from tgup.video import extract_thumbnail, get_mime_type, is_video_mp4, is_video_type


@pytest.mark.parametrize(
    "filename,expected_mime_prefix",
    [
        ("video.mp4", "video/mp4"),
        ("video.webm", "video/webm"),
        ("photo.jpg", "image/jpeg"),
        ("photo.jpeg", "image/jpeg"),
        ("photo.png", "image/png"),
        ("document.txt", "text/plain"),
        ("archive.zip", "application/"),
        ("no_extension", ""),
        ("unknown.xyz123", ""),
    ],
)
def test_get_mime_type_various_extensions(filename, expected_mime_prefix):
    path = Path(filename)
    mime = get_mime_type(path)
    assert mime.startswith(expected_mime_prefix)


@pytest.mark.parametrize(
    "filename,expected_is_video",
    [
        ("sample.mp4", True),
        ("sample.mkv", True),
        ("sample.avi", True),
        ("sample.mov", True),
        ("sample.webm", True),
        ("sample.txt", False),
        ("sample.zip", False),
        ("sample.pdf", False),
        ("sample.jpg", False),
        ("sample", False),
    ],
)
def test_is_video_type(filename, expected_is_video):
    assert is_video_type(Path(filename)) is expected_is_video


@pytest.mark.parametrize(
    "filename,expected_is_mp4",
    [
        ("sample.mp4", True),
        ("sample.MP4", True),
        ("sample.txt", False),
    ],
)
def test_is_video_mp4(filename, expected_is_mp4):
    assert is_video_mp4(Path(filename)) is expected_is_mp4


@pytest.mark.asyncio
async def test_extract_thumbnail_not_found(tmp_path):
    missing_file = tmp_path / "not_found.mp4"
    with pytest.raises(FileNotFoundError, match="does not exist"):
        await extract_thumbnail(missing_file)


@pytest.mark.parametrize(
    "execute_return,execute_error,expected_result",
    [
        (b"first_frame_bytes", None, b"first_frame_bytes"),
        (b"", None, None),
        (None, FFmpegError("corrupt video", ["ffmpeg"]), None),
    ],
)
@pytest.mark.asyncio
async def test_extract_thumbnail_scenarios(
    tmp_path, execute_return, execute_error, expected_result
):
    video_path = tmp_path / "test.mp4"
    video_path.write_bytes(b"dummy_video_content")

    mock_instance = MagicMock()
    mock_instance.input.return_value = mock_instance
    mock_instance.output.return_value = mock_instance
    if execute_error is not None:
        mock_instance.execute = AsyncMock(side_effect=execute_error)
    else:
        mock_instance.execute = AsyncMock(return_value=execute_return)

    with patch("tgup.video.FFmpeg", return_value=mock_instance) as mock_ffmpeg_cls:
        result = await extract_thumbnail(video_path)

    assert result == expected_result
    mock_ffmpeg_cls.assert_called_once_with()
    mock_instance.input.assert_called_once_with(video_path)
    mock_instance.output.assert_called_once_with(
        "pipe:1", map="0:v:0", f="image2pipe", vcodec="mjpeg", vframes=1
    )
    mock_instance.execute.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_extract_thumbnail_raises_when_ffmpeg_missing(tmp_path):
    video_path = tmp_path / "test.mp4"
    video_path.write_bytes(b"dummy_video_content")

    mock_instance = MagicMock()
    mock_instance.input.return_value = mock_instance
    mock_instance.output.return_value = mock_instance
    mock_instance.execute = AsyncMock(side_effect=FileNotFoundError("ffmpeg not found"))

    with (
        patch("tgup.video.FFmpeg", return_value=mock_instance) as mock_ffmpeg_cls,
        pytest.raises(FileNotFoundError, match="ffmpeg not found"),
    ):
        await extract_thumbnail(video_path)

    mock_ffmpeg_cls.assert_called_once_with()
    mock_instance.output.assert_called_once_with(
        "pipe:1", map="0:v:0", f="image2pipe", vcodec="mjpeg", vframes=1
    )


@pytest.mark.asyncio
async def test_extract_thumbnail_logs_ffmpeg_error_details(tmp_path, caplog):
    video_path = tmp_path / "test.mp4"
    video_path.write_bytes(b"dummy_video_content")

    mock_instance = MagicMock()
    mock_instance.input.return_value = mock_instance
    mock_instance.output.return_value = mock_instance
    mock_instance.execute = AsyncMock(
        side_effect=FFmpegError("corrupt video", ["ffmpeg", "-map", "0:v:0"])
    )

    with (
        caplog.at_level("DEBUG", logger="tgup.video"),
        patch("tgup.video.FFmpeg", return_value=mock_instance) as mock_ffmpeg_cls,
    ):
        result = await extract_thumbnail(video_path)

    assert result is None
    mock_ffmpeg_cls.assert_called_once_with()
    assert "FFMPEG error: corrupt video" in caplog.text
    assert "Arguments to execute ffmpeg: ffmpeg -map 0:v:0" in caplog.text
