"""The album grid is equal squares. Each cell was sized by its photo
(`aspectRatio(1, contentMode: .fill)` on a fill image), so a tall or wide photo spilled
over its neighbours and the page looked piled up. And an album filter with no photos
hid the whole page, album strip included, so there was no way back."""
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "ios" / "SandyApp" / "Features" / "Photos"
       / "PhotosView.swift").read_text(encoding="utf-8")


def _func(name):
    start = SRC.index(name)
    return SRC[start:SRC.index("\n    }\n", start)]


def test_each_cell_is_a_fixed_square_the_photo_fills():
    cell = _func("private func photoCell(")
    assert "Color.clear" in cell
    assert ".aspectRatio(1, contentMode: .fit)" in cell
    assert ".overlay" in cell
    assert ".aspectRatio(1, contentMode: .fill)" not in cell


def test_the_thumbnail_is_cut_to_its_cell():
    thumb = SRC[SRC.index("private struct PhotoThumb"):]
    image = thumb[thumb.index("Image(uiImage: image)"):thumb.index("} else {")]
    assert ".scaledToFill()" in image
    assert ".clipped()" in image


def test_an_empty_album_filter_keeps_the_page():
    content = _func("private var content: some View")
    assert "store.selectedAlbum == nil" in content.split("emptyView")[0]
