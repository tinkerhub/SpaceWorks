import smtplib
import socket
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from apps.integrations.email import makerspace_mail_connection
from apps.integrations.smtp_backend import PinnedSMTPEmailBackend


@pytest.mark.parametrize("implicit_tls", [False, True])
def test_tenant_smtp_uses_validated_peer_and_preserves_tls_hostname(
    implicit_tls, settings, monkeypatch,
):
    settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    host = "smtp.example.test"
    port = 465 if implicit_tls else 587
    space = SimpleNamespace(
        smtp_host=host, smtp_port=port, smtp_use_ssl=implicit_tls, smtp_use_tls=True,
        smtp_username="", smtp_from_email="", get_smtp_password=lambda: "",
    )
    dns = Mock(return_value=[(None, None, None, None, ("8.8.8.8", port))])
    monkeypatch.setattr("apps.integrations.smtp_validation.socket.getaddrinfo", dns)
    raw_socket = object()
    connect = Mock(return_value=raw_socket)
    monkeypatch.setattr(smtplib.SMTP, "_get_socket", connect)
    monkeypatch.setattr(smtplib.SMTP, "getreply", Mock(return_value=(220, b"Ready")))
    backend, _ = makerspace_mail_connection(space)
    assert isinstance(backend, PinnedSMTPEmailBackend)

    # Exercise smtplib's actual connection path with a stand-in socket and greeting.
    transport = backend.connection_class(
        host, port, local_hostname="spaceworks.test",
        **({"context": Mock()} if implicit_tls else {}),
    )
    assert transport._host == host
    dns.assert_called_once_with(host, port, type=socket.SOCK_STREAM)
    assert connect.call_args.args[:2] == ("8.8.8.8", port)
    if implicit_tls:
        transport.context.wrap_socket.assert_called_once_with(raw_socket, server_hostname=host)
