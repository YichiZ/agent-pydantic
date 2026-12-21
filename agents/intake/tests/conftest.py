import logfire
import pytest


@pytest.fixture(autouse=True, scope='session')
def logfire_off():
    """run_event opens a Logfire span; configure Logfire once, sending and printing nothing, so it doesn't warn."""
    logfire.configure(send_to_logfire=False, console=False)
