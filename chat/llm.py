"""Server-side adapter for NVIDIA and OpenAI-compatible text replies."""
import json
import logging
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings

FALLBACK_REPLY = "I'm unable to answer right now. Please try again shortly."
logger = logging.getLogger(__name__)


class ProviderError(Exception):
    """A provider failure safe to show in the chat UI."""


class NoRedirects(HTTPRedirectHandler):
    """Keep bearer credentials on the configured endpoint."""

    # urllib defines this signature.
    # pylint: disable-next=too-many-arguments,too-many-positional-arguments
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def generate_reply(messages):
    """Return the next assistant message for the given conversation."""
    if settings.LLM_PROVIDER not in {"nvidia", "openai", "openai-compatible"}:
        logger.warning("AI reply unavailable: unsupported LLM_PROVIDER setting.")
        return FALLBACK_REPLY
    try:
        return _request_completion(messages)
    except ProviderError as exc:
        logger.warning("AI reply unavailable: %s", exc)
        return FALLBACK_REPLY


def _request_completion(messages):
    """Send authenticated JSON and extract the first text reply."""
    endpoint = settings.LLM_API_BASE.rstrip("/") + "/chat/completions"
    try:
        url = urlsplit(endpoint)
        valid_endpoint = (
            url.hostname
            and not (url.username or url.password or url.query or url.fragment)
            and (
                url.scheme == "https"
                or (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"})
            )
        )
    except ValueError as exc:
        raise ProviderError("Set LLM_API_BASE to a valid API base URL.") from exc
    if not valid_endpoint or not settings.LLM_MODEL:
        raise ProviderError("Set LLM_API_BASE and LLM_MODEL to valid provider settings.")

    key = settings.LLM_API_KEY
    if not key and (settings.LLM_PROVIDER == "openai" or url.scheme == "https"):
        raise ProviderError(
            "No API key loaded. Set NVIDIA_API_KEY (or LLM_API_KEY) in the same "
            "terminal used to start Django, then restart Django."
        )
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    payload = {"model": settings.LLM_MODEL, "messages": messages, "stream": False}

    try:
        request = Request(endpoint, json.dumps(payload).encode(), headers, method="POST")
        with build_opener(NoRedirects()).open(
            request, timeout=settings.LLM_TIMEOUT_SECONDS
        ) as response:
            body = response.read(1_000_001)
            if len(body) > 1_000_000:
                raise ProviderError("The provider's reply was too large.")
    except HTTPError as exc:
        exc.close()
        if exc.code in {401, 403}:
            raise ProviderError("The provider rejected the API credentials.") from exc
        if exc.code == 429:
            raise ProviderError("The provider rate limit or quota was reached.") from exc
        raise ProviderError(f"The provider returned HTTP {exc.code}. Try again.") from exc
    except (URLError, OSError, HTTPException, ValueError) as exc:
        raise ProviderError(
            "Could not reach the AI provider. Check its settings and try again."
        ) from exc

    try:
        content = json.loads(body)["choices"][0]["message"]["content"]
        if isinstance(content, str) and content.strip():
            return content.strip()
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ProviderError("The AI provider returned an unreadable reply.") from exc
    raise ProviderError("The AI provider returned an empty text reply.")
