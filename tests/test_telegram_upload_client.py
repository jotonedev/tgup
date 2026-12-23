import asyncio
import threading
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from telethon.errors import InvalidBufferError
from telethon.errors.rpcerrorlist import FilePartsInvalidError
from telethon.tl import custom, types

from tgup.telegram_upload_client import (
    MAX_RECONNECT_RETRIES,
    PARALLEL_UPLOAD_BLOCKS,
    TelegramUploadClient,
)


@pytest_asyncio.fixture
async def mock_client():
    with patch("tgup.telegram_upload_client.TelegramClient.__init__", return_value=None):
        client = TelegramUploadClient("dummy_session", 12345, "dummy_hash")

        # Manually initialize attributes expected from TelegramUploadClient or TelegramClient
        client._log = MagicMock()
        client._sender = MagicMock()

        # Mock TelegramClient methods
        client.is_bot = AsyncMock()
        client.get_me = AsyncMock()
        client.connect = AsyncMock()
        client.is_connected = MagicMock(return_value=False)
        client._call = AsyncMock()
        client.client_call_mock = client._call  # Reference to check calls

        return client


@pytest.mark.parametrize(
    "is_bot,premium_attr,expected_size",
    [
        (True, None, 50 * 1024 * 1024),
        (False, True, 4 * 1024 * 1024 * 1024),
        (False, False, 2 * 1024 * 1024 * 1024),
        (False, "missing", 2 * 1024 * 1024 * 1024),
    ],
)
@pytest.mark.asyncio
async def test_get_maximum_file_size(mock_client, is_bot, premium_attr, expected_size):
    mock_client.is_bot.return_value = is_bot

    if not is_bot:

        class DummyUser:
            pass

        user = DummyUser()
        if premium_attr != "missing":
            user.premium = premium_attr
        mock_client.get_me.return_value = user

    size = await mock_client.get_maximum_file_size()
    assert size == expected_size


@pytest.mark.asyncio
async def test_get_maximum_file_size_caches_sequential_calls(mock_client):
    class DummyUser:
        premium = True

    mock_client.is_bot.return_value = False
    mock_client.get_me.return_value = DummyUser()

    first = await mock_client.get_maximum_file_size()
    second = await mock_client.get_maximum_file_size()
    third = await mock_client.get_maximum_file_size()

    assert first == second == third == 4 * 1024 * 1024 * 1024
    mock_client.is_bot.assert_awaited_once()
    mock_client.get_me.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_maximum_file_size_caches_bot_calls(mock_client):
    mock_client.is_bot.return_value = True

    first = await mock_client.get_maximum_file_size()
    second = await mock_client.get_maximum_file_size()

    assert first == second == 50 * 1024 * 1024
    mock_client.is_bot.assert_awaited_once()
    mock_client.get_me.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_maximum_file_size_caches_concurrent_calls(mock_client):
    class DummyUser:
        premium = False

    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_get_me():
        started.set()
        await release.wait()
        return DummyUser()

    mock_client.is_bot.return_value = False
    mock_client.get_me.side_effect = slow_get_me

    tasks = [asyncio.create_task(mock_client.get_maximum_file_size()) for _ in range(5)]
    await started.wait()
    release.set()

    results = await asyncio.gather(*tasks)

    assert results == [2 * 1024 * 1024 * 1024] * 5
    mock_client.is_bot.assert_awaited_once()
    mock_client.get_me.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_maximum_file_size_cleared_on_successful_log_out(mock_client):
    class StandardUser:
        premium = False

    class PremiumUser:
        premium = True

    mock_client.is_bot.return_value = False
    mock_client.get_me.side_effect = [StandardUser(), PremiumUser()]

    assert await mock_client.get_maximum_file_size() == 2 * 1024 * 1024 * 1024
    assert mock_client.get_me.await_count == 1

    with patch(
        "tgup.telegram_upload_client.TelegramClient.log_out",
        new_callable=AsyncMock,
        return_value=False,
    ) as mock_super_logout:
        assert await mock_client.log_out() is False
        mock_super_logout.assert_awaited_once()

    # Failed logout must keep cached value
    assert await mock_client.get_maximum_file_size() == 2 * 1024 * 1024 * 1024
    assert mock_client.get_me.await_count == 1

    with patch(
        "tgup.telegram_upload_client.TelegramClient.log_out",
        new_callable=AsyncMock,
        return_value=True,
    ) as mock_super_logout:
        assert await mock_client.log_out() is True
        mock_super_logout.assert_awaited_once()

    # Successful logout clears cache so next call queries get_me again
    assert await mock_client.get_maximum_file_size() == 4 * 1024 * 1024 * 1024
    assert mock_client.get_me.await_count == 2


