"""The steps of a referral run. Each takes the job's id and returns nothing: what it read or found is in the database,
never in Temporal. Its errors reach Temporal as a type and a fixed message, because an error's own message can hold a
page's text."""

import contextvars
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, wait
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from threading import Thread
from uuid import UUID

import psycopg
from genai_prices import Usage, calc_price
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelHTTPError,
    ModelQuotaExceededError,
    ModelRequestRejectedError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
    UserError,
)
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import UsageLimits
from temporalio import activity
from temporalio.exceptions import ApplicationError, CancelledError

from agents.intake import jobs, pdf
from agents.intake.agent import Result, run_event
from agents.intake.hosted import store
from agents.intake.models import Event
from agents.intake.ready import Deps, Ehr

PRICED_MODEL = 'gpt-6.1-terra'  # the one the hosted server uses, on OpenAI's API
REQUEST_SECONDS = 120
MAX_REQUESTS = 8
MAX_OUTPUT_TOKENS = 4_000  # a request, reasoning included
MAX_INPUT_TOKENS = 20_000  # a request. The longest fax starts at about 5,000, and each turn adds to it.
# The input limit is checked once a request is answered, so the last one can pass it by what one turn adds: the model's
# output, and an allowance for what its tool calls returned.
MAX_TURN_TOKENS = MAX_OUTPUT_TOKENS + 8_000

LIMITS = UsageLimits(request_limit=MAX_REQUESTS, per_request_input_tokens_limit=MAX_INPUT_TOKENS)
SETTINGS = ModelSettings(request_timeout=REQUEST_SECONDS, timeout=REQUEST_SECONDS, max_retries=0,
                         max_tokens=MAX_OUTPUT_TOKENS)
TRY_LATER = {408, 409, 429}  # the 4xx answers that another try can change
WAIT_S = 60  # for room in a busy page's budget, and for the database when an answer is paid for
RETRY_S = 3
FAILED = {'read': 'The fax could not be read.', 'agent': 'The referral could not be checked.'}
FAILED_OTHERWISE = 'The run could not be finished.'


def price(input_tokens: int, output_tokens: int) -> float:
    """The most OpenAI can charge for these tokens: all input at the price of writing it to the cache."""
    usage = Usage(input_tokens=input_tokens, cache_write_tokens=input_tokens, output_tokens=output_tokens)
    return float(calc_price(usage, PRICED_MODEL, provider_id='openai').total_price)


RUN_RESERVE_USD = MAX_REQUESTS * price(MAX_INPUT_TOKENS, MAX_OUTPUT_TOKENS) + price(MAX_TURN_TOKENS, 0)


def _settings(model: Model | str) -> ModelSettings:
    """The Codex login (local use, nothing billed) is not among the services Pydantic AI lists as taking max_tokens."""
    codex = isinstance(model, str) and model.startswith('openai-codex:')
    return ModelSettings(**{k: v for k, v in SETTINGS.items() if not (codex and k == 'max_tokens')})


def _permanent(error: Exception) -> bool:
    """Whether another try would end the same way, or, for an answer the agent's checks refused, only cost more: the
    terminal doesn't try again either."""
    if isinstance(error, (ModelRequestRejectedError, ModelQuotaExceededError)):
        return True
    if isinstance(error, ModelHTTPError):
        return error.status_code < 500 and error.status_code not in TRY_LATER
    if isinstance(error, ModelAPIError):  # no connection, a timeout, or an unreadable response
        return False
    return isinstance(error, (UnexpectedModelBehavior, UsageLimitExceeded, UserError))


@contextmanager
def _hidden_errors() -> Iterator[None]:
    """Replace any error by one that names only its type."""
    try:
        yield
    except (ApplicationError, CancelledError):  # ours, with fixed messages
        raise
    except Exception as e:
        raise ApplicationError('The step failed.', type=type(e).__name__, non_retryable=_permanent(e)) from None


def _refusal(kind: str) -> ApplicationError:
    return ApplicationError('The step was refused.', type=kind, non_retryable=True)


def _watch(call: Callable[[UUID], None], job_id: str) -> None:
    """Run `call` in a thread of its own, and send heartbeats until it ends. Nothing can interrupt a model request, so
    when this activity is cancelled (its worker is closing, or Temporal gave up on it) the call is left behind. If the
    process lives on, it still saves its result and its cost."""
    done = Future()

    def run() -> None:
        try:
            done.set_result(call(UUID(job_id)))
        except BaseException as e:
            done.set_exception(e)

    Thread(target=contextvars.copy_context().run, args=(run,), daemon=True).start()
    while not wait([done], timeout=1).done:
        activity.heartbeat()  # run.py has the SDK pass one on every 10 s
        if activity.is_cancelled():
            raise CancelledError('Cancelled')
    done.result()


