"""Run several model calls of one script at the same time."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Iterable, Iterator, TypeVar

T = TypeVar("T")
R = TypeVar("R")


def map_in_order(provider, fn: Callable[[T], R], items: Iterable[T]) -> Iterator[R]:
    """Yield ``fn(item)`` in the order of ``items``, with up to ``provider.max_parallel`` running at once.

    The first error is raised at its place in that order; calls not started yet are dropped. ``fn`` runs on
    other threads, so it must not touch the database session. The provider's own limiter still caps the total
    over all scripts."""
    items = list(items)
    workers = min(getattr(provider, "max_parallel", 1), len(items))
    if workers <= 1:
        yield from map(fn, items)
        return
    pool = ThreadPoolExecutor(workers, thread_name_prefix="pe-model")
    try:
        for future in [pool.submit(fn, item) for item in items]:
            yield future.result()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
