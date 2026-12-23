import asyncio
import io

import pytest

from tgup.progress_bar import DownloadProgressBar, ProgressPositionPool


@pytest.mark.parametrize(
    "updates,expected_total,expected_n",
    [
        ([(10, 100)], 100, 10),
        ([(10, 100), (35, 100), (100, 100)], 100, 100),
        ([(500, 1000), (750, 1500)], 1500, 750),
        ([(0, 50), (25, 50), (50, 50)], 50, 50),
        ([(1024, 2048), (2048, 2048)], 2048, 2048),
    ],
)
def test_download_progress_bar_update_to(updates, expected_total, expected_n):
    buffer = io.StringIO()
    pg = DownloadProgressBar(file=buffer)
    try:
        for current, total in updates:
            pg.update_to(current, total)
        assert pg.total == expected_total
        assert pg.n == expected_n
    finally:
        pg.close()


@pytest.mark.parametrize(
    "initial_kwargs",
    [
        {"unit": "B", "unit_scale": True},
        {"desc": "uploading.mp4", "dynamic_ncols": True},
        {"smoothing": 0.2, "mininterval": 0.5},
    ],
)
def test_download_progress_bar_init_options(initial_kwargs):
    buffer = io.StringIO()
    pg = DownloadProgressBar(file=buffer, **initial_kwargs)
    try:
        assert isinstance(pg, DownloadProgressBar)
    finally:
        pg.close()


@pytest.mark.parametrize(
    "desc,expected_desc",
    [
        ("short_title.mp4", "short_title.mp4"),
        ("a" * 32, "a" * 32),
        ("a" * 50, "a" * 32),
    ],
)
def test_download_progress_bar_desc_truncation(desc, expected_desc):
    buffer = io.StringIO()
    pg = DownloadProgressBar(file=buffer, desc=desc)
    try:
        assert pg.desc == expected_desc
    finally:
        pg.close()


def test_download_progress_bar_desc_positional():
    buffer = io.StringIO()
    pg = DownloadProgressBar(None, "a" * 50, file=buffer)
    try:
        assert pg.desc == "a" * 32
    finally:
        pg.close()


def test_download_progress_bar_positioned_leave_default():
    buffer = io.StringIO()
    unpositioned = DownloadProgressBar(file=buffer)
    positioned = DownloadProgressBar(file=buffer, position=1)
    positioned_explicit_leave = DownloadProgressBar(file=buffer, position=2, leave=True)
    try:
        assert unpositioned.leave is True
        assert positioned.leave is False
        assert positioned_explicit_leave.leave is True
    finally:
        unpositioned.close()
        positioned.close()
        positioned_explicit_leave.close()


@pytest.mark.parametrize("size", [0, -1, -5])
def test_progress_position_pool_invalid_size(size):
    with pytest.raises(ValueError, match="at least 1"):
        ProgressPositionPool(size)


@pytest.mark.asyncio
async def test_progress_position_pool_allocates_unique_and_recycles_lowest():
    pool = ProgressPositionPool(3)
    assert pool.size == 3
    assert pool.in_use_count == 0

    p0 = await pool.acquire()
    p1 = await pool.acquire()
    p2 = await pool.acquire()
    assert {p0, p1, p2} == {0, 1, 2}
    assert pool.in_use_count == 3

    # Release middle slot and verify it is recycled first
    pool.release(p1)
    assert pool.in_use_count == 2
    assert await pool.acquire() == p1

    # Release lowest slot and verify lowest is preferred
    pool.release(p2)
    pool.release(p0)
    assert await pool.acquire() == p0

    # Release all and verify double-release is idempotent
    pool.release(p0)
    pool.release(p0)
    pool.release(p1)
    assert pool.in_use_count == 0


@pytest.mark.asyncio
async def test_progress_position_pool_bounds_concurrent_acquires():
    pool = ProgressPositionPool(2)
    p0 = await pool.acquire()
    p1 = await pool.acquire()

    third_acquired = asyncio.Event()

    async def acquire_third():
        slot = await pool.acquire()
        third_acquired.set()
        return slot

    task = asyncio.create_task(acquire_third())
    await asyncio.sleep(0.01)
    assert not third_acquired.is_set()

    pool.release(p0)
    slot = await task
    assert slot == p0
    assert third_acquired.is_set()

    pool.release(slot)
    pool.release(p1)
    assert pool.in_use_count == 0
