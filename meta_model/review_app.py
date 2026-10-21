"""
The review, as an HTML window: what the meta model corrected, what needs you,
and the checks -- the review page of every project.

    review_app.show_review(project, filenames)    # how the pipeline opens it

Choosing the datasets and running the models stay where they were (the
chooser and the VS Code terminal); this window opens when the run ends.
Where no window can open at all, the review workbook is the review: its
path is printed.

  Review   the review window's work (review_session.py): the corrections
           written automatically, what needs you -- one entry per distinct
           error, answered once for every dataset it affects -- each change
           marked word by word, and Save
  Report   the review page of any project (review_html.py): verdict, action
           list, provider message, the checklist, every change

How it works: a small web server on this computer only (127.0.0.1, a port
of its own, a secret key in the address so no other page can talk to it)
serves the page (meta_model/review_app_page/) and does the work; the page asks
it for what changed.  The window is pywebview's when that is installed
(pip install pywebview), else a Microsoft Edge app window, else the default
browser (REVIEW_WINDOW).  Closing it while a scan or a save is still going
on lets that work finish first.

Author: Andreas Giakoumatos
Last Updated: 2026-10-15
"""

import os
import sys
import json
import time
import ctypes
import secrets
import tempfile
import threading
import traceback
import mimetypes
import subprocess
import webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = HERE
while not os.path.isfile(os.path.join(_ROOT, 'config_new_datasets.py')):
    _ROOT = os.path.dirname(_ROOT)
for _path in (HERE, _ROOT):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import config_new_datasets as cfg        # noqa: E402

STATIC_DIR = os.path.join(HERE, 'review_app_page')
OUTPUT_ROOT = os.path.join(cfg.BASE_DIR, 'output')
LONG_POLL = 20.0            # seconds a request waits for something new
_TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css',
          '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png',
          '.ico': 'image/x-icon'}


class AppUnavailable(Exception):
    """The window could not open."""


# ── The output, kept for the Activity panel ─────────────────────────────────

class LogBuffer:
    """Every line printed while the window is open, numbered from the start."""

    LIMIT = 20000

    def __init__(self):
        self._cond = threading.Condition()
        self.lines: list = []
        self.first = 0
        self.partial = ''

    @property
    def end(self) -> int:
        return self.first + len(self.lines)

    def feed(self, text: str) -> None:
        with self._cond:
            parts = (self.partial + text).split('\n')
            self.partial = parts.pop()
            for line in parts:
                pieces = [p for p in line.split('\r') if p]
                self.lines.append(pieces[-1] if pieces else '')
            if len(self.lines) > self.LIMIT:
                drop = len(self.lines) - self.LIMIT
                del self.lines[:drop]
                self.first += drop
            self._cond.notify_all()

    def wait(self, index: int, timeout: float) -> None:
        with self._cond:
            if self.end <= index:
                self._cond.wait(timeout)

    def since(self, index: int, limit: int = 5000) -> tuple:
        with self._cond:
            start = max(index, self.first, self.end - limit)
            return self.lines[start - self.first:], self.end


class Tee:
    """sys.stdout / sys.stderr: to the console as before, and to the page."""

    def __init__(self, stream, buffer: LogBuffer):
        self._stream, self._buffer = stream, buffer

    def write(self, text) -> int:
        text = str(text)
        if self._stream is not None:
            try:
                self._stream.write(text)
            except Exception:
                pass
        self._buffer.feed(text)
        return len(text)

    def flush(self) -> None:
        if self._stream is not None:
            try:
                self._stream.flush()
            except Exception:
                pass

    def isatty(self) -> bool:
        return False

    @property
    def encoding(self) -> str:
        return getattr(self._stream, 'encoding', None) or 'utf-8'

    def reconfigure(self, **kwargs) -> None:
        if self._stream is not None and hasattr(self._stream, 'reconfigure'):
            self._stream.reconfigure(**kwargs)

    def __getattr__(self, name):
        if self._stream is None:
            raise AttributeError(name)
        return getattr(self._stream, name)


# ── Projects and files ──────────────────────────────────────────────────────

