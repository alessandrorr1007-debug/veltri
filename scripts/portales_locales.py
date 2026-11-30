"""Servidores HTTP de archivos estáticos. La lógica comercial vive en FastAPI."""

from contextlib import ExitStack, contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit


class PortalEstatico(SimpleHTTPRequestHandler):
    """Publica únicamente la entrada y los recursos de interfaz en localhost."""

    def send_head(self):
        autoridad = f"localhost:{self.server.server_port}"
        if self.headers.get_all("Host") != [autoridad]:
            self.send_error(403)
            return None
        ruta = urlsplit(self.path).path
        if ruta not in ("/", "/index.html") and not ruta.startswith((
            "/css/", "/js/", "/fonts/", "/assets/",
        )):
            self.send_error(404)
            return None
        return super().send_head()

    def list_directory(self, path):
        self.send_error(404)
        return None

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def log_message(self, format, *args):
        pass


@contextmanager
def servir_portales(escuchar, directorio):
    """Reserva los dos puertos antes de iniciar sus hilos y espera al detener."""
    with ExitStack() as recursos:
        servidores = []
        for puerto in (3000, 3001):
            escucha = recursos.enter_context(escuchar(puerto))
            servidor = ThreadingHTTPServer(
                escucha.getsockname(),
                partial(PortalEstatico, directory=str(directorio)),
                bind_and_activate=False,
            )
            servidor.socket.close()
            servidor.socket = escucha
            servidor.server_port = puerto
            servidores.append(servidor)
        for servidor in servidores:
            hilo = Thread(target=servidor.serve_forever, daemon=True)
            hilo.start()
            recursos.callback(hilo.join)
            recursos.callback(servidor.shutdown)
        yield
