import http.client
import json
import socket
import tempfile
from contextlib import ExitStack, closing
from copy import deepcopy
from dataclasses import dataclass
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread

from record.desk_http import build_desk_handler
from seat.site_http import build_site_handler


class ManualClock:
    def __init__(self):
        self.tick = 0

    def __call__(self):
        return self.tick

    def set(self, tick):
        if type(tick) is not int or tick < self.tick:
            raise ValueError('test ticks must be nondecreasing integers')
        self.tick = tick


class ReplyGate:
    def __init__(self):
        self.lock = Lock()
        self.path = None
        self.captured = None

    def hold(self, path):
        with self.lock:
            if self.path is not None or self.captured is not None:
                raise AssertionError('a response is already held')
            self.path = path

    def intercept(self, method, path, status, result):
        with self.lock:
            if method != 'POST' or path != self.path or status != 200:
                return False
            self.path = None
            self.captured = deepcopy(result)
            return True

    def take(self):
        with self.lock:
            if self.captured is None:
                raise AssertionError('no committed response was captured')
            result = self.captured
            self.captured = None
            return result


@dataclass(frozen=True)
class DeferredPost:
    endpoint: 'Endpoint'
    path: str
    payload: dict

    def deliver(self, expected=200):
        return self.endpoint.post(self.path, deepcopy(self.payload), expected)


class Endpoint:
    def __init__(self, handler_factory):
        self.handler_factory = handler_factory
        self.server = None
        self.thread = None
        self.gate = ReplyGate()

    def start(self):
        if self.server is not None:
            raise RuntimeError('endpoint is already running')
        handler = self.handler_factory()
        gate = self.gate

        class ObservedHandler(handler):
            def log_message(self, format, *args):
                return

            def send_result(self, status, result):
                if gate.intercept(self.command, self.path, status, result):
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_WR)
                    return
                super().send_result(status, result)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), ObservedHandler)
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01},
                             daemon=True)
        self.thread.start()
        return self

    def stop(self):
        if self.server is None:
            return
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            raise RuntimeError('HTTP fixture failed to stop')
        self.server = None
        self.thread = None

    def reopen(self):
        self.stop()
        return self.start()

    def _request(self, method, path, payload=None):
        if self.server is None:
            raise RuntimeError('endpoint is stopped')
        body = None if payload is None else json.dumps(payload).encode('utf-8')
        with closing(http.client.HTTPConnection('127.0.0.1', self.server.server_port,
                                                timeout=5)) as connection:
            connection.request(method, path, body=body, headers={'Content-Type': 'application/json'})
            with connection.getresponse() as response:
                return response.status, json.load(response)

    def _expect(self, method, path, payload, expected):
        status, response = self._request(method, path, payload)
        if status != expected:
            raise AssertionError(f'{method} {path}: expected {expected}, got {status}: {response}')
        return response

    def post(self, path, payload, expected=200):
        return self._expect('POST', path, payload, expected)

    def get(self, path, expected=200):
        return self._expect('GET', path, None, expected)

    def defer(self, path, payload):
        return DeferredPost(self, path, deepcopy(payload))

    def post_losing_reply(self, path, payload):
        self.gate.hold(path)
        try:
            self._request('POST', path, payload)
        except http.client.RemoteDisconnected:
            return self.gate.take()
        raise AssertionError(f'{path}: request received a response instead of losing it')


def make_draft(round_id='Q17', a=(('opening', 7), ('rebuttal', 4)),
               b=(('opening', 5), ('rebuttal', 6))):
    return {'round_id': round_id, 'seats': {
        seat: [{'segment_id': segment_id, 'seconds': seconds} for segment_id, seconds in rules]
        for seat, rules in (('A', a), ('B', b))
    }}


def operation(round_id, segment_id, operation_id, action=None):
    data = {'round_id': round_id, 'segment_id': segment_id, 'operation_id': operation_id}
    if action is not None:
        data['action'] = action
    return data


class Match:
    def __enter__(self):
        self.stack = ExitStack()
        try:
            self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
            self.clocks = {seat: ManualClock() for seat in ('A', 'B')}
            self.desk = self._endpoint(partial(build_desk_handler, self.root / 'desk.sqlite3'))
            self.sites = {
                seat: self._endpoint(partial(build_site_handler, self.root / f'{seat}.sqlite3',
                                             seat, self.clocks[seat]))
                for seat in ('A', 'B')
            }
        except BaseException:
            self.stack.close()
            raise
        return self

    def __exit__(self, *exc):
        return self.stack.__exit__(*exc)

    def _endpoint(self, factory):
        endpoint = Endpoint(factory)
        self.stack.callback(endpoint.stop)
        return endpoint.start()

    def second_desk(self):
        return self._endpoint(partial(build_desk_handler, self.root / 'second-desk.sqlite3'))

    def install(self, edition, seat):
        return self.sites[seat].post('/install', {'seat': seat, 'pack': edition['packs'][seat]})

    def open_round(self, draft):
        edition = self.desk.post('/rounds', draft)
        for seat in edition['seat_order']:
            self.install(edition, seat)
        return edition

    def finish(self, seat, round_id, segment_id, operation_id, expected=200):
        return self.sites[seat].post('/finish', operation(round_id, segment_id, operation_id), expected)

    def clock(self, seat, round_id, segment_id, operation_id, action, expected=200):
        return self.sites[seat].post('/clock', operation(round_id, segment_id, operation_id, action),
                                     expected)

    def submit(self, round_id, report, expected=200):
        return self.desk.post('/seat-reports', {'round_id': round_id, 'report': report}, expected)

    def seal(self, round_id, expected=200):
        return self.desk.post('/volumes', {'round_id': round_id}, expected)
