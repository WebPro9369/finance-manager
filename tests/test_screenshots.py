import io
from datetime import date

import pytest
from PIL import Image

import db


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "test.db"
    db.add_user("An", p)
    db.add_content("Misc", p)
    return p


def add(path):
    return db.add_entry(dict(cycle="12/2026", date=date(2026, 12, 1), name="An", content="Misc", income=5), path)


def image(fmt="PNG", color="red"):
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), color).save(buffer, fmt)
    return buffer.getvalue()


def files(path):
    folder = db.screenshots_dir(path)
    return sorted(f.name for f in folder.iterdir()) if folder.exists() else []


def test_attach_stores_file_next_to_database(path):
    eid = add(path)
    name = db.set_screenshot(eid, image(), path)
    assert name.endswith(".png")
    assert db.load_entries(path)["screenshot"].tolist() == [name]
    assert db.screenshot_path(name, path).read_bytes() == image()


def test_file_type_comes_from_the_image_itself(path):
    assert db.set_screenshot(add(path), image("JPEG"), path).endswith(".jpg")


def test_replacing_removes_the_old_file(path):
    eid = add(path)
    db.set_screenshot(eid, image(color="red"), path)
    new = db.set_screenshot(eid, image(color="blue"), path)
    assert files(path) == [new]


def test_remove_screenshot(path):
    eid = add(path)
    db.set_screenshot(eid, image(), path)
    db.remove_screenshot(eid, path)
    assert db.load_entries(path)["screenshot"].tolist() == [""]
    assert files(path) == []


def test_deleting_an_entry_deletes_its_file(path):
    keep, drop = add(path), add(path)
    kept = db.set_screenshot(keep, image(), path)
    db.set_screenshot(drop, image(), path)
    db.delete_entries([drop], path)
    assert files(path) == [kept]


def test_editing_an_entry_keeps_its_screenshot(path):
    eid = add(path)
    name = db.set_screenshot(eid, image(), path)
    db.update_entry(eid, dict(cycle="12/2026", date=date(2026, 12, 2), name="An", content="Misc", income=9), path)
    assert db.load_entries(path)["screenshot"].tolist() == [name]


@pytest.mark.parametrize("data", [b"", b"not an image at all", b"%PDF-1.4 fake"])
def test_non_images_are_rejected(path, data):
    eid = add(path)
    with pytest.raises(ValueError, match="not a readable image"):
        db.set_screenshot(eid, data, path)
    assert files(path) == []


def test_unsupported_image_type_is_rejected(path):
    with pytest.raises(ValueError, match="PNG, JPEG, WEBP or GIF"):
        db.set_screenshot(add(path), image("BMP"), path)


def test_missing_entry_is_rejected(path):
    with pytest.raises(ValueError, match="no longer exists"):
        db.set_screenshot(999, image(), path)
    assert files(path) == []
