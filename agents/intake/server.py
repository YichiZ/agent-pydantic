"""Read-only API for the viewer: the referral jobs, their summaries with each quote located, and the page images.
Runs locally with no login, so it answers only requests addressed to this machine."""

import hashlib
from pathlib import Path
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pypdfium2 import PdfiumError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agents.intake import jobs
from agents.intake.citations import cite, split_title
from agents.intake.models import Page
from agents.intake.pdf import page_png

DIST = Path(__file__).parents[2] / 'web' / 'intake' / 'dist'


def error(status: int, message: str) -> JSONResponse:
    return JSONResponse({'error': message}, status)


def listed(job: dict) -> dict:
    title, action, _ = split_title(job['output_md'] or '')
    return {'id': job['id'], 'event_id': job['event_id'], 'source': job['event']['source'],
            'received_at': job['event']['received_at'], 'status': job['status'], 'decision': job['decision'],
            'title': title, 'action': action, 'error': job['error']}


def pdf_of(job: dict) -> bytes | None:
    """The PDF the job read, or None if it is gone or another file has taken its place."""
    try:
        pdf = Path(job['pdf_path']).read_bytes()
    except OSError:
        return None
    return pdf if hashlib.sha256(pdf).hexdigest() == job['pdf_sha256'] else None


def detailed(job: dict, root: str = '/api/jobs') -> dict:
    """`root` is where the job's page images are served."""
    event = job['event']
    pages = [Page.model_validate(page) for page in event['pages']]
    markdown, citations = None, []
    if job['output_md'] is not None:
        markdown, citations = cite(split_title(job['output_md'])[2], pages)
    has_pdf, version = pdf_of(job) is not None, job['pdf_sha256'][:12]  # a new PDF gets a new image URL
    return listed(job) | {
        'sender': event['sender'], 'recipient': event['recipient'], 'seconds': job['seconds'],
        'cost_usd': job['cost_usd'], 'started_at': job['started_at'],
        'markdown': markdown, 'citations': citations,
        'pages': [{'page': p.page, 'text': p.text,
                   'image_url': f'{root}/{job["id"]}/pages/{p.page}.png?v={version}' if has_pdf else None}
                  for p in pages]}


def draw_page(job: dict, number: int) -> bytes:
    """The page as a PNG, or a 404 that says what is missing."""
    pdf = pdf_of(job)
    try:
        image = page_png(pdf, number) if pdf else None
    except PdfiumError:
        pdf = None
    if pdf is None:
        raise HTTPException(404, "The referral's PDF is missing, changed or can't be read.")
    if image is None:
        raise HTTPException(404, 'The PDF has no such page.')
    return image


def find_job(job_id: UUID) -> dict:
    with jobs.connect() as conn:
        job = jobs.get_job(conn, job_id)
    if job is None:
        raise HTTPException(404, 'No such referral.')
    return job


def create_app(dist: Path = DIST) -> FastAPI:
    app = FastAPI(title='Intake viewer', openapi_url=None)
    # Without this, a web page could point its own domain at 127.0.0.1 and read the referrals.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost', '127.0.0.1'])

    @app.exception_handler(StarletteHTTPException)
    def http_error(_request: Request, e: StarletteHTTPException) -> JSONResponse:
        return error(e.status_code, e.detail)

    @app.exception_handler(RequestValidationError)
    def bad_id(_request: Request, _e: RequestValidationError) -> JSONResponse:
        return error(404, 'No such referral or page.')

    @app.exception_handler(jobs.Unavailable)
    def unavailable(_request: Request, e: jobs.Unavailable) -> JSONResponse:
        return error(503, f"The referral database can't be reached: {e}.")

    @app.exception_handler(psycopg.Error)
    def query_failed(_request: Request, e: psycopg.Error) -> JSONResponse:
        if isinstance(e, psycopg.errors.UndefinedTable):
            return error(503, 'No referrals recorded yet: run `python -m agents.intake run` first.')
        return error(503, "The referral database can't be reached.")  # its own message can name the server

    @app.get('/api/jobs')
    def list_jobs() -> list[dict]:
        with jobs.connect() as conn:
            return [listed(job) for job in jobs.list_jobs(conn)]

    @app.get('/api/jobs/{job_id}')
    def get_job(job_id: UUID) -> dict:
        return detailed(find_job(job_id))

    @app.get('/api/jobs/{job_id}/pages/{number}.png')
    def page_image(job_id: UUID, number: int) -> Response:
        return Response(draw_page(find_job(job_id), number), media_type='image/png')

    if dist.is_dir():
        app.mount('/', StaticFiles(directory=dist, html=True))
    return app


app = create_app()