@pytest.mark.asyncio
async def test_get_maximum_file_size_does_not_cache_errors(mock_client):
    class DummyUser:
        premium = True

    mock_client.is_bot.return_value = False
    mock_client.get_me.side_effect = [RuntimeError("RPC failure"), DummyUser()]

    with pytest.raises(RuntimeError, match="RPC failure"):
        await mock_client.get_maximum_file_size()

    assert mock_client._maximum_file_size is None
    assert await mock_client.get_maximum_file_size() == 4 * 1024 * 1024 * 1024
    assert await mock_client.get_maximum_file_size() == 4 * 1024 * 1024 * 1024
    assert mock_client.get_me.await_count == 2


@pytest.mark.asyncio
async def test_get_maximum_file_size_does_not_cache_none_user(mock_client):
    class DummyUser:
        premium = True

    mock_client.is_bot.return_value = False
    mock_client.get_me.side_effect = [None, DummyUser()]

    assert await mock_client.get_maximum_file_size() == 2 * 1024 * 1024 * 1024
    assert mock_client._maximum_file_size is None
    assert await mock_client.get_maximum_file_size() == 4 * 1024 * 1024 * 1024
    assert await mock_client.get_maximum_file_size() == 4 * 1024 * 1024 * 1024
    assert mock_client.get_me.await_count == 2


@pytest.mark.parametrize(
    "initial_blocks,expected_final_blocks,should_decrease",
    [
        (PARALLEL_UPLOAD_BLOCKS, PARALLEL_UPLOAD_BLOCKS - 1, True),
        (1, 1, False),
    ],
)
@pytest.mark.asyncio
async def test_decrease_upload_semaphore(
    mock_client, initial_blocks, expected_final_blocks, should_decrease
):
    mock_client.parallel_upload_blocks = initial_blocks
    mock_client.decrease_upload_semaphore()
    await asyncio.sleep(0.01)
    assert mock_client.parallel_upload_blocks == expected_final_blocks


@pytest.mark.parametrize(
    "is_connected,expect_connect_call",
    [
        (False, True),
        (True, False),
    ],
)
@pytest.mark.asyncio
async def test_reconnect(mock_client, is_connected, expect_connect_call):
    mock_client.is_connected.return_value = is_connected
    await mock_client.reconnect()
    if expect_connect_call:
        mock_client.connect.assert_called_once()
    else:
        mock_client.connect.assert_not_called()


@pytest.mark.asyncio
async def test_upload_file_already_uploaded(mock_client):
    input_file = types.InputFile(123, 1, "test", b"")
    result = await mock_client.upload_file(input_file)
    assert result is input_file


@pytest.mark.parametrize(
    "part_size_kb,error_match",
    [
        (1024, "part size must be less or equal to 512KB"),
        (511.5, "evenly divisible by 1024"),
    ],
)
@pytest.mark.asyncio
async def test_upload_file_invalid_part_size(mock_client, part_size_kb, error_match):
    with patch("telethon.helpers._FileStream") as MockStream:
        mock_stream_context = MagicMock()
        mock_stream_context.file_size = 1000
        mock_stream_context.name = "dummy.txt"
        MockStream.return_value.__aenter__ = AsyncMock(return_value=mock_stream_context)
        MockStream.return_value.__aexit__ = AsyncMock(return_value=None)

        with pytest.raises(ValueError, match=error_match):
            await mock_client.upload_file("dummy.txt", part_size_kb=part_size_kb)


@pytest.mark.asyncio
async def test_upload_file_too_big(mock_client):
    mock_client.get_maximum_file_size = AsyncMock(return_value=10 * 1024 * 1024)
    with patch("telethon.helpers._FileStream") as MockStream:
        mock_stream_context = MagicMock()
        mock_stream_context.file_size = 20 * 1024 * 1024  # 20MB
        mock_stream_context.name = "dummy.txt"
        MockStream.return_value.__aenter__ = AsyncMock(return_value=mock_stream_context)
        MockStream.return_value.__aexit__ = AsyncMock(return_value=None)

        with pytest.raises(ValueError, match="File too big"):
            await mock_client.upload_file("dummy.txt", part_size_kb=512)


