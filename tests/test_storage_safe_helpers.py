"""Unit tests for the storage path-safety helpers."""

import pytest

from src.core.storage.safe import safe_storage_parts, validate_storage_key


class TestValidateStorageKey:
    @pytest.mark.parametrize(
        "key",
        [
            "",
            "ws/\x00/file.txt",
            "ws\\ko\\file.txt",
            "/etc/passwd",
            "..",
            "ws/../file.txt",
            "a/../b",
        ],
    )
    def test_rejects_unsafe_keys(self, key: str) -> None:
        with pytest.raises(ValueError, match="Invalid storage key"):
            validate_storage_key(key)

    def test_accepts_nested_relative_key(self) -> None:
        validate_storage_key("ws/ko/file.txt")


class TestSafeStorageParts:
    def test_reduces_traversal_filename_to_basename(self) -> None:
        assert safe_storage_parts("ws", "ko", "../../etc/passwd") == ("ws", "ko", "passwd")

    def test_keeps_safe_parts_unchanged(self) -> None:
        assert safe_storage_parts("ws", "ko", "file.txt") == ("ws", "ko", "file.txt")

    @pytest.mark.parametrize("part", ["", ".", "..", "ws\x00", "ws/ko", "ws\\ko"])
    @pytest.mark.parametrize("field", ["workspace_id", "ko_id"])
    def test_rejects_unsafe_structural_parts(self, field: str, part: str) -> None:
        kwargs = {"workspace_id": "ws", "ko_id": "ko", "filename": "file.txt"}
        kwargs[field] = part
        with pytest.raises(ValueError, match=f"Invalid {field}"):
            safe_storage_parts(**kwargs)
