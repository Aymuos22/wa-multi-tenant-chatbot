"""
Deterministic and safe name generators for external integrations.

All generated names are derived solely from the company UUID so that:
  1. Names are idempotent – re-running onboarding for the same company
     always produces the same names.
  2. Names never expose the raw company ``name`` string, avoiding issues
     with special characters, spaces, or unicode.
  3. Names are validated against the constraints of each target system.

Weaviate collection name rules:
  - Must start with an uppercase letter
  - Alphanumeric only (no hyphens or underscores)
  - Max 200 characters

WAHA session name rules:
  - Lowercase alphanumeric + hyphens
  - Reasonable length for readability and uniqueness
"""
import re
import uuid


def generate_weaviate_collection_name(company_id: str | uuid.UUID) -> str:
    """
    Generate a safe, deterministic Weaviate collection name.

    Strategy: ``Co`` prefix + UUID hex (no hyphens), upper-cased.
    Example: ``Co550E8400E29B41D4A716446655440000`` (34 chars)

    Args:
        company_id: The company's UUID (str or uuid.UUID).

    Returns:
        A valid Weaviate collection name starting with a capital letter.
    """
    uid_hex = str(company_id).replace("-", "").upper()
    return f"Co{uid_hex}"


def generate_waha_session_name(company_id: str | uuid.UUID) -> str:
    """
    Generate a safe, deterministic WAHA session name.

    Strategy: ``sess-`` prefix + first 20 hex chars of UUID, lower-cased.
    Example: ``sess-550e8400e29b41d4a716`` (25 chars)

    Args:
        company_id: The company's UUID (str or uuid.UUID).

    Returns:
        A valid WAHA session name (lowercase alphanumeric + hyphens).
    """
    uid_hex = str(company_id).replace("-", "").lower()[:20]
    return f"sess-{uid_hex}"


def generate_waha_session_name_rotated(
    company_id: str | uuid.UUID, *, suffix: str
) -> str:
    """
    Generate a new WAHA session name when the WhatsApp number changes.

    Unlike ``generate_waha_session_name`` (deterministic), this allows multiple
    sessions over time for the same company by adding a short suffix.
    """
    base = generate_waha_session_name(company_id)
    safe = re.sub(r"[^a-z0-9]", "", (suffix or "").lower())[:8]
    safe = safe or "r1"
    return f"{base}-{safe}"

def is_valid_weaviate_collection_name(name: str) -> bool:
    """
    Return True if ``name`` conforms to Weaviate collection naming rules.

    Rules:
      - Non-empty
      - Starts with a capital letter [A-Z]
      - Contains only alphanumeric characters [A-Za-z0-9]
      - Length between 2 and 200
    """
    if not name or len(name) < 2 or len(name) > 200:
        return False
    return bool(re.match(r'^[A-Z][A-Za-z0-9]+$', name))


def is_valid_waha_session_name(name: str) -> bool:
    """
    Return True if ``name`` is a valid WAHA session identifier.

    Rules:
      - Non-empty
      - Lowercase alphanumeric and hyphens only
      - Length between 3 and 100
    """
    if not name or len(name) < 3 or len(name) > 100:
        return False
    return bool(re.match(r'^[a-z0-9][a-z0-9\-]+$', name))


def sanitize_to_slug(text: str) -> str:
    """
    Convert arbitrary text to a URL-safe lowercase slug.

    Useful for display purposes; NOT used for integration identifiers
    (use the UUID-based generators above for those).

    Example: ``"Acme Corp (India)"`` → ``"acme-corp-india"``
    """
    slug = text.lower().strip()
    slug = re.sub(r'[^\w\s-]', '', slug)        # remove non-word chars except spaces/hyphens
    slug = re.sub(r'[\s_]+', '-', slug)           # spaces/underscores → hyphens
    slug = re.sub(r'-{2,}', '-', slug)            # collapse multiple hyphens
    slug = slug.strip('-')
    return slug
