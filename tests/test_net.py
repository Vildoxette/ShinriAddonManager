"""Lecture réseau : essayée pour de vrai, sur un petit serveur local."""

from __future__ import annotations

import http.server
import threading
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QThread  # noqa: E402

from shinri_addon_manager.core.errors import NetworkError, OperationCancelled  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken  # noqa: E402
from shinri_addon_manager.gui import net  # noqa: E402

from .test_gui import qapp  # noqa: E402, F401

pytestmark = pytest.mark.gui

PACKAGE = bytes(range(256)) * 4000
THIRD = len(PACKAGE) // 3 + 1


class _Handler(http.server.BaseHTTPRequestHandler):
    seen: list[tuple[str, str]] = []
    ranges: list[str | None] = []

    def log_message(self, *args) -> None:
        pass

    def _send(self, status: int, body: bytes = b"", **headers: str) -> None:
        self.send_response(status)
        for name, value in {"Content-Length": str(len(body)), **headers}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        _Handler.seen.append((self.path, self.headers.get("User-Agent", "")))
        name = self.path.strip("/")
        if name.startswith("page"):
            self._send(200, f"Page « {name} »".encode(), **{"Set-Cookie": "suivi=1"})
        elif name.isdigit():
            self._send(int(name), b"erreur")
        elif name == "redirige":
            self._send(302, Location="/page-finale")
        elif name == "ailleurs":
            self._send(302, Location="http://localhost:9/vol")
        elif name == "cookie":
            self._send(200, self.headers.get("Cookie", "aucun").encode())
        elif name == "enorme":
            self._send(200, b"x" * 300_000)
        elif name == "lent":
            time.sleep(3)
            self._send(200)
        elif name == "paquet":
            self._send(200, PACKAGE)
        elif name == "paquet-deplace":
            self._send(302, Location="/paquet")
        elif name == "tourne-en-rond":
            self._send(302, Location="/tourne-en-rond")
        elif name.startswith("coupure"):  # la connexion tombe après un tiers du fichier
            wanted = self.headers.get("Range")
            _Handler.ranges.append(wanted)
            start = int(wanted.removeprefix("bytes=").rstrip("-")) if wanted and name != "coupure-sans-reprise" else 0
            self.send_response(206 if start else 200)
            if start:
                self.send_header("Content-Range", f"bytes {start}-{len(PACKAGE) - 1}/{len(PACKAGE)}")
            self.send_header("Content-Length", str(len(PACKAGE) - start))
            self.end_headers()
            self.wfile.write(PACKAGE[start : start + (THIRD if name != "coupure-totale" or not start else 0)])
            self.wfile.flush()
            self.connection.close()


@pytest.fixture(scope="module")
def site():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    server.handle_error = lambda *args: None  # connexions coupées exprès par les tests
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


class _Thread(QThread):
    def __init__(self, call) -> None:
        super().__init__()
        self.call, self.result, self.error = call, None, None

    def run(self) -> None:
        try:
            self.result = self.call()
        except Exception as exc:  # noqa: BLE001
            self.error = exc


def in_thread(call):
    """Comme dans le logiciel : le réseau n'est lu que depuis un thread de travail."""
    thread = _Thread(call)
    thread.start()
    assert thread.wait(30000)
    if thread.error is not None:
        raise thread.error
    return thread.result


def test_pages_are_read_in_parallel_and_errors_kept_apart(qapp, site):
    urls = [f"{site}/page{i}" for i in range(10)] + [f"{site}/500", f"{site}/404", f"{site}/redirige"]
    answers = in_thread(lambda: net.fetch_pages(urls))
    assert set(answers) == set(urls)
    assert answers[f"{site}/page7"] == "Page « page7 »" and answers[f"{site}/redirige"] == "Page « page-finale »"
    assert (answers[f"{site}/500"].status, answers[f"{site}/404"].status) == (500, 404)
    assert "ShinriAddonManager/" in _Handler.seen[-1][1]


def test_redirection_to_another_site_is_refused(qapp, site):
    answer = in_thread(lambda: net.fetch_pages([f"{site}/ailleurs"]))[f"{site}/ailleurs"]
    assert isinstance(answer, NetworkError)


def test_no_cookie_is_kept_between_two_reads(qapp, site):
    in_thread(lambda: net.fetch_pages([f"{site}/page-qui-suit"]))
    assert in_thread(lambda: net.fetch_pages([f"{site}/cookie"])) == {f"{site}/cookie": "aucun"}


def test_no_connection_stops_everything_at_once(qapp):
    urls = [f"http://127.0.0.1:9/{i}" for i in range(20)]
    start = time.monotonic()
    answers = in_thread(lambda: net.fetch_pages(urls))
    assert set(answers) == set(urls) and all(a.status is None for a in answers.values())
    assert answers[urls[0]].message == "Connexion impossible." and time.monotonic() - start < 10