def clean_project(name) -> str:
    """A project name that stays inside output/."""
    text = str(name or '').strip()
    if not text or text in ('.', '..') or any(c in text for c in '<>:"/\\|?*') or len(text) > 200:
        raise ValueError(f'"{text}" is not a project name.')
    return text


def review_workbook(project: str) -> str:
    """output/<project>/review/<project> review.xlsx."""
    return os.path.join(cfg.review_dir(os.path.join(OUTPUT_ROOT, project)),
                        project + cfg.REVIEW_SUFFIX)


def output_projects() -> list:
    """Projects with a folder under output/, and when each was last reviewed."""
    out = []
    if not os.path.isdir(OUTPUT_ROOT):
        return out
    for name in sorted(os.listdir(OUTPUT_ROOT), key=str.lower):
        folder = os.path.join(OUTPUT_ROOT, name)
        if not os.path.isdir(folder) or name.startswith('_') or name == cfg.META_OUTPUT_DIRNAME:
            continue
        review = review_workbook(name)
        out.append({'name': name, 'review': os.path.getmtime(review) if os.path.isfile(review) else None})
    return out


def open_in_windows(what: str, project: str) -> str:
    """Open a project's review workbook, review page or folder with the
    program Windows uses for it."""
    project = clean_project(project)
    if what == 'workbook':
        path = review_workbook(project)
    elif what == 'page':
        import review_html
        path = review_html.ensure_report(project) or ''
    elif what == 'folder':
        path = os.path.join(OUTPUT_ROOT, project)
    else:
        raise ValueError(f'Nothing called {what!r} to open.')
    if not path or not os.path.exists(path):
        raise FileNotFoundError(f'No review of {project!r} yet: it is written when its '
                                f'datasets are scanned.')
    os.startfile(path)
    return path


# ── The window's state ──────────────────────────────────────────────────────

class App:
    def __init__(self, title: str = 'Review'):
        self.title = title
        self.token = secrets.token_urlsafe(24)
        self.log = LogBuffer()
        self._session = None
        self._session_lock = threading.Lock()
        self._session_ready = threading.Event()
        self.last_seen = 0.0
        self.bye_at = 0.0
        self.port = 0

    @property
    def session(self):
        with self._session_lock:
            if self._session is None:
                import review_session
                self._session = review_session.ReviewSession()
                self._session.use_project(review_session.ALL)
                self._session_ready.set()
            return self._session

    def open_review(self, project: str, filenames=None, history=False, scan=True) -> None:
        """Start on these datasets -- the run's, or the chooser's -- and scan them."""
        import review_session
        session = self.session
        session.preselect(project, filenames)
        if history:
            session.show_history(project, filenames)
        if scan:
            try:
                session.scan()
            except (review_session.Busy, ValueError) as exc:
                print(f'  Review: {exc}')

    def busy_reason(self) -> str:
        session = self._session
        if session is None:
            return ''
        if session.busy:
            return 'The review is scanning or saving.'
        if session.unsaved:
            return 'Ticked corrections or typed answers are not saved yet.'
        return ''

    def touch(self) -> None:
        self.last_seen = time.monotonic()

    def wait_until_closed(self) -> None:
        """For a browser window: until the page says goodbye, or goes silent."""
        while not self.last_seen:
            time.sleep(0.4)
        while True:
            time.sleep(0.8)
            now = time.monotonic()
            if self.bye_at and self.last_seen <= self.bye_at and now - self.bye_at > 4:
                return              # closed, not reloaded
            if now - self.last_seen > 180:
                return              # no page has asked anything for 3 minutes

    def finish(self) -> None:
        """Let a scan, a save or a review workbook being written end first."""
        session = self._session
        if session is not None and (session.busy or session.writing_review):
            print('  Finishing the review work in progress...')
            while session.busy or session.writing_review:
                time.sleep(0.5)


# ── HTTP ────────────────────────────────────────────────────────────────────

