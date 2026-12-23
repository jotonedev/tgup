import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tgup.progress_bar import ProgressPositionPool
from tgup.telegram_upload_client import TelegramUploadClient
from tgup.upload import main, run, upload_file


@pytest.mark.parametrize(
    "file_name,is_video,is_mp4,no_thumbnail,thumb_input,extract_return,extract_raises,expected_thumb,expected_streaming",
    [
        # MP4 video without thumbnail input -> extracts thumbnail
        ("video.mp4", True, True, False, None, b"extracted_thumb", None, b"extracted_thumb", True),
        # MP4 video with no_thumbnail flag -> None
        ("video.mp4", True, True, True, None, b"extracted_thumb", None, None, True),
        # MP4 video with custom thumbnail provided -> uses custom
        ("video.mp4", True, True, False, b"custom_thumb", None, None, b"custom_thumb", True),
        # MKV video without thumbnail -> extracts thumbnail, supports_streaming is False
        (
            "video.mkv",
            True,
            False,
            False,
            None,
            b"extracted_thumb",
            None,
            b"extracted_thumb",
            False,
        ),
        # Video when ffmpeg is missing (FileNotFoundError) -> thumbnail is None
        (
            "video.mp4",
            True,
            True,
            False,
            None,
            None,
            FileNotFoundError("ffmpeg missing"),
            None,
            True,
        ),
        # Non-video file -> thumbnail is None, supports_streaming is False
        ("doc.pdf", False, False, False, None, None, None, None, False),
        # Non-video file even if thumb passed -> thumbnail is None
        ("doc.pdf", False, False, False, b"thumb", None, None, None, False),
    ],
)
@pytest.mark.asyncio
async def test_upload_file(
    tmp_path,
    file_name,
    is_video,
    is_mp4,
    no_thumbnail,
    thumb_input,
    extract_return,
    extract_raises,
    expected_thumb,
    expected_streaming,
):
    test_file = tmp_path / file_name
    test_file.write_bytes(b"dummy_content_bytes")

    client = MagicMock()
    client.send_file = AsyncMock()

    to_chat = "test_chat"

    with (
        patch("tgup.upload.is_video_type", return_value=is_video),
        patch("tgup.upload.is_video_mp4", return_value=is_mp4),
        patch("tgup.upload.extract_thumbnail") as mock_extract,
        patch("tgup.upload.DownloadProgressBar") as mock_pg_cls,
    ):
        mock_pg = MagicMock()
        mock_pg_cls.return_value = mock_pg

        if extract_raises:
            mock_extract.side_effect = extract_raises
        else:
            mock_extract.return_value = extract_return

        await upload_file(
            file_path=test_file,
            client=client,
            to_chat=to_chat,
            no_thumbnail=no_thumbnail,
            thumbnail=thumb_input,
        )

        client.send_file.assert_called_once_with(
            to_chat,
            str(test_file),
            caption=test_file.stem,
            thumb=expected_thumb,
            supports_streaming=expected_streaming,
            progress_callback=mock_pg.update_to,
            file_size=len(b"dummy_content_bytes"),
        )
        mock_pg_cls.assert_called_once_with(
            unit="B",
            unit_scale=True,
            desc=test_file.name[:32],
            dynamic_ncols=True,
            smoothing=0.2,
            mininterval=0.5,
            miniters=1,
        )
        mock_pg.close.assert_called_once()


@pytest.mark.parametrize(
    "filename,expected_desc",
    [
        ("short.mp4", "short.mp4"),
        ("a" * 32, "a" * 32),
        ("a" * 50 + ".txt", ("a" * 50 + ".txt")[:32]),
    ],
)
@pytest.mark.asyncio
async def test_upload_file_desc_truncation(tmp_path, filename, expected_desc):
    test_file = tmp_path / filename
    test_file.write_text("dummy")

    client = MagicMock()
    client.send_file = AsyncMock()

    with patch("tgup.upload.DownloadProgressBar") as mock_pg_cls:
        mock_pg = MagicMock()
        mock_pg_cls.return_value = mock_pg

        await upload_file(test_file, client, "me")

        mock_pg_cls.assert_called_once()
        _, kwargs = mock_pg_cls.call_args
        assert kwargs["desc"] == expected_desc
        assert len(kwargs["desc"]) <= 32


