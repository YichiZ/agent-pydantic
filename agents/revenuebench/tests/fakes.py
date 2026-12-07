from harbor.environments.base import ExecResult


class FakeEnvironment:
    """Stands in for a Harbor environment: records each exec call and returns a canned result or raises."""

    def __init__(self, result: ExecResult | None = None, error: BaseException | None = None):
        self.result = result or ExecResult(stdout='', stderr='', return_code=0)
        self.error = error
        self.calls: list[dict] = []

    async def exec(self, command, cwd=None, env=None, timeout_sec=None, user=None) -> ExecResult:
        self.calls.append({'command': command, 'cwd': cwd, 'env': env, 'timeout_sec': timeout_sec, 'user': user})
        if self.error:
            raise self.error
        return self.result
