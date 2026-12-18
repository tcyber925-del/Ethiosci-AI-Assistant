from pathlib import Path
from tempfile import mkdtemp

import pytest

from src.core.storage.local import LocalFileStorage


class TestLocalFileStorageControlCharacters:
    async def test_store_strips_control_characters_from_filename(self, tmp_path):
        base = Path(mkdtemp())
        storage = LocalFileStorage(base)
        src = tmp_path / "test.txt"
        src.write_text("hello")

        key = await storage.store(src, "ws-1", "ko-1", "bad\x1b[31m\nname\r.txt")
        assert key == "ws-1/ko-1/bad[31mname.txt"
        assert (base / key).read_text() == "hello"

    async def test_store_rejects_filename_with_only_control_characters(self, tmp_path):
        base = Path(mkdtemp())
        storage = LocalFileStorage(base)
        src = tmp_path / "test.txt"
        src.write_text("hello")

        with pytest.raises(ValueError, match="filename"):
            await storage.store(src, "ws-1", "ko-1", "\x00\n\r")

    async def test_store_rejects_control_characters_in_ids(self, tmp_path):
        base = Path(mkdtemp())
        storage = LocalFileStorage(base)
        src = tmp_path / "test.txt"
        src.write_text("hello")

        with pytest.raises(ValueError, match="workspace_id"):
            await storage.store(src, "ws\n-1", "ko-1", "f.txt")
        with pytest.raises(ValueError, match="ko_id"):
            await storage.store(src, "ws-1", "ko\x00-1", "f.txt")