@pytest.mark.parametrize(
    "file_size,custom_file_name,expected_type,expected_name",
    [
        (5 * 1024 * 1024, None, custom.InputSizedFile, "sample.txt"),
        (5 * 1024 * 1024, "custom.pdf", custom.InputSizedFile, "custom.pdf"),
        (15 * 1024 * 1024, None, types.InputFileBig, "sample.txt"),
        (15 * 1024 * 1024, "custom.mp4", types.InputFileBig, "custom.mp4"),
    ],
)
@pytest.mark.asyncio
async def test_upload_file_success_modes(
    mock_client, file_size, custom_file_name, expected_type, expected_name
):
    mock_client.get_maximum_file_size = AsyncMock(return_value=50 * 1024 * 1024)
    mock_client._send_file_part = AsyncMock()

    with patch("telethon.helpers._FileStream") as MockStream:
        mock_stream_context = MagicMock()
        mock_stream_context.file_size = file_size
        mock_stream_context.name = "sample.txt"
        # read chunks of 512KB
        mock_stream_context.read = AsyncMock(side_effect=lambda size: b"0" * size)

        MockStream.return_value.__aenter__ = AsyncMock(return_value=mock_stream_context)
        MockStream.return_value.__aexit__ = AsyncMock(return_value=None)

        result = await mock_client.upload_file(
            "sample.txt",
            part_size_kb=512,
            file_name=custom_file_name,
        )

        assert isinstance(result, expected_type)
        assert result.name == expected_name


@pytest.mark.asyncio
async def test_send_file_part_success(mock_client):
    request = MagicMock()
    expected_thread_id = threading.get_ident()
    callback_calls = []

    def progress_callback(pos, file_size):
        callback_calls.append((pos, file_size, threading.get_ident()))

    mock_client.client_call_mock.return_value = True

    await mock_client._send_file_part(
        request,
        part_index=0,
        part_count=2,
        pos=1024,
        file_size=2048,
        progress_callback=progress_callback,
    )

    mock_client.client_call_mock.assert_called_once_with(
        mock_client._sender, request, ordered=False
    )
    assert callback_calls == [(1024, 2048, expected_thread_id)]


@pytest.mark.asyncio
async def test_send_file_part_does_not_use_to_thread(mock_client):
    request = MagicMock()
    progress_callback = MagicMock()
    mock_client.client_call_mock.return_value = True

    with patch(
        "tgup.telegram_upload_client.asyncio.to_thread",
        side_effect=AssertionError("asyncio.to_thread should not be called"),
    ) as mock_to_thread:
        await mock_client._send_file_part(
            request,
            part_index=0,
            part_count=2,
            pos=1024,
            file_size=2048,
            progress_callback=progress_callback,
        )

    mock_to_thread.assert_not_called()
    progress_callback.assert_called_once_with(1024, 2048)


@pytest.mark.asyncio
async def test_send_file_part_async_progress_callback(mock_client):
    request = MagicMock()
    expected_thread_id = threading.get_ident()
    callback_calls = []

    async def progress_callback(pos, file_size):
        await asyncio.sleep(0)
        callback_calls.append((pos, file_size, threading.get_ident()))

    mock_client.client_call_mock.return_value = True

    await mock_client._send_file_part(
        request,
        part_index=0,
        part_count=2,
        pos=1024,
        file_size=2048,
        progress_callback=progress_callback,
    )

    assert callback_calls == [(1024, 2048, expected_thread_id)]


@pytest.mark.asyncio
async def test_send_file_part_none_progress_callback(mock_client):
    request = MagicMock()
    mock_client.client_call_mock.return_value = True

    await mock_client._send_file_part(
        request,
        part_index=0,
        part_count=2,
        pos=1024,
        file_size=2048,
        progress_callback=None,
    )

    mock_client.client_call_mock.assert_called_once_with(
        mock_client._sender, request, ordered=False
    )


@pytest.mark.asyncio
async def test_send_file_part_task_releases_slot_on_callback_error(mock_client):
    request = MagicMock()
    mock_client.client_call_mock.return_value = True

    def failing_callback(pos, file_size):
        raise ValueError("progress callback failed")

    await mock_client._acquire_upload_slot()
    assert mock_client._in_flight_uploads == 1

    with pytest.raises(ValueError, match="progress callback failed"):
        await mock_client._send_file_part_task(request, 0, 1, 1024, 1024, failing_callback)

    assert mock_client._in_flight_uploads == 0


