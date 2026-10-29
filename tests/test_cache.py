from app.cache import TTLCache


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_hit_then_expiry() -> None:
    clock = Clock()
    cache: TTLCache[str] = TTLCache(ttl_s=60, clock=clock)
    cache.set("a", "value")
    assert cache.get("a") == "value"
    clock.now += 59
    assert cache.get("a") == "value"
    clock.now += 1
    assert cache.get("a") is None


def test_miss() -> None:
    assert TTLCache(ttl_s=60).get("missing") is None


def test_zero_ttl_disables_caching() -> None:
    cache: TTLCache[str] = TTLCache(ttl_s=0)
    cache.set("a", "value")
    assert cache.get("a") is None


def test_oldest_entry_is_dropped_past_max_items() -> None:
    cache: TTLCache[int] = TTLCache(ttl_s=60, max_items=2)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.set("c", 3)
    assert (cache.get("a"), cache.get("b"), cache.get("c")) == (None, 2, 3)


def test_clear() -> None:
    cache: TTLCache[int] = TTLCache(ttl_s=60)
    cache.set("a", 1)
    cache.clear()
    assert cache.get("a") is None
