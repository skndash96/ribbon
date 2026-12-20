"""Local static preview with the same shop rewrite as Amplify."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


class StoreHandler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        if urlsplit(path).path.startswith("/s/"):
            path = "/store.html"
        return super().translate_path(path)


if __name__ == "__main__":
    web = Path(__file__).resolve().parents[1] / "web"
    handler = partial(StoreHandler, directory=str(web))
    ThreadingHTTPServer(("127.0.0.1", 8456), handler).serve_forever()