@pytest.mark.parametrize(
    "initial_error,can_retry",
    [
        (ConnectionError(), True),
        (InvalidBufferError(b"1234"), True),
    ],
)
@pytest.mark.asyncio
async def test_send_file_part_reconnect_on_error(mock_client, initial_error, can_retry):
    if isinstance(initial_error, InvalidBufferError):
        initial_error.code = 429

    request = MagicMock()
    mock_client.client_call_mock.side_effect = [initial_error, True]
    mock_client.reconnect = AsyncMock()

    with patch("asyncio.sleep", new_callable=AsyncMock):
        await mock_client._send_file_part(
            request, part_index=0, part_count=1, pos=1024, file_size=1024
        )

    assert mock_client.client_call_mock.call_count == 2
    mock_client.reconnect.assert_called_once()


@pytest.mark.parametrize(
    "terminal_exception",
    [
        FilePartsInvalidError(None),
        InvalidBufferError(b"1234"),
    ],
)
@pytest.mark.asyncio
async def test_send_file_part_fatal_errors(mock_client, terminal_exception):
    if isinstance(terminal_exception, InvalidBufferError):
        terminal_exception.code = 500  # not 429

    request = MagicMock()
    mock_client.client_call_mock.side_effect = terminal_exception

    with pytest.raises(type(terminal_exception)):
        await mock_client._send_file_part(
            request, part_index=0, part_count=1, pos=1024, file_size=1024
        )


@pytest.mark.asyncio
async def test_send_file_part_max_retries_exceeded(mock_client):
    request = MagicMock()
    mock_client.client_call_mock.return_value = None

    with pytest.raises(RuntimeError, match="Failed to upload file part"):
        await mock_client._send_file_part(
            request,
            part_index=0,
            part_count=1,
            pos=1024,
            file_size=1024,
            retry=MAX_RECONNECT_RETRIES,
        )


@pytest.mark.asyncio
async def test_decrease_upload_semaphore_creates_no_tasks_and_resets_streak(mock_client):
    mock_client._max_parallel_upload_blocks = 4
    mock_client.parallel_upload_blocks = 4
    mock_client._consecutive_upload_successes = 2

    tasks_before = set(asyncio.all_tasks())
    mock_client.decrease_upload_semaphore()
    tasks_after = set(asyncio.all_tasks())

    assert tasks_after == tasks_before
    assert mock_client.parallel_upload_blocks == 3
    assert mock_client._consecutive_upload_successes == 0


@pytest.mark.asyncio
async def test_reconnect_throttles_once_per_multi_failure_outage(mock_client):
    mock_client._max_parallel_upload_blocks = 4
    mock_client.parallel_upload_blocks = 4

    connected = False
    attempts = 0

    def is_connected():
        return connected

    async def flaky_connect():
        nonlocal connected, attempts
        attempts += 1
        await asyncio.sleep(0)
        if attempts == 1:
            raise TimeoutError("timed out")
        if attempts == 2:
            raise InvalidBufferError(b"1234")
        connected = True

    mock_client.is_connected = MagicMock(side_effect=is_connected)
    mock_client.connect = AsyncMock(side_effect=flaky_connect)

    # Four concurrent tasks hit reconnect during a single outage with 2 failed attempts
    await asyncio.gather(*(mock_client.reconnect() for _ in range(4)))

    assert attempts == 3
    assert mock_client.parallel_upload_blocks == 3
    assert mock_client._concurrency_decreased_for_outage is False

    # A subsequent distinct outage can throttle once again
    connected = False
    await mock_client.reconnect()
    assert mock_client.parallel_upload_blocks == 2
    assert mock_client._concurrency_decreased_for_outage is False


