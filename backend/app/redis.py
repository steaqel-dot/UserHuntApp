from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.config import get_settings

_pool: ArqRedis | None = None


def redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(get_settings().redis_url)


async def get_redis() -> ArqRedis:
    """Shared Redis connection (also an arq job queue client)."""
    global _pool
    if _pool is None:
        _pool = await create_pool(redis_settings(), default_queue_name=QUEUE_FAST)
    return _pool


async def close_redis():
    global _pool
    if _pool is not None:
        await _pool.aclose()
    _pool = None


QUEUE_FAST = 'uh:fast'  # manual checks (user is waiting)
QUEUE_SLOW = 'uh:slow'  # search jobs