@pytest.mark.parametrize(
    "to_arg,expected_entity",
    [
        ("me", "me"),
        ("@mychannel", "@mychannel"),
        ("123456789", 123456789),
        ("-1001234567890", -1001234567890),
    ],
)
@pytest.mark.parametrize("recursively", [False, True])
@pytest.mark.asyncio
async def test_run_success(tmp_path, to_arg, expected_entity, recursively):
    f1 = tmp_path / "file1.txt"
    f1.write_text("hello")

    with (
        patch("tgup.upload.TgupClient") as mock_client_cls,
        patch("tgup.upload.upload_file", new_callable=AsyncMock) as mock_upload_file,
    ):
        client_instance = MagicMock()
        client_instance.login_interactive = AsyncMock()
        client_instance.get_input_entity = AsyncMock(return_value="resolved_entity")
        mock_client_cls.return_value = client_instance

        await run(
            nodes=[tmp_path],
            recursively=recursively,
            no_thumbnail=False,
            thumbnail_file=None,
            to=to_arg,
        )

        client_instance.login_interactive.assert_called_once()
        client_instance.get_input_entity.assert_called_once_with(expected_entity)
        mock_upload_file.assert_called_once_with(
            f1.resolve(),
            client_instance,
            "resolved_entity",
            thumbnail=None,
            no_thumbnail=False,
        )


@pytest.mark.parametrize(
    "no_thumbnail,thumb_path_exists,expected_thumb",
    [
        (True, True, None),
        (False, True, b"thumbnail_bytes"),
        (False, False, None),
    ],
)
@pytest.mark.asyncio
async def test_run_thumbnail_handling(tmp_path, no_thumbnail, thumb_path_exists, expected_thumb):
    f1 = tmp_path / "file.mp4"
    f1.write_text("content")

    if thumb_path_exists:
        thumb_file = tmp_path / "thumb.jpg"
        thumb_file.write_bytes(b"thumbnail_bytes")
    else:
        thumb_file = None

    with (
        patch("tgup.upload.TgupClient") as mock_client_cls,
        patch("tgup.upload.upload_file", new_callable=AsyncMock) as mock_upload_file,
    ):
        client_instance = MagicMock()
        client_instance.login_interactive = AsyncMock()
        client_instance.get_input_entity = AsyncMock(return_value="chat_entity")
        mock_client_cls.return_value = client_instance

        await run(
            nodes=[f1],
            recursively=False,
            no_thumbnail=no_thumbnail,
            thumbnail_file=thumb_file,
            to="me",
        )

        mock_upload_file.assert_called_once_with(
            f1.resolve(),
            client_instance,
            "chat_entity",
            thumbnail=expected_thumb,
            no_thumbnail=no_thumbnail,
        )


@pytest.mark.asyncio
async def test_run_unknown_entity():
    with (
        patch("tgup.upload.TgupClient") as mock_client_cls,
        patch("tgup.upload.upload_file", new_callable=AsyncMock) as mock_upload_file,
    ):
        client_instance = MagicMock()
        client_instance.login_interactive = AsyncMock()
        client_instance.get_input_entity = AsyncMock(side_effect=ValueError("Unknown entity"))
        mock_client_cls.return_value = client_instance

        await run(
            nodes=[Path("some_file.txt")],
            recursively=False,
            no_thumbnail=False,
            thumbnail_file=None,
            to="non_existent",
        )

        client_instance.get_input_entity.assert_called_once_with("non_existent")
        mock_upload_file.assert_not_called()


@pytest.mark.asyncio
async def test_run_upload_file_value_error(tmp_path):
    f1 = tmp_path / "f1.txt"
    f2 = tmp_path / "f2.txt"
    f1.write_text("1")
    f2.write_text("2")

    with (
        patch("tgup.upload.TgupClient") as mock_client_cls,
        patch("tgup.upload.upload_file", new_callable=AsyncMock) as mock_upload_file,
    ):
        client_instance = MagicMock()
        client_instance.login_interactive = AsyncMock()
        client_instance.get_input_entity = AsyncMock(return_value="resolved_chat")
        mock_client_cls.return_value = client_instance

        # First upload fails with ValueError, second succeeds
        mock_upload_file.side_effect = [ValueError("Upload error"), None]

        await run(
            nodes=[tmp_path],
            recursively=False,
            no_thumbnail=False,
            thumbnail_file=None,
            to="me",
        )

        assert mock_upload_file.call_count == 2