@pytest.mark.asyncio
async def test_additive_concurrency_recovery_and_slot_notification(mock_client):
    mock_client._max_parallel_upload_blocks = 4
    mock_client.parallel_upload_blocks = 1
    mock_client._consecutive_upload_successes = 0
    mock_client.client_call_mock.return_value = True

    request = MagicMock()

    # Hold the 1 available slot and spawn a waiter to confirm recovery wakes it immediately
    await mock_client._acquire_upload_slot()
    waiter = asyncio.create_task(mock_client._acquire_upload_slot())
    await asyncio.sleep(0)
    assert not waiter.done()

    # 1 success at concurrency=1 -> recovers to 2 and unblocks waiter
    await mock_client._send_file_part(request, part_index=0, part_count=10, pos=1, file_size=10)
    assert mock_client.parallel_upload_blocks == 2
    assert mock_client._consecutive_upload_successes == 0
    await asyncio.wait_for(waiter, timeout=1.0)
    assert mock_client._in_flight_uploads == 2

    # Clean up the 2 acquired slots
    await mock_client._release_upload_slot()
    await mock_client._release_upload_slot()
    assert mock_client._in_flight_uploads == 0

    # 2 successes at concurrency=2 -> recovers to 3
    await mock_client._send_file_part(request, part_index=1, part_count=10, pos=2, file_size=10)
    assert mock_client.parallel_upload_blocks == 2
    assert mock_client._consecutive_upload_successes == 1
    await mock_client._send_file_part(request, part_index=2, part_count=10, pos=3, file_size=10)
    assert mock_client.parallel_upload_blocks == 3
    assert mock_client._consecutive_upload_successes == 0

    # Partial streak reset on decrease_upload_semaphore prevents rapid oscillation
    await mock_client._send_file_part(request, part_index=3, part_count=10, pos=4, file_size=10)
    assert mock_client._consecutive_upload_successes == 1
    mock_client.decrease_upload_semaphore()
    assert mock_client.parallel_upload_blocks == 2
    assert mock_client._consecutive_upload_successes == 0

    # Recover 2 -> 3 (2 successes) -> 4 (3 successes), then stay capped at 4
    for i in range(2 + 3 + 2):
        await mock_client._send_file_part(
            request, part_index=i, part_count=10, pos=i + 1, file_size=10
        )
    assert mock_client.parallel_upload_blocks == 4
    assert mock_client._consecutive_upload_successes == 0


@pytest.mark.asyncio
async def test_upload_slot_released_on_cancellation_and_fatal_error(mock_client):
    mock_client._max_parallel_upload_blocks = 2
    mock_client.parallel_upload_blocks = 2
    request = MagicMock()

    # 1) Release on cancellation
    started = asyncio.Event()
    never = asyncio.Event()

    async def hanging_call(*args, **kwargs):
        started.set()
        await never.wait()

    mock_client.client_call_mock.side_effect = hanging_call
    await mock_client._acquire_upload_slot()
    task = asyncio.create_task(mock_client._send_file_part_task(request, 0, 1, 1024, 1024, None))
    await started.wait()
    assert mock_client._in_flight_uploads == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert mock_client._in_flight_uploads == 0

    # 2) Release on FilePartsInvalidError
    mock_client.client_call_mock.side_effect = FilePartsInvalidError(None)
    await mock_client._acquire_upload_slot()
    assert mock_client._in_flight_uploads == 1
    with pytest.raises(FilePartsInvalidError):
        await mock_client._send_file_part_task(request, 0, 1, 1024, 1024, None)
    assert mock_client._in_flight_uploads == 0


@pytest.mark.asyncio
async def test_upload_file_recovers_full_concurrency_after_outage(mock_client):
    mock_client._max_parallel_upload_blocks = 4
    mock_client.parallel_upload_blocks = 4
    mock_client.get_maximum_file_size = AsyncMock(return_value=50 * 1024 * 1024)

    # Simulate an outage that drops concurrency from 4 to 3
    connected = False

    async def connect_ok():
        nonlocal connected
        connected = True

    mock_client.is_connected = MagicMock(side_effect=lambda: connected)
    mock_client.connect = AsyncMock(side_effect=connect_ok)
    await asyncio.gather(*(mock_client.reconnect() for _ in range(4)))
    assert mock_client.parallel_upload_blocks == 3

    in_flight = 0
    max_in_flight = 0

    async def delayed_call(sender, request, ordered=False):
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return True

    mock_client.client_call_mock.side_effect = delayed_call

    file_size = 8 * 512 * 1024  # 8 parts
    with patch("telethon.helpers._FileStream") as MockStream:
        mock_stream = MagicMock()
        mock_stream.file_size = file_size
        mock_stream.name = "sample.bin"
        mock_stream.read = AsyncMock(side_effect=lambda size: b"0" * size)
        MockStream.return_value.__aenter__ = AsyncMock(return_value=mock_stream)
        MockStream.return_value.__aexit__ = AsyncMock(return_value=None)

        await mock_client.upload_file("sample.bin", part_size_kb=512)

    assert mock_client.parallel_upload_blocks == 4
    assert mock_client._in_flight_uploads == 0
    assert max_in_flight == 4
