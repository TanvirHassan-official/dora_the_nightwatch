"""P4e: cache, parallel per-rule compile, 6 s deadline, fallback to previous rule with same id. 422 only as a last resort."""


async def compile_ruleset(ruleset: dict, previous, deadline: float):
    raise NotImplementedError