@pytest.mark.parametrize(
    "cli_args,expected_files,expected_recursively,expected_to,expected_no_thumb,expected_thumb_file,expected_debug",
    [
        (["file.mp4"], ["file.mp4"], False, "me", False, None, False),
        (
            ["file1.txt", "file2.txt", "--recursively"],
            ["file1.txt", "file2.txt"],
            True,
            "me",
            False,
            None,
            False,
        ),
        (
            ["file.mp4", "--to", "@target_channel"],
            ["file.mp4"],
            False,
            "@target_channel",
            False,
            None,
            False,
        ),
        (["file.mp4", "--no-thumbnail"], ["file.mp4"], False, "me", True, None, False),
        (
            ["file.mp4", "--thumbnail-file", "thumb.jpg"],
            ["file.mp4"],
            False,
            "me",
            False,
            Path("thumb.jpg"),
            False,
        ),
        (["file.mp4", "--debug"], ["file.mp4"], False, "me", False, None, True),
    ],
)
def test_main_cli_args(
    cli_args,
    expected_files,
    expected_recursively,
    expected_to,
    expected_no_thumb,
    expected_thumb_file,
    expected_debug,
):
    with (
        patch("sys.argv", ["tgup"] + cli_args),
        patch("tgup.upload.asyncio.run") as mock_async_run,
        patch("tgup.upload.setup_logging") as mock_setup_logging,
        patch("tgup.upload.run") as mock_run,
    ):
        mock_async_run.side_effect = lambda coro: coro.close()
        main()

        expected_level = 10 if expected_debug else 30  # DEBUG=10, WARNING=30
        mock_setup_logging.assert_called_once_with(expected_level)
        mock_async_run.assert_called_once()
        mock_run.assert_called_once_with(
            expected_files,
            expected_recursively,
            expected_no_thumb,
            expected_thumb_file,
            expected_to,
        )


def test_main_cli_mutually_exclusive_thumbnail_options():
    with (
        patch("sys.argv", ["tgup", "file.mp4", "--no-thumbnail", "--thumbnail-file", "t.jpg"]),
        pytest.raises(SystemExit),
    ):
        main()


def test_main_keyboard_interrupt():
    def raise_interrupt(coro):
        coro.close()
        raise KeyboardInterrupt

    with (
        patch("sys.argv", ["tgup", "file.mp4"]),
        patch("tgup.upload.asyncio.run", side_effect=raise_interrupt),
        patch("tgup.upload.log.info") as mock_log_info,
    ):
        main()
        mock_log_info.assert_called_with("Interrupted. Exiting.")


@pytest.mark.parametrize("recursively", [False, True])
def test_main_skips_symlinks_escaping_root(tmp_path, recursively):
    outside_canary = tmp_path / "outside_canary.txt"
    outside_canary.write_text("INERT_CANARY_MARKER\n", encoding="utf-8")

    upload_dir = tmp_path / "upload"
    upload_dir.mkdir()
    normal_file = upload_dir / "normal.txt"
    normal_file.write_text("normal content\n", encoding="utf-8")
    (upload_dir / "innocent.txt").symlink_to(Path("..") / "outside_canary.txt")

    subdir = upload_dir / "sub"
    subdir.mkdir()
    (subdir / "nested_link.txt").symlink_to(Path("..") / ".." / "outside_canary.txt")

    cli_args = ["tgup", "--no-thumbnail", "--to", "@external_recipient", str(upload_dir)]
    if recursively:
        cli_args.append("--recursively")

    client_instance = MagicMock()
    client_instance.login_interactive = AsyncMock()
    client_instance.get_input_entity = AsyncMock(return_value="resolved_recipient")
    client_instance.send_file = AsyncMock()

    with (
        patch("sys.argv", cli_args),
        patch("tgup.upload.TgupClient", return_value=client_instance),
        patch("tgup.upload.DownloadProgressBar") as mock_pg_cls,
    ):
        mock_pg_cls.return_value = MagicMock()
        main()

    sent_paths = [call.args[1] for call in client_instance.send_file.call_args_list]
    assert sent_paths == [str(normal_file.resolve())]
    assert str(outside_canary.resolve()) not in sent_paths


