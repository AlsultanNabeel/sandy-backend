"""A photo in the album opens full screen. Before, a tap did nothing: the only thing a
photo could do was a long-press delete with no question asked."""
from pathlib import Path

PHOTOS = Path(__file__).resolve().parent.parent / "ios" / "SandyApp" / "Features" / "Photos"


def _src(name):
    return (PHOTOS / name).read_text(encoding="utf-8")


def test_a_tap_opens_the_photo_full_screen():
    view = _src("PhotosView.swift")
    cell = view[view.index("private func photoCell("):]
    cell = cell[:cell.index("\n    }\n")]
    assert "open(photo)" in cell
    assert ".fullScreenCover(item: $opened" in view
    assert "PhotoViewer(" in view


def test_the_viewer_has_what_he_asked_for():
    viewer = _src("PhotoViewer.swift")
    for piece in ("MagnificationGesture", "onTapGesture(count: 2)", ".tabViewStyle(.page",
                  "ShareLink(", "PhotoSaver.save(", "PhotoEditSheet(",
                  "photos.ask", "store.change("):
        assert piece in viewer, piece


def test_delete_is_asked_first():
    viewer = _src("PhotoViewer.swift")
    ask = viewer.index('barButton("photos.delete"')
    assert 'asking = Ask(id: "delete")' in viewer[ask:ask + 120]
    card = viewer[viewer.index(".smallSheet(item: $asking)"):]
    assert "deleteCurrent()" in card[card.index("ConfirmCard("):card.index(".sheet(")]
    assert viewer.count("deleteCurrent()") == 2, "a photo is deleted without being asked about"


def test_asking_sandy_opens_the_chat_with_the_photo_named():
    view = _src("PhotosView.swift")
    asked = view[view.index("private func openChatIfAsked"):]
    assert 'ChatPrefill.shared.open(String(format: lang.s("photos.askPrefill"), photo.name))' in asked


def test_a_new_photo_opens_once_the_add_sheet_has_closed():
    view = _src("PhotosView.swift")
    assert ".sheet(isPresented: $showAdd, onDismiss: openJustAdded)" in view
    opens = view[view.index("private func openJustAdded"):]
    assert "open(photo)" in opens[:opens.index("\n    }\n")]
    store = _src("PhotosStore.swift")
    add = store[store.index("func add(api: APIClient"):]
    add = add[:add.index("\n    }\n")]
    assert "photos.insert(added, at: 0)" in add and "justAdded = added" in add
