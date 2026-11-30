"""Stand-in for the channel catalogue feed: serves the generated feed and images over HTTP.

Standard library only, so it runs on a plain Python image.
"""

import argparse
import xml.etree.ElementTree as ET
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ET.register_namespace("xml", "http://www.w3.org/XML/1998/namespace")


def changed_since(document: bytes, since: datetime) -> bytes:
    root = ET.fromstring(document)
    products = root.find("products")
    for product in list(products):
        if datetime.fromisoformat(product.get("changed")) <= since:
            products.remove(product)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def make_handler(root: Path) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: bytes, content_type: str = "text/plain") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            url = urlparse(self.path)
            parts = url.path.strip("/").split("/")
            if parts == ["healthz"]:
                return self._send(HTTPStatus.OK, b"ok")
            if parts == ["feed", "products"]:
                return self._feed(parse_qs(url.query).get("changed_since", [None])[0])
            if len(parts) == 2 and parts[0] == "media":
                return self._file(root / "media" / Path(parts[1]).name, "image/jpeg")
            self._send(HTTPStatus.NOT_FOUND, b"not found")

        def _feed(self, since: str | None) -> None:
            path = root / "catalog.xml"
            if not path.is_file():
                return self._send(HTTPStatus.NOT_FOUND, b"no feed generated")
            document = path.read_bytes()
            if since:
                try:
                    document = changed_since(document, datetime.fromisoformat(since))
                except ValueError:
                    return self._send(HTTPStatus.BAD_REQUEST, b"changed_since: not ISO 8601")
            self._send(HTTPStatus.OK, document, "application/xml")

        def _file(self, path: Path, content_type: str) -> None:
            if not path.is_file():
                return self._send(HTTPStatus.NOT_FOUND, b"not found")
            self._send(HTTPStatus.OK, path.read_bytes(), content_type)

        def log_message(self, format: str, *args) -> None:
            print(f"{self.address_string()} {format % args}", flush=True)

    return Handler


class Server(ThreadingHTTPServer):
    # The intake fetches every image of the feed at once; with the default queue of 5 the other
    # connections wait for the client to retry and run into its timeout.
    request_queue_size = 128


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="directory with catalog.xml and media/")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args(argv)
    server = Server(("0.0.0.0", args.port), make_handler(args.root))
    print(f"serving {args.root} on port {args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