def test_reading_can_be_cancelled(qapp, site):
    token = CancelToken()
    threading.Timer(0.2, token.cancel).start()
    start = time.monotonic()
    with pytest.raises(OperationCancelled):
        in_thread(lambda: net.fetch_pages([f"{site}/lent"], token))
    assert time.monotonic() - start < 2


def test_silent_server_and_huge_page_are_given_up(qapp, site, monkeypatch):
    monkeypatch.setattr(net, "STALL_TIMEOUT_MS", 300)
    answer = in_thread(lambda: net.fetch_pages([f"{site}/lent"]))[f"{site}/lent"]
    assert isinstance(answer, NetworkError) and answer.status is None
    monkeypatch.setattr(net, "MAX_BYTES", 1000)
    assert isinstance(in_thread(lambda: net.fetch_pages([f"{site}/enorme"]))[f"{site}/enorme"], (NetworkError, str))


@pytest.mark.parametrize(
    ("setting", "expected"),
    [
        ("127.0.0.1:10809", ("127.0.0.1", 10809)),
        ("http=1.1.1.1:80;https=proxy.exemple:3128;socks=2.2.2.2:1080", ("proxy.exemple", 3128)),
        ("https=http://10.0.0.1:8080/", ("10.0.0.1", 8080)),
        ("http=1.1.1.1:80", None),
        ("", None),
        ("n'importe quoi", None),
    ],
)
def test_windows_proxy_setting(setting, expected):
    proxy = net.parse_proxy(setting)
    assert (proxy and (proxy.hostName(), proxy.port())) == expected


def test_nothing_to_read(qapp):
    assert in_thread(lambda: net.fetch_pages([])) == {}


# --------------------------------------------------------------------------- téléchargement des mises à jour


def local(url) -> bool:
    return url.host() == "127.0.0.1"


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(net, "RETRY_PAUSE", 0)
    _Handler.ranges.clear()


def test_interrupted_download_resumes(qapp, site, tmp_path):
    """La connexion tombe deux fois : on reprend là où l'on en était, sans tout recommencer."""
    target, seen = tmp_path / "recu.exe", []
    in_thread(lambda: net.download(f"{site}/coupure", target, len(PACKAGE), progress=seen.append, trusted=local))
    assert target.read_bytes() == PACKAGE and seen == sorted(seen)
    assert _Handler.ranges == [None, f"bytes={THIRD}-", f"bytes={2 * THIRD}-"]


@pytest.mark.parametrize("name", ["paquet", "paquet-deplace"])
def test_file_is_downloaded_whole(qapp, site, tmp_path, name):
    target, seen = tmp_path / "recu.exe", []
    in_thread(lambda: net.download(f"{site}/{name}", target, len(PACKAGE), progress=seen.append, trusted=local))
    assert target.read_bytes() == PACKAGE and seen[-1] == len(PACKAGE) and seen == sorted(seen)


@pytest.mark.parametrize("name, size, expected", [
    ("paquet", len(PACKAGE) - 1, "plus gros que prévu"), ("paquet", len(PACKAGE) + 1, "s'est interrompu avant la fin"),
    ("coupure-totale", len(PACKAGE), "a été coupée|s'est interrompu"),
    ("coupure-sans-reprise", len(PACKAGE), "a été coupée|s'est interrompu"),
    ("404", 6, "code 404"), ("ailleurs", 6, "site inattendu"),
    ("tourne-en-rond", 6, "trop de fois"),
])
def test_bad_downloads_are_reported(qapp, site, tmp_path, name, size, expected):
    with pytest.raises(NetworkError, match=expected):
        in_thread(lambda: net.download(f"{site}/{name}", tmp_path / "recu.exe", size, trusted=local))


def test_download_can_be_cancelled(qapp, site, tmp_path):
    token = CancelToken()
    threading.Timer(0.2, token.cancel).start()
    with pytest.raises(OperationCancelled):
        in_thread(lambda: net.download(f"{site}/lent", tmp_path / "recu.exe", 5, token, trusted=local))


@pytest.mark.parametrize("url, ok", [
    ("https://github.com/moi/logiciel/releases/download/v1/a.exe", True),
    ("https://release-assets.githubusercontent.com/x", True), ("https://objects.githubusercontent.com/x", True),
    ("http://github.com/a.exe", False), ("https://github.com.pirate.example/a.exe", False),
    ("https://githubusercontent.com.pirate.example/a.exe", False), ("https://pirate-githubusercontent.com/a", False),
])
def test_only_github_is_trusted(url, ok):
    from PySide6.QtCore import QUrl

    assert net._trusted(QUrl(url)) is ok
