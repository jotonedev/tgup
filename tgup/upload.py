import argparse
import asyncio
import logging
from pathlib import Path

from telethon import TelegramClient
from telethon.hints import EntityLike

from tgup.client import TgupClient
from tgup.progress_bar import DownloadProgressBar, ProgressPositionPool
from tgup.utils import list_files, setup_logging
from tgup.video import extract_thumbnail, is_video_mp4, is_video_type

__all__ = ["DEFAULT_MAX_CONCURRENT_UPLOADS", "main", "run", "upload_file"]


log = logging.getLogger(__name__)

DEFAULT_MAX_CONCURRENT_UPLOADS = 4


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid positive int value: {value!r}") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {parsed}")
    return parsed


def _resolve_concurrency(client: TelegramClient, max_concurrent_uploads: int | None) -> int:
    if max_concurrent_uploads is not None:
        if max_concurrent_uploads < 1:
            raise ValueError("max_concurrent_uploads must be at least 1")
        return max_concurrent_uploads
    parallel_blocks = getattr(client, "parallel_upload_blocks", None)
    if isinstance(parallel_blocks, int) and parallel_blocks > 0:
        return min(DEFAULT_MAX_CONCURRENT_UPLOADS, parallel_blocks)
    return DEFAULT_MAX_CONCURRENT_UPLOADS


async def upload_file(
    file_path: Path,
    client: TelegramClient,
    to_chat: EntityLike,
    no_thumbnail: bool = False,
    thumbnail: bytes | None = None,
    position_pool: ProgressPositionPool | None = None,
):
    # Parse thumbnail options
    if is_video_type(file_path):
        if not no_thumbnail and thumbnail is None:
            try:
                thumbnail = await extract_thumbnail(file_path)
            except FileNotFoundError:
                log.warning("ffmpeg not found. Skipping thumbnail extraction.")
                thumbnail = None
        elif no_thumbnail:
            thumbnail = None
    else:
        thumbnail = None

    log.info(f"Uploading {file_path}")

    # Get file size
    file_size = file_path.stat().st_size

    position: int | None = None
    pg: DownloadProgressBar | None = None
    try:
        pg_kwargs: dict = {
            "unit": "B",
            "unit_scale": True,
            "desc": file_path.name[:32],
            "dynamic_ncols": True,
            "smoothing": 0.2,
            "mininterval": 0.5,
            "miniters": 1,
        }
        if position_pool is not None:
            position = await position_pool.acquire()
            pg_kwargs["position"] = position

        # Create a progress bar
        pg = DownloadProgressBar(**pg_kwargs)

        # Upload the file
        await client.send_file(
            to_chat,
            str(file_path),
            caption=file_path.stem,
            thumb=thumbnail,
            supports_streaming=is_video_mp4(file_path),
            progress_callback=pg.update_to,
            file_size=file_size,
        )
    finally:
        # Stop progress bar and release position slot
        if pg is not None:
            pg.close()
        if position_pool is not None and position is not None:
            position_pool.release(position)

    log.info(f"Uploaded {file_path}")


async def run(
    nodes: list[Path],
    recursively: bool,
    no_thumbnail: bool,
    thumbnail_file: Path | None,
    to: str = "me",
    max_concurrent_uploads: int | None = None,
):
    # Set-up client
    client = TgupClient()

    # Start client and login if necessary
    await client.login_interactive()

    # Parse thumbnail
    if no_thumbnail:
        thumbnail = None
    else:
        if isinstance(thumbnail_file, Path):
            thumbnail = await asyncio.to_thread(thumbnail_file.read_bytes)
        else:
            thumbnail = None

    # Get the recipient chat
    try:
        entity = int(to)
    except ValueError:
        entity = to

    try:
        to_chat = await client.get_input_entity(entity)
    except ValueError:
        log.error(f"Cannot find entity: {to}")
        return

    # Collect files to upload
    all_files: list[Path] = []
    for node in nodes:
        all_files.extend(list_files(node, recursively=recursively))

    concurrency = _resolve_concurrency(client, max_concurrent_uploads)

    # Sequential mode (or single file)
    if concurrency == 1 or len(all_files) <= 1:
        for file in all_files:
            try:
                await upload_file(
                    file,
                    client,
                    to_chat,
                    thumbnail=thumbnail,
                    no_thumbnail=no_thumbnail,
                )
            except ValueError as e:
                log.error(str(e))
                continue
        return

    # Bounded concurrent uploads sharing the client's upload slot limiter
    semaphore = asyncio.Semaphore(concurrency)
    position_pool = ProgressPositionPool(concurrency)

    async def _upload_one(file: Path) -> None:
        async with semaphore:
            try:
                await upload_file(
                    file,
                    client,
                    to_chat,
                    thumbnail=thumbnail,
                    no_thumbnail=no_thumbnail,
                    position_pool=position_pool,
                )
            except ValueError as e:
                log.error(str(e))

    tasks = [asyncio.create_task(_upload_one(file)) for file in all_files]
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="*", help="Files to upload")
    parser.add_argument(
        "--recursively",
        action="store_true",
        help="Recursively list files",
        default=False,
    )
    parser.add_argument(
        "--to",
        help="Recipient (user username, channel username, chat id, ...). By default, files are sent to your personal chat.",
        default="me",
    )
    parser.add_argument(
        "--concurrency",
        "--max-concurrent",
        dest="concurrency",
        type=_positive_int,
        default=None,
        help=(
            "Maximum number of files to upload concurrently "
            "(default: up to 4, capped by parallel upload blocks). "
            "Values greater than 1 do not guarantee destination chat message order; "
            "set to 1 for strict sequential uploads."
        ),
    )

    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--no-thumbnail",
        action="store_true",
        default=False,
        help="Disable thumbnail generation. Telegram may generate one for some known formats.",
    )
    group.add_argument(
        "--thumbnail-file",
        default=None,
        type=Path,
        help="Path to the preview file to use for the uploaded file.",
    )

    parser.add_argument("--debug", action="store_true", help="Enable debug logging")

    args = parser.parse_args()

    # Setup logging level
    if args.debug:
        level = logging.DEBUG
    else:
        level = logging.WARNING
    setup_logging(level)

    run_kwargs = {}
    if args.concurrency is not None:
        run_kwargs["max_concurrent_uploads"] = args.concurrency

    try:
        asyncio.run(
            run(
                args.files,
                args.recursively,
                args.no_thumbnail,
                args.thumbnail_file,
                args.to,
                **run_kwargs,
            )
        )
    except KeyboardInterrupt:
        log.info("Interrupted. Exiting.")


if __name__ == "__main__":
    main()