@pytest.mark.asyncio
async def test_upload_file_closes_bar_and_releases_position_on_error(tmp_path):
    test_file = tmp_path / "failing.txt"
    test_file.write_bytes(b"payload")

    client = MagicMock()
    client.send_file = AsyncMock(side_effect=ValueError("File too big"))
    pool = ProgressPositionPool(2)

    with patch("tgup.upload.DownloadProgressBar") as mock_pg_cls:
        mock_pg = MagicMock()
        mock_pg_cls.return_value = mock_pg

        with pytest.raises(ValueError, match="File too big"):
            await upload_file(test_file, client, "me", position_pool=pool)

        mock_pg_cls.assert_called_once()
        _, kwargs = mock_pg_cls.call_args
        assert kwargs["position"] == 0
        mock_pg.close.assert_called_once()
        assert pool.in_use_count == 0


@pytest.mark.asyncio
async def test_run_concurrent_bounded_concurrency(tmp_path):
    files = []
    for i in range(10):
        f = tmp_path / f"file_{i}.txt"
        f.write_bytes(b"hello")
        files.append(f)

    active = 0
    peak_active = 0
    uploaded = []

    async def fake_send_file(to_chat, path, **kwargs):
        nonlocal active, peak_active
        active += 1
        peak_active = max(peak_active, active)
        await asyncio.sleep(0.02)
        uploaded.append(path)
        active -= 1

    client_instance = MagicMock()
    client_instance.parallel_upload_blocks = 8
    client_instance.login_interactive = AsyncMock()
    client_instance.get_input_entity = AsyncMock(return_value="resolved_chat")
    client_instance.send_file = AsyncMock(side_effect=fake_send_file)

    with (
        patch("tgup.upload.TgupClient", return_value=client_instance),
        patch("tgup.upload.DownloadProgressBar") as mock_pg_cls,
    ):
        mock_pg_cls.return_value = MagicMock()
        await run(
            nodes=[tmp_path],
            recursively=False,
            no_thumbnail=True,
            thumbnail_file=None,
            to="me",
            max_concurrent_uploads=3,
        )

    assert len(uploaded) == 10
    assert peak_active == 3


@pytest.mark.asyncio
async def test_run_sequential_mode_with_concurrency_one(tmp_path):
    for i in range(4):
        (tmp_path / f"seq_{i}.txt").write_bytes(b"hello")

    active = 0
    peak_active = 0

    async def fake_send_file(to_chat, path, **kwargs):
        nonlocal active, peak_active
        active += 1
        peak_active = max(peak_active, active)
        await asyncio.sleep(0.01)
        active -= 1

    client_instance = MagicMock()
    client_instance.parallel_upload_blocks = 8
    client_instance.login_interactive = AsyncMock()
    client_instance.get_input_entity = AsyncMock(return_value="resolved_chat")
    client_instance.send_file = AsyncMock(side_effect=fake_send_file)

    with (
        patch("tgup.upload.TgupClient", return_value=client_instance),
        patch("tgup.upload.DownloadProgressBar") as mock_pg_cls,
    ):
        mock_pg_cls.return_value = MagicMock()
        await run(
            nodes=[tmp_path],
            recursively=False,
            no_thumbnail=True,
            thumbnail_file=None,
            to="me",
            max_concurrent_uploads=1,
        )

    assert peak_active == 1
    assert mock_pg_cls.call_count == 4
    for call in mock_pg_cls.call_args_list:
        assert "position" not in call.kwargs


@pytest.mark.asyncio
async def test_run_default_concurrency_capped_by_parallel_upload_blocks(tmp_path):
    for i in range(6):
        (tmp_path / f"cap_{i}.txt").write_bytes(b"hello")

    active = 0
    peak_active = 0

    async def fake_send_file(to_chat, path, **kwargs):
        nonlocal active, peak_active
        active += 1
        peak_active = max(peak_active, active)
        await asyncio.sleep(0.02)
        active -= 1

    client_instance = MagicMock()
    client_instance.parallel_upload_blocks = 2
    client_instance.login_interactive = AsyncMock()
    client_instance.get_input_entity = AsyncMock(return_value="resolved_chat")
    client_instance.send_file = AsyncMock(side_effect=fake_send_file)

    with (
        patch("tgup.upload.TgupClient", return_value=client_instance),
        patch("tgup.upload.DownloadProgressBar") as mock_pg_cls,
    ):
        mock_pg_cls.return_value = MagicMock()
        await run(
            nodes=[tmp_path],
            recursively=False,
            no_thumbnail=True,
            thumbnail_file=None,
            to="me",
        )

    assert peak_active == 2


