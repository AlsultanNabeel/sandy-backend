"""Groups show in the album: a strip of group cards with a new-group card, the open group's
story over its photos, and a sheet to make or change one with its photos ticked. Before,
groups lived only on the server and in Sandy's tools."""
from pathlib import Path

PHOTOS = Path(__file__).resolve().parent.parent / "ios" / "SandyApp" / "Features" / "Photos"


def _src(name):
    return (PHOTOS / name).read_text(encoding="utf-8")


def test_the_album_shows_groups_and_the_open_one():
    view = _src("PhotosView.swift")
    assert "PhotoGroupStrip(store: store)" in view
    assert "PhotoGroupHeader(store: store, group: group)" in view
    assert "PhotoGroupSheet(store: store, group: open.group)" in view


def test_a_group_is_made_with_its_story_and_its_photos():
    sheet = _src("PhotoGroupViews.swift")
    for field in ("$fields.title", "$fields.kind", "$fields.story", "$people", "$fields.place",
                  "$fields.date", "tickable(photo)", "store.saveGroup("):
        assert field in sheet, field


def test_deleting_a_group_is_asked_first():
    header = _src("PhotoGroupViews.swift")
    header = header[header.index("struct PhotoGroupHeader"):header.index("struct PhotoGroupSheet")]
    dialog = header[header.index(".confirmationDialog("):]
    assert "store.deleteGroup(" in dialog
    assert "store.deleteGroup(" not in header[:header.index(".confirmationDialog(")]


def test_the_open_photo_names_its_groups():
    assert "store.groupTitles(of: photo)" in _src("PhotoViewer.swift")


def test_the_store_reads_and_filters_by_group():
    store = _src("PhotosStore.swift")
    assert "api.photosGroups()" in store
    assert "photosList(album: album, group: group" in store
