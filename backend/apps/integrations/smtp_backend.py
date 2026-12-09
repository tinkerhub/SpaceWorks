"""SMTP sockets constrained to the addresses accepted by delivery-time validation."""

import smtplib
from functools import partial

from django.core.mail.backends.smtp import EmailBackend

from apps.integrations.smtp_validation import validate_smtp_endpoint


class _PinnedSocket:
    def __init__(self, *args, addresses, **kwargs):
        self._validated_addresses = addresses
        super().__init__(*args, **kwargs)

    def _get_socket(self, host, port, timeout):
        # smtplib retains the original hostname in _host for STARTTLS and implicit
        # TLS SNI and certificate verification. Only the TCP destination changes.
        for index, address in enumerate(self._validated_addresses):
            try:
                return super()._get_socket(str(address), port, timeout)
            except OSError:
                if index == len(self._validated_addresses) - 1:
                    raise


class _PinnedSMTP(_PinnedSocket, smtplib.SMTP):
    pass


class _PinnedSMTPSSL(_PinnedSocket, smtplib.SMTP_SSL):
    pass


class PinnedSMTPEmailBackend(EmailBackend):
    @property
    def connection_class(self):
        addresses = validate_smtp_endpoint(self.host, self.port)
        transport = _PinnedSMTPSSL if self.use_ssl else _PinnedSMTP
        return partial(transport, addresses=addresses)
