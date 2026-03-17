"""
Local OAuth callback server.
Spins up a tiny HTTP server on localhost to receive OAuth redirects
without needing a deployed backend. Standard for desktop apps.
"""
import threading
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Optional, Callable


class _OAuthHandler(BaseHTTPRequestHandler):
    code: Optional[str] = None
    error: Optional[str] = None
    on_received: Optional[Callable] = None

    def do_GET(self):
        params = urllib.parse.parse_qs(
            urllib.parse.urlparse(self.path).query)
        
        code  = params.get("code",  [None])[0]
        error = params.get("error", [None])[0]
        
        _OAuthHandler.code  = code
        _OAuthHandler.error = error

        if code:
            body = b"""
<html><body style="font-family:sans-serif;background:#0a0a12;color:#a78bfa;
text-align:center;padding:80px">
<h1>&#10003; Connected!</h1>
<p style="color:#9090b8">You can close this tab and return to ClipCraft.</p>
</body></html>"""
            self.send_response(200)
        else:
            body = b"""
<html><body style="font-family:sans-serif;background:#0a0a12;color:#ef4444;
text-align:center;padding:80px">
<h1>&#10007; Auth Failed</h1>
<p style="color:#9090b8">Please try connecting again in ClipCraft.</p>
</body></html>"""
            self.send_response(400)

        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

        if _OAuthHandler.on_received:
            _OAuthHandler.on_received(code, error)

    def log_message(self, fmt, *args):
        pass  # suppress server logs


class LocalAuthServer:
    """Start a local HTTP server to catch OAuth callbacks."""
    PORT = 8547
    REDIRECT_URI = f"http://localhost:{PORT}/callback"

    def __init__(self):
        self._server: Optional[HTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def start(self, on_code: Callable[[Optional[str], Optional[str]], None]):
        """Start listening. on_code(code, error) is called when callback arrives."""
        _OAuthHandler.code        = None
        _OAuthHandler.error       = None
        _OAuthHandler.on_received = on_code

        self._server = HTTPServer(("127.0.0.1", self.PORT), _OAuthHandler)
        self._thread = threading.Thread(
            target=self._server.handle_request,  # handle ONE request then stop
            daemon=True)
        self._thread.start()

    def stop(self):
        if self._server:
            try:
                self._server.shutdown()
            except Exception:
                pass
            self._server = None
