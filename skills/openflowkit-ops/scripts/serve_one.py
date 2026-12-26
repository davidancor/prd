"""Serve one local file to the OpenFlowKit page. Usage: python3 -I serve_one.py <file> <port>"""
import http.server
import pathlib
import sys

DEFAULT_HOST = "127.0.0.1"
USAGE = "Usage: python3 -I serve_one.py <file> <port>"
MIN_PORT, MAX_PORT = 1, 65535
CORS_HEADERS = (
    ("Access-Control-Allow-Origin", "https://app.openflowkit.com"),
    ("Access-Control-Allow-Private-Network", "true"),
    ("Access-Control-Allow-Methods", "GET, OPTIONS"),
)


class BadArguments(ValueError):
    """Raised when CLI arguments for serve_one.py are missing or out of range."""


def parse_port(raw):
    """Parse and range-check the TCP port argument."""
    try:
        port = int(raw)
    except ValueError as exc:
        raise BadArguments(f"invalid port {raw!r}: expected an integer") from exc
    if not (MIN_PORT <= port <= MAX_PORT):
        raise BadArguments(f"port {port} out of range ({MIN_PORT}..{MAX_PORT})")
    return port


def parse_cli_args(argv):
    """Return (file_path, port) from CLI arguments or raise BadArguments."""
    args = list(argv)
    if len(args) != 2:
        raise BadArguments(USAGE)
    return pathlib.Path(args[0]), parse_port(args[1])


def read_scene_payload(file_path):
    """Read the target file as HTTP (status, content_type, body)."""
    try:
        return 200, "application/json", file_path.read_bytes()
    except OSError as exc:
        body = f"unable to read {file_path.name}: {exc.strerror or exc}\n".encode("utf-8")
        return 404, "text/plain; charset=utf-8", body


def write_cors_headers(handler):
    """Emit the OpenFlowKit Private Network Access CORS headers."""
    for header, value in CORS_HEADERS:
        handler.send_header(header, value)


def send_payload(handler, payload, include_body):
    """Write status, CORS headers, content metadata, and optional body bytes."""
    status, content_type, body = payload
    handler.send_response(status)
    write_cors_headers(handler)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    if include_body:
        handler.wfile.write(body)


def make_handler(file_path):
    """Build a request handler class that serves file_path with OpenFlowKit CORS headers."""
    class SingleFileHandler(http.server.BaseHTTPRequestHandler):
        def do_OPTIONS(self):
            self.send_response(204)
            write_cors_headers(self)
            self.end_headers()

        def do_HEAD(self):
            send_payload(self, read_scene_payload(file_path), include_body=False)

        def do_GET(self):
            send_payload(self, read_scene_payload(file_path), include_body=True)

        def log_message(self, *args):
            return None

    return SingleFileHandler


def build_server(file_path, port, host=DEFAULT_HOST):
    """Create the local HTTP server bound to host:port for file_path."""
    return http.server.ThreadingHTTPServer((host, port), make_handler(file_path))


def main(argv=None):
    """Run the local HTTP server for the requested file and port."""
    try:
        file_path, port = parse_cli_args(sys.argv[1:] if argv is None else argv)
    except BadArguments as exc:
        print(str(exc), file=sys.stderr)
        return 2
    with build_server(file_path, port) as server:
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
