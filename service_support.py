import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class AcceptedWithBody(Exception):
    """Raised when a request is accepted but cannot complete yet (HTTP 202)."""

    def __init__(self, body):
        super().__init__('accepted but pending')
        self.body = body


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def identifier(kind, *parts):
    digest = hashlib.sha256(canonical(parts).encode('ascii')).hexdigest()
    return f'{kind}-{digest}'


def is_text(value):
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        return False
    return True


def require_fields(data, *fields):
    if not isinstance(data, dict) or set(data) != set(fields):
        raise ApiError(422, 'expected fields: ' + ', '.join(fields))


def require_text(data, *fields):
    for field in fields:
        if not is_text(data[field]):
            raise ApiError(422, f'{field} must be a nonempty string')


def connect(path):
    return sqlite3.connect(path, timeout=10, isolation_level=None)


@contextmanager
def transaction(db):
    db.execute('BEGIN IMMEDIATE')
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize_database(path, *initializers):
    db = connect(path)
    try:
        with transaction(db):
            for initialize in initializers:
                initialize(db)
    except BaseException:
        db.close()
        raise
    return db


def _reject_constant(text):
    raise ValueError(f'invalid JSON constant: {text}')


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key}')
        result[key] = value
    return result


def build_json_handler(path, post, get=None):
    class JsonHandler(BaseHTTPRequestHandler):
        def read_payload(self):
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if length <= 0:
                    raise ValueError('missing body')
                data = self.rfile.read(length)
                if len(data) != length:
                    raise ValueError('incomplete body')
                return json.loads(data.decode('utf-8'), parse_constant=_reject_constant,
                                  object_pairs_hook=_unique_object)
            except (ValueError, RecursionError) as error:
                raise ApiError(422, 'invalid JSON body') from error

        def send_result(self, status, result):
            body = canonical(result).encode('ascii')
            try:
                self.send_response(status)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

        def do_POST(self):
            try:
                route = urlsplit(self.path).path
                data = self.read_payload()
                with closing(connect(path)) as db, transaction(db):
                    result = post(db, route, data)
            except AcceptedWithBody as accepted:
                self.send_result(202, accepted.body)
            except ApiError as error:
                self.send_result(error.status, {'error': str(error)})
            else:
                self.send_result(200, result)

        def do_GET(self):
            try:
                if get is None:
                    raise ApiError(404, 'unknown route')
                route = urlsplit(self.path).path
                with closing(connect(path)) as db:
                    result = get(db, route)
            except ApiError as error:
                self.send_result(error.status, {'error': str(error)})
            else:
                self.send_result(200, result)

    return JsonHandler
