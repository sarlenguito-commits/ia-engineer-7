import socket

import pytest


@pytest.fixture(scope="session", autouse=True)
def offline_tests():
    connect = socket.socket.connect

    def deny_network(*args, **kwargs):
        raise AssertionError("Los tests no pueden acceder a la red")

    def local_connect(connection, address):
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return connect(connection, address)
        deny_network()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", local_connect)
        patch.setattr(socket, "getaddrinfo", deny_network)
        patch.setattr("app.config.load_dotenv", lambda *args, **kwargs: None)
        yield
