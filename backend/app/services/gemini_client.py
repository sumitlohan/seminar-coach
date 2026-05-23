"""
Gemini client factory
---------------------
Returns a singleton google.genai.Client configured for either:

  • Vertex AI  — when GOOGLE_CREDENTIALS_BASE64 is set (service-account JSON,
                 base64-encoded).  Higher quotas, pay-per-use billing.
  • AI Studio  — fallback when only GEMINI_API_KEY is set.  Free tier with
                 lower rate limits.

Call get_gemini_client() anywhere instead of constructing genai.Client directly.
The result is cached so the same instance is reused across all services.
"""
from __future__ import annotations

import base64
import json
import logging
from functools import lru_cache

from google import genai

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_gemini_client() -> genai.Client:
    """Build and return the shared Gemini client (created once, reused forever)."""
    from app.config.settings import settings  # late import avoids circular deps

    creds_b64 = settings.gemini.credentials_base64

    if creds_b64:
        return _build_vertex_client(creds_b64, settings.gemini.vertex_location)

    # Fall back to AI Studio API key
    if settings.gemini.api_key:
        logger.info("Gemini client: using Google AI Studio (API key)")
        return genai.Client(api_key=settings.gemini.api_key)

    raise RuntimeError(
        "No Gemini credentials configured.  "
        "Set GOOGLE_CREDENTIALS_BASE64 (service account) "
        "or GEMINI_API_KEY (AI Studio) in your .env file."
    )


def _build_vertex_client(creds_b64: str, location: str) -> genai.Client:
    """Decode a base64-encoded service-account JSON and build a Vertex AI client."""
    try:
        from google.oauth2 import service_account  # provided by google-auth

        creds_json = json.loads(base64.b64decode(creds_b64))
        project_id: str = creds_json["project_id"]
        sa_email: str = creds_json.get("client_email", "unknown")

        credentials = service_account.Credentials.from_service_account_info(
            creds_json,
            scopes=["https://www.googleapis.com/auth/cloud-platform"],
        )

        client = genai.Client(
            vertexai=True,
            project=project_id,
            location=location,
            credentials=credentials,
        )

        logger.info(
            "Gemini client: Vertex AI — project=%s  location=%s  sa=%s",
            project_id,
            location,
            sa_email,
        )
        return client

    except ImportError:
        raise RuntimeError(
            "google-auth is required for service-account authentication. "
            "Add 'google-auth' to requirements.txt and rebuild the container."
        )
    except (KeyError, ValueError, Exception) as exc:
        raise RuntimeError(
            f"Failed to parse GOOGLE_CREDENTIALS_BASE64: {exc}"
        ) from exc
