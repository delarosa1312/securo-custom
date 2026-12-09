"""An in-memory stand-in for the Redis commands the MCP proposal store uses (#159)."""


class FakeRedis:
    """The few commands the proposal store uses, with the semantics that matter (NX, delete)."""

    def __init__(self):
        self.data: dict[str, str] = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, nx=False, ex=None):
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    async def delete(self, key):
        self.data.pop(key, None)


async def call_like_an_external_client(send, arguments, *, external):
    """Run `send(arguments)` the way an external MCP client now has to apply: preview first, then the same
    arguments with the proposal id. Other calls go through as they are. The store lives for this one exchange."""
    from unittest.mock import patch

    if not (external and arguments.get("apply")):
        return await send(arguments)
    fake = FakeRedis()

    async def _get_redis():
        return fake

    with patch("app.core.redis.get_redis", _get_redis):
        preview = await send({k: v for k, v in arguments.items() if k != "apply"})
        return await send({**arguments, "proposal_id": preview["proposal_id"]})
