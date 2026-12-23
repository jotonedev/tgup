import asyncio
import heapq

from tqdm import tqdm

__all__ = ["DownloadProgressBar", "ProgressPositionPool"]


class ProgressPositionPool:
    """Recycled pool of terminal row positions for concurrent progress bars."""

    def __init__(self, size: int):
        if size < 1:
            raise ValueError("Pool size must be at least 1")
        self._size = size
        self._available: list[int] = list(range(size))
        heapq.heapify(self._available)
        self._in_use: set[int] = set()
        self._semaphore = asyncio.Semaphore(size)

    @property
    def size(self) -> int:
        return self._size

    @property
    def in_use_count(self) -> int:
        return len(self._in_use)

    async def acquire(self) -> int:
        await self._semaphore.acquire()
        position = heapq.heappop(self._available)
        self._in_use.add(position)
        return position

    def release(self, position: int) -> None:
        if position in self._in_use:
            self._in_use.remove(position)
            heapq.heappush(self._available, position)
            self._semaphore.release()


class DownloadProgressBar(tqdm):
    def __init__(self, *args, **kwargs):
        if "desc" in kwargs and kwargs["desc"] is not None:
            kwargs["desc"] = kwargs["desc"][:32]
        elif len(args) > 1 and args[1] is not None:
            args = (args[0], args[1][:32], *args[2:])
        if kwargs.get("position") is not None and "leave" not in kwargs:
            kwargs["leave"] = False
        super().__init__(*args, **kwargs)

    def update_to(self, current, total):
        self.total = total
        self.update(current - self.n)