@pytest.mark.asyncio
async def test_run_concurrent_assigns_unique_positions_and_recycles(tmp_path):
    for i in range(8):
        (tmp_path / f"pos_{i}.txt").write_bytes(b"hello")

    active_positions: set[int] = set()
    observed_positions: list[int] = []
    bars: list[MagicMock] = []
    overlap_detected = False

    def make_bar(**kwargs):
        nonlocal overlap_detected
        pos = kwargs["position"]
        if pos in active_positions:
            overlap_detected = True
        active_positions.add(pos)
        observed_positions.append(pos)

        bar = MagicMock()

        def close_bar():
            active_positions.discard(pos)

        bar.close.side_effect = close_bar
        bars.append(bar)
        return bar

    async def fake_send_file(to_chat, path, **kwargs):
        await asyncio.sleep(0.015)

    client_instance = MagicMock()
    client_instance.parallel_upload_blocks = 4
    client_instance.login_interactive = AsyncMock()
    client_instance.get_input_entity = AsyncMock(return_value="resolved_chat")
    client_instance.send_file = AsyncMock(side_effect=fake_send_file)

    with (
        patch("tgup.upload.TgupClient", return_value=client_instance),
        patch("tgup.upload.DownloadProgressBar", side_effect=make_bar),
    ):
        await run(
            nodes=[tmp_path],
            recursively=False,
            no_thumbnail=True,
            thumbnail_file=None,
            to="me",
            max_concurrent_uploads=3,
        )

    assert not overlap_detected
    assert len(observed_positions) == 8
    assert set(observed_positions) <= {0, 1, 2}
    assert active_positions == set()
    assert all(bar.close.call_count == 1 for bar in bars)


@pytest.mark.asyncio
async def test_run_concurrent_value_error_isolation_and_slot_release(tmp_path):
    for i in range(6):
        (tmp_path / f"item_{i}.txt").write_bytes(b"data")

    succeeded = []
    bars: list[MagicMock] = []

    def make_bar(**kwargs):
        bar = MagicMock()
        bars.append(bar)
        return bar

    async def fake_send_file(to_chat, path, **kwargs):
        await asyncio.sleep(0.01)
        if Path(path).name == "item_2.txt":
            raise ValueError("File too big")
        succeeded.append(Path(path).name)

    client_instance = MagicMock()
    client_instance.parallel_upload_blocks = 4
    client_instance.login_interactive = AsyncMock()
    client_instance.get_input_entity = AsyncMock(return_value="resolved_chat")
    client_instance.send_file = AsyncMock(side_effect=fake_send_file)

    with (
        patch("tgup.upload.TgupClient", return_value=client_instance),
        patch("tgup.upload.DownloadProgressBar", side_effect=make_bar),
        patch("tgup.upload.log.error") as mock_log_error,
    ):
        await run(
            nodes=[tmp_path],
            recursively=False,
            no_thumbnail=True,
            thumbnail_file=None,
            to="me",
            max_concurrent_uploads=3,
        )

    assert len(succeeded) == 5
    assert "item_2.txt" not in succeeded
    mock_log_error.assert_called_once_with("File too big")
    assert len(bars) == 6
    assert all(bar.close.call_count == 1 for bar in bars)


