"""Helper functions used by studio.services.reference_intake_service."""

from __future__ import annotations


def build_ssl_context():
    import ssl

    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()