class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def make_handler(app: App):
    routes = {}

    def route(method, path):
        def register(fn):
            routes[(method, path)] = fn
            return fn
        return register

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        server_version = 'ReviewApp/1'

        def log_message(self, *_args):          # quiet: the console is for the run
            pass

        def do_GET(self):
            self._dispatch('GET')

        def do_POST(self):
            self._dispatch('POST')

        def _send(self, status, body: bytes, kind: str):
            try:
                self.send_response(status)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def _json(self, data, status=200):
            self._send(status, json.dumps(data, ensure_ascii=False, default=str).encode('utf-8'),
                       'application/json; charset=utf-8')

        def body(self) -> dict:
            length = int(self.headers.get('Content-Length') or 0)
            if length > 10 * 1024 * 1024:
                raise ApiError('The request is too large.', 413)
            raw = self.rfile.read(length) if length else b''
            if not raw:
                return {}
            try:
                data = json.loads(raw.decode('utf-8'))
            except ValueError:
                raise ApiError('The request is not valid JSON.')
            return data if isinstance(data, dict) else {}

        def _static(self, name):
            path = os.path.normpath(os.path.join(STATIC_DIR, name))
            if not path.startswith(STATIC_DIR + os.sep) or not os.path.isfile(path):
                return self._json({'error': 'not found'}, 404)
            # Fixed, not from the Windows registry: a machine mapping .js to
            # text/plain would otherwise get a page whose script never runs.
            kind = (_TYPES.get(os.path.splitext(path)[1].lower())
                    or mimetypes.guess_type(path)[0] or 'application/octet-stream')
            if kind.startswith('text/'):
                kind += '; charset=utf-8'
            with open(path, 'rb') as fh:
                self._send(200, fh.read(), kind)

        def _allowed(self, query) -> bool:
            # Only this computer, by the address it was given (no other
            # site's page can reach it by a borrowed name) ...
            host = (self.headers.get('Host') or '').lower()
            if host not in (f'127.0.0.1:{app.port}', f'localhost:{app.port}'):
                return False
            # ... and only the page that holds the key.
            given = self.headers.get('X-Token') or (query.get('t') or [''])[0]
            return secrets.compare_digest(str(given), app.token)

        def _dispatch(self, method):
            url = urlparse(self.path)
            query = parse_qs(url.query)
            path = url.path
            # When a request starts, not when it ends: the page's goodbye
            # must be the last thing it was heard to say.
            app.touch()
            try:
                if method == 'GET' and path in ('/', '/index.html'):
                    return self._static('index.html')
                if method == 'GET' and path.startswith('/static/'):
                    return self._static(path[len('/static/'):])
                if method == 'GET' and path == '/favicon.ico':
                    return self._send(204, b'', 'image/x-icon')
                if not self._allowed(query):
                    return self._json({'error': 'not allowed'}, 403)
                if method == 'GET' and path.startswith('/report/'):
                    return self._report(unquote(path[len('/report/'):]))
                handler = routes.get((method, path))
                if handler is None:
                    return self._json({'error': f'no {method} {path}'}, 404)
                result = handler(self, query)
                if result is not None:
                    self._json(result)
            except ApiError as exc:
                self._json({'error': str(exc)}, exc.status)
            except (ValueError, KeyError, FileNotFoundError) as exc:
                self._json({'error': str(exc).strip('"\'')}, 400)
            except Exception as exc:
                if exc.__class__.__name__ == 'Busy':
                    return self._json({'error': str(exc)}, 409)
                traceback.print_exc()
                self._json({'error': f'{exc.__class__.__name__}: {exc}'}, 500)

        def _report(self, project):
            import review_html
            path = review_html.ensure_report(clean_project(project))
            if not path:
                page = ('<!doctype html><meta charset="utf-8"><body style="font:15px system-ui;'
                        'padding:40px;color:#5a6370">No review for this project yet: it is '
                        'written when its datasets are scanned.</body>')
                return self._send(200, page.encode('utf-8'), 'text/html; charset=utf-8')
            with open(path, 'rb') as fh:
                self._send(200, fh.read(), 'text/html; charset=utf-8')

    def arg(query, name, default=''):
        return (query.get(name) or [default])[0]

    @route('GET', '/api/boot')
    def boot(handler, query):
        return {'title': app.title, 'log_end': app.log.end, 'output_root': OUTPUT_ROOT}

    @route('GET', '/api/output')
    def outputs(handler, query):
        return {'projects': output_projects()}

    @route('GET', '/api/log')
    def log(handler, query):
        since = int(arg(query, 'since', '0') or 0)
        app.log.wait(since, LONG_POLL)
        lines, end = app.log.since(since)
        return {'lines': lines, 'from': end - len(lines), 'next': end, 'busy': app.busy_reason()}

    @route('POST', '/api/bye')
    def bye(handler, query):
        app.bye_at = time.monotonic()
        return {}

    @route('POST', '/api/open')
    def open_thing(handler, query):
        body = handler.body()
        return {'opened': open_in_windows(body.get('what', ''), body.get('project', ''))}

    @route('GET', '/api/review/state')
    def review_state(handler, query):
        seen = int(arg(query, 'v', '-1') or -1)
        if app._session is None:
            app._session_ready.wait(LONG_POLL)
            if app._session is None:
                return {'none': True, 'version': -1}
        session = app._session
        if session.version == seen:
            session.wait(seen, LONG_POLL)
        if session.version == seen:
            return {'same': True, 'version': seen}
        return session.snapshot()

    @route('GET', '/api/review/projects')
    def review_projects(handler, query):
        import review_session
        return {'projects': [review_session.ALL] + review_session.ReviewSession.projects()}

    @route('POST', '/api/review/project')
    def review_project(handler, query):
        app.session.use_project(handler.body().get('project') or '')
        return {}

    @route('POST', '/api/review/select')
    def review_select(handler, query):
        app.session.select(handler.body().get('paths') or [])
        return {}

    @route('POST', '/api/review/scan')
    def review_scan(handler, query):
        app.session.scan()
        return {}

    @route('POST', '/api/review/check')
    def review_check(handler, query):
        body = handler.body()
        app.session.set_checked(body.get('keys') or [], bool(body.get('value')))
        return {}

    @route('POST', '/api/review/edit')
    def review_edit(handler, query):
        body = handler.body()
        return {'note': app.session.edit_after(body.get('key', ''), body.get('text', ''))}

    @route('POST', '/api/review/answer')
    def review_answer(handler, query):
        body = handler.body()
        app.session.set_answer(body.get('keys') or [], body.get('value', ''))
        return {}

    @route('POST', '/api/review/answers')
    def review_answers(handler, query):
        answers = handler.body().get('answers') or {}
        app.session.set_answers({str(k): v for k, v in answers.items()})
        return {}

    @route('GET', '/api/review/pending')
    def review_pending(handler, query):
        return app.session.pending()

    @route('POST', '/api/review/save')
    def review_save(handler, query):
        app.session.save()
        return {}

    # A dataset edited as in Excel: what it holds, and your edits to it.
    @route('GET', '/api/review/dataset')
    def review_dataset(handler, query):
        return app.session.dataset_view(arg(query, 'path'))

    @route('POST', '/api/review/dataset/save')
    def review_dataset_save(handler, query):
        body = handler.body()
        return app.session.save_dataset_edits(str(body.get('path', '')), body.get('edits') or [])

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # A page closed or reloaded drops its open requests: not an error
        # worth a stack trace in the console.
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def make_server(app: App) -> ThreadingHTTPServer:
    server = _Server(('127.0.0.1', 0), make_handler(app))
    app.port = server.server_address[1]
    return server