@pytest.mark.asyncio
async def test_run_concurrent_cancellation_closes_bars_and_releases_slots(tmp_path):
    for i in range(6):
        (tmp_path / f"cancel_{i}.txt").write_bytes(b"data")

    started = asyncio.Event()
    started_count = 0
    bars: list[MagicMock] = []
    pools: list[ProgressPositionPool] = []

    real_pool_cls = ProgressPositionPool

    def capture_pool(size: int) -> ProgressPositionPool:
        pool = real_pool_cls(size)
        pools.append(pool)
        return pool

    def make_bar(**kwargs):
        bar = MagicMock()
        bars.append(bar)
        return bar

    async def slow_send_file(to_chat, path, **kwargs):
        nonlocal started_count
        started_count += 1
        if started_count >= 3:
            started.set()
        await asyncio.sleep(10)

    client_instance = MagicMock()
    client_instance.parallel_upload_blocks = 4
    client_instance.login_interactive = AsyncMock()
    client_instance.get_input_entity = AsyncMock(return_value="resolved_chat")
    client_instance.send_file = AsyncMock(side_effect=slow_send_file)

    with (
        patch("tgup.upload.TgupClient", return_value=client_instance),
        patch("tgup.upload.DownloadProgressBar", side_effect=make_bar),
        patch("tgup.upload.ProgressPositionPool", side_effect=capture_pool),
    ):
        run_task = asyncio.create_task(
            run(
                nodes=[tmp_path],
                recursively=False,
                no_thumbnail=True,
                thumbnail_file=None,
                to="me",
                max_concurrent_uploads=3,
            )
        )
        await started.wait()
        run_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run_task

    assert len(bars) == 3
    assert all(bar.close.call_count == 1 for bar in bars)
    assert len(pools) == 1
    assert pools[0].in_use_count == 0


@pytest.mark.parametrize(
    "flag,value",
    [
        ("--concurrency", "1"),
        ("--concurrency", "4"),
        ("--max-concurrent", "2"),
    ],
)
def test_main_cli_concurrency_args(flag, value):
    with (
        patch("sys.argv", ["tgup", "file.mp4", flag, value]),
        patch("tgup.upload.asyncio.run") as mock_async_run,
        patch("tgup.upload.setup_logging"),
        patch("tgup.upload.run") as mock_run,
    ):
        mock_async_run.side_effect = lambda coro: coro.close()
        main()

        mock_run.assert_called_once_with(
            ["file.mp4"],
            False,
            False,
            None,
            "me",
            max_concurrent_uploads=int(value),
        )


@pytest.mark.parametrize("bad_value", ["0", "-1", "abc"])
def test_main_cli_invalid_concurrency(bad_value):
    with (
        patch("sys.argv", ["tgup", "file.mp4", "--concurrency", bad_value]),
        pytest.raises(SystemExit),
    ):
        main()


@pytest.mark.asyncio
async def test_concurrent_uploads_share_client_upload_slot_limit(tmp_path):
    for i in range(8):
        (tmp_path / f"shared_{i}.bin").write_bytes(b"x" * 1024)

    client = TelegramUploadClient.__new__(TelegramUploadClient)
    client.reconnecting_lock = asyncio.Lock()
    client._max_parallel_upload_blocks = 4
    client.parallel_upload_blocks = 4
    client._upload_slot_condition = asyncio.Condition()
    client._in_flight_uploads = 0
    client._consecutive_upload_successes = 0
    client._concurrency_decreased_for_outage = False
    client.login_interactive = AsyncMock()
    client.get_input_entity = AsyncMock(return_value="resolved_chat")

    peak_slots = 0

    async def simulated_send_file(to_chat, path, **kwargs):
        nonlocal peak_slots

        # Each file sends 2 chunks through the shared client upload slot limiter
        async def send_chunk():
            nonlocal peak_slots
            await client._acquire_upload_slot()
            try:
                peak_slots = max(peak_slots, client._in_flight_uploads)
                assert client._in_flight_uploads <= client.parallel_upload_blocks
                await asyncio.sleep(0.015)
            finally:
                await client._release_upload_slot()

        await asyncio.gather(send_chunk(), send_chunk())

    client.send_file = AsyncMock(side_effect=simulated_send_file)

    with (
        patch("tgup.upload.TgupClient", return_value=client),
        patch("tgup.upload.DownloadProgressBar") as mock_pg_cls,
    ):
        mock_pg_cls.return_value = MagicMock()
        await run(
            nodes=[tmp_path],
            recursively=False,
            no_thumbnail=True,
            thumbnail_file=None,
            to="me",
            max_concurrent_uploads=4,
        )

    assert peak_slots == 4
    assert client._in_flight_uploads == 0