def _active_job(conn: psycopg.Connection, job_id: UUID) -> dict:
    """The job, if it can still run. Temporal forgets an old workflow's id, so a late second call could start again."""
    job = store.get_active(conn, job_id)
    if job is None:
        raise _refusal('JobEnded')
    return job


class Activities:
    """`connect` opens a database connection. Runs share this object, so give `model` by name: each run then opens its
    own HTTP client, which can't be shared between their event loops."""

    def __init__(self, connect: Callable[[], psycopg.Connection], ehr: Ehr, model: Model | str):
        self._connect, self._ehr, self._model = connect, ehr, model

    # Without no_thread_cancel_exception, Temporal raises an error in the middle of whatever a cancelled step is doing.
    @activity.defn(no_thread_cancel_exception=True)
    def read(self, job_id: str) -> None:
        with _hidden_errors():
            _watch(self._read, job_id)

    @activity.defn(no_thread_cancel_exception=True)
    def agent(self, job_id: str) -> None:
        with _hidden_errors():
            _watch(self._agent, job_id)

    @activity.defn(no_thread_cancel_exception=True)
    def finish(self, job_id: str) -> None:
        with _hidden_errors(), self._connect() as conn:
            store.begin_step(conn, UUID(job_id), 'finish')
            steps = {step['step']: step['output'] for step in store.get_run(conn, UUID(job_id))['steps']}
            store.finish(conn, UUID(job_id), steps['agent'])  # False if an earlier attempt got this far
            store.end_step(conn, UUID(job_id), 'finish', {})

    @activity.defn(no_thread_cancel_exception=True)
    def fail(self, job_id: str) -> None:
        """Fail the job unless it has ended, which it has if the step gave a reason of its own."""
        with _hidden_errors(), self._connect() as conn:
            job = store.get_run(conn, UUID(job_id))
            if job is not None:
                store.fail(conn, UUID(job_id), FAILED.get(job['current_step'], FAILED_OTHERWISE))

    def _read(self, job_id: UUID) -> None:
        with self._connect() as conn:
            job = _active_job(conn, job_id)
            if store.begin_step(conn, job_id, 'read') is not None:
                return
        path = Path(job['pdf_path'])
        if pdf.sha256(path) != job['pdf_sha256']:
            raise _refusal('PdfChanged')
        with pdf.PDFIUM:  # it isn't thread-safe, and other runs read faxes in this process
            event = pdf.load_event(path)
        with self._connect() as conn:
            store.set_event(conn, job_id, event)
            store.end_step(conn, job_id, 'read', {})

    def _agent(self, job_id: UUID) -> None:
        with self._connect() as conn:
            job = _active_job(conn, job_id)
            if store.begin_step(conn, job_id, 'agent') is not None:
                return  # paid for already
        reservation = self._reserve(job_id, job['visitor'])
        # If this raises, the reservation stands: OpenAI may have billed the request.
        result = run_event(Event.model_validate(job['event']), Deps(ehr=self._ehr), self._model,
                           _settings(self._model), LIMITS)
        self._save(job_id, reservation, result)

    def _reserve(self, job_id: UUID, visitor: str) -> int:
        """Set the run's money aside. While the page is only busy, wait for room, with no connection open."""
        give_up = time.monotonic() + WAIT_S
        while True:
            if activity.is_cancelled():  # `_watch` has left, and another attempt may be paying
                raise CancelledError('Cancelled')
            with self._connect() as conn:
                _active_job(conn, job_id)  # it could have been ended meanwhile
                try:
                    return store.reserve(conn, visitor, 'run', RUN_RESERVE_USD)
                except store.LimitReached as e:
                    if not isinstance(e, store.Busy) or time.monotonic() >= give_up:
                        store.fail(conn, job_id, str(e))
                        raise _refusal('LimitReached') from None
            time.sleep(RETRY_S)

    def _save(self, job_id: UUID, reservation: int, result: Result) -> None:
        """Keep trying while the database is away: the answer is paid for. Saving it twice changes nothing."""
        give_up = time.monotonic() + WAIT_S
        while True:
            try:
                with self._connect() as conn:  # a new one: the first could have died while the model was thinking
                    store.end_step(conn, job_id, 'agent', asdict(result), result.cost_usd)
                    return store.settle(conn, reservation, result.cost_usd)
            except (jobs.Unavailable, psycopg.OperationalError):
                if time.monotonic() >= give_up:
                    raise
            time.sleep(RETRY_S)