# ── The window ──────────────────────────────────────────────────────────────

def _ask(title: str, message: str) -> bool:
    """Yes / No, as a Windows message box (any thread, on top)."""
    try:
        flags = 0x04 | 0x30 | 0x40000 | 0x10000     # YESNO, WARNING, TOPMOST, SETFOREGROUND
        return ctypes.windll.user32.MessageBoxW(None, message, title, flags) == 6
    except Exception:
        return True


def _open_webview(app: App, url: str) -> bool:
    """Its own window (pywebview).  Returns when it is closed; False when
    pywebview is not installed or cannot open."""
    try:
        import webview
    except ImportError:
        return False
    try:
        width, height = 1400, 900
        try:
            screen = webview.screens[0]
            width, height = min(width, int(screen.width * 0.92)), min(height, int(screen.height * 0.88))
        except Exception:
            pass
        window = webview.create_window(app.title, url, width=width, height=height,
                                       min_size=(900, 600), text_select=True,
                                       background_color='#F4F5F7')

        def on_closing():
            reason = app.busy_reason()
            if not reason:
                return True
            return _ask(app.title, f'{reason}\n\nClose the window anyway?\n\n'
                                   'Anything already written to disk stays written.')
        window.events.closing += on_closing
        storage = os.path.join(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir(),
                               'agri-lca-pipeline', 'review-window')
        os.makedirs(storage, exist_ok=True)
        webview.start(private_mode=False, storage_path=storage)
        return True
    except Exception as exc:
        print(f'  The review window (pywebview) could not open: {exc.__class__.__name__}: {exc}')
        return False


