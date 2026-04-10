"""
Unit tests for app.utils.naming — deterministic name generators.
No I/O, pure function tests.
"""
import uuid

import pytest

from app.utils.naming import (
    generate_waha_session_name,
    generate_weaviate_collection_name,
    is_valid_waha_session_name,
    is_valid_weaviate_collection_name,
    sanitize_to_slug,
)

FIXED_UUID = uuid.UUID("550e8400-e29b-41d4-a716-446655440000")


@pytest.mark.unit
class TestGenerateWeaviateCollectionName:
    def test_starts_with_co(self):
        name = generate_weaviate_collection_name(FIXED_UUID)
        assert name.startswith("Co")

    def test_deterministic_for_same_uuid(self):
        assert generate_weaviate_collection_name(FIXED_UUID) == generate_weaviate_collection_name(
            FIXED_UUID
        )

    def test_accepts_string_uuid(self):
        name = generate_weaviate_collection_name(str(FIXED_UUID))
        assert name.startswith("Co")

    def test_alphanumeric_only(self):
        import re
        name = generate_weaviate_collection_name(FIXED_UUID)
        assert re.match(r'^[A-Za-z0-9]+$', name)

    def test_different_uuids_produce_different_names(self):
        uuid2 = uuid.uuid4()
        assert generate_weaviate_collection_name(FIXED_UUID) != generate_weaviate_collection_name(
            uuid2
        )

    def test_no_hyphens_in_name(self):
        name = generate_weaviate_collection_name(FIXED_UUID)
        assert "-" not in name

    def test_fixed_uuid_produces_known_value(self):
        name = generate_weaviate_collection_name(FIXED_UUID)
        assert name == "Co550E8400E29B41D4A716446655440000"


@pytest.mark.unit
class TestGenerateWAHASessionName:
    def test_starts_with_sess(self):
        name = generate_waha_session_name(FIXED_UUID)
        assert name.startswith("sess-")

    def test_deterministic(self):
        assert generate_waha_session_name(FIXED_UUID) == generate_waha_session_name(FIXED_UUID)

    def test_lowercase(self):
        name = generate_waha_session_name(FIXED_UUID)
        assert name == name.lower()

    def test_accepts_string_uuid(self):
        name = generate_waha_session_name(str(FIXED_UUID))
        assert name.startswith("sess-")

    def test_length_under_100(self):
        for _ in range(5):
            name = generate_waha_session_name(uuid.uuid4())
            assert len(name) < 100

    def test_fixed_uuid_produces_known_value(self):
        name = generate_waha_session_name(FIXED_UUID)
        assert name == "sess-550e8400e29b41d4a716"


@pytest.mark.unit
class TestIsValidWeaviateCollectionName:
    def test_valid_name(self):
        assert is_valid_weaviate_collection_name("CoAbcDef123") is True

    def test_too_short(self):
        assert is_valid_weaviate_collection_name("C") is False

    def test_starts_with_lowercase(self):
        assert is_valid_weaviate_collection_name("coAbcDef") is False

    def test_contains_hyphens(self):
        assert is_valid_weaviate_collection_name("Co-abc") is False

    def test_empty_string(self):
        assert is_valid_weaviate_collection_name("") is False

    def test_generated_name_is_valid(self):
        name = generate_weaviate_collection_name(uuid.uuid4())
        assert is_valid_weaviate_collection_name(name) is True


@pytest.mark.unit
class TestIsValidWAHASessionName:
    def test_valid_name(self):
        assert is_valid_waha_session_name("sess-abc123") is True

    def test_uppercase_invalid(self):
        assert is_valid_waha_session_name("Sess-abc") is False

    def test_too_short(self):
        assert is_valid_waha_session_name("ab") is False

    def test_empty(self):
        assert is_valid_waha_session_name("") is False

    def test_generated_name_is_valid(self):
        name = generate_waha_session_name(uuid.uuid4())
        assert is_valid_waha_session_name(name) is True


@pytest.mark.unit
class TestSanitizeToSlug:
    def test_lowercases(self):
        assert sanitize_to_slug("HELLO World") == "hello-world"

    def test_removes_special_chars(self):
        assert sanitize_to_slug("Acme Corp (India)!") == "acme-corp-india"

    def test_collapses_multiple_hyphens(self):
        result = sanitize_to_slug("foo   bar")
        assert "--" not in result

    def test_strips_leading_trailing_hyphens(self):
        result = sanitize_to_slug(" -hello- ")
        assert not result.startswith("-")
        assert not result.endswith("-")
