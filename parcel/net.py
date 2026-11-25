"""Shared HTTP helpers for the optional Ship24 and model connections."""
from http.client import HTTPException
from urllib.request import HTTPRedirectHandler, build_opener

# Network failures that should become a readable message rather than a 500.
# URLError and socket timeouts are subclasses of OSError.
NETWORK_ERRORS = (OSError, HTTPException, ValueError)


class NoRedirect(HTTPRedirectHandler):
    """Refuse redirects so credentials are never forwarded to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def opener():
    return build_opener(NoRedirect())