def _edge() -> str | None:
    for base in (os.environ.get('ProgramFiles(x86)'), os.environ.get('ProgramFiles'),
                 os.environ.get('LOCALAPPDATA')):
        if base:
            path = os.path.join(base, 'Microsoft', 'Edge', 'Application', 'msedge.exe')
            if os.path.isfile(path):
                return path
    return None


def _open_edge(url: str) -> bool:
    """A Microsoft Edge app window: no tabs, no address bar."""
    exe = _edge()
    if not exe:
        return False
    try:
        subprocess.Popen([exe, f'--app={url}', '--window-size=1400,900'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def launch_review(project: str | None = None, filenames=None, history: bool = False,
                  title: str | None = None, window: str | None = None) -> int:
    """
    Open the review window -- on `project`/`filenames`, scanned, when given --
    and return when it is closed (and any scan or save in it has finished).
    history: also list every correction already made to these datasets, as
    the pipeline does after a run.  Raises AppUnavailable when no window
    could be opened at all.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    app = App(title or (f'Review — {project}' if project else 'Review'))
    try:
        server = make_server(app)
    except OSError as exc:
        raise AppUnavailable(f'no local port: {exc}')
    threading.Thread(target=server.serve_forever, daemon=True, name='review-server').start()
    url = f'http://127.0.0.1:{app.port}/?t={app.token}'
    saved = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = Tee(saved[0], app.log), Tee(saved[1], app.log)
    try:
        if project:
            app.open_review(project, filenames, history=history)
        mode = (window or getattr(cfg, 'REVIEW_WINDOW', 'auto') or 'auto').lower()
        shown = False
        if mode in ('auto', 'webview'):
            shown = _open_webview(app, url)
        if not shown and mode in ('auto', 'webview', 'edge') and _open_edge(url):
            print(f'  The review is open in a Microsoft Edge window ({url}).')
            print('  Closing that window ends it.')
            app.wait_until_closed()
            shown = True
        if not shown and mode in ('auto', 'webview', 'edge', 'browser') and webbrowser.open(url):
            print(f'  The review is open in your browser: {url}')
            app.wait_until_closed()
            shown = True
        app.finish()
        if not shown:
            raise AppUnavailable('no window could be opened')
    finally:
        sys.stdout, sys.stderr = saved
        server.shutdown()
    return 0


def show_review(project: str | None = None, filenames=None) -> None:
    """The review window, opened on `project`/`filenames` and scanned, with
    every correction already made to these datasets -- how the pipeline, the
    re-check and the meta model open it.  Where no window can open, the
    review workbook is the review: its path is printed."""
    try:
        launch_review(project, filenames, history=bool(project))
    except AppUnavailable as exc:
        import review_html
        print(f'  The review window could not open ({exc}).')
        if project:
            print(f'  The review is in {review_html.workbook_path(project)}')


if __name__ == '__main__':
    # The review on its own: choose the project in the window.
    sys.exit(launch_review(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith('--')
                           else None))
