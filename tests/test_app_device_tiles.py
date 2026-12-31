"""A device's square on the Home screen (`DeviceTile`) shows every button it has.

Until 20 Dec 2026 a remote's tile showed its first two buttons only (`mainButtons`, power ones
first): his fan showed «on» and «off» and every other button it had learned was hidden behind a
tap. A tile whose buttons don't fit two to a square now takes the whole row and shows them all,
and a device with choices or one-shot commands (an `enum`) shows them on the tile too.
"""
from pathlib import Path

CONTROL = Path(__file__).resolve().parent.parent / "ios" / "SandyApp" / "Features" / "Control"
VIEW = (CONTROL / "DeviceTile.swift").read_text(encoding="utf-8")
SCREEN = (CONTROL / "ControlView.swift").read_text(encoding="utf-8")


def _tile() -> str:
    start = VIEW.index("struct DeviceTile: View {")
    return VIEW[start:VIEW.index("\n}\n", start)]


def test_a_remote_tile_shows_every_learned_button():
    tile = _tile()
    quick = tile[tile.index("private var buttons: some View"):]
    ir = quick[quick.index('case "ir":'):quick.index("default:")]
    assert "Self.orderedButtons(device.irButtonNames)" in ir
    assert "ForEach(buttons" in ir
    # Two buttons only for a copy he set to its main buttons (`LayoutComponent.config`), and
    # every button by default.
    assert tile.count("prefix(2)") == 1 and "mainOnly ? Array(ordered.prefix(2)) : ordered" in ir
    assert "var mainOnly = false" in tile


def test_a_tile_with_more_than_two_buttons_takes_the_whole_row():
    tile = _tile()
    wide = tile[tile.index("static func isWide("):]
    assert 'case "ir": return device.irButtonNames.count > 2' in wide
    rows = tile[tile.index("static func rows("):]
    assert "isWide(device)" in rows
    rows_view = VIEW[VIEW.index("struct DeviceTileRows: View {"):]
    assert "ForEach(DeviceTile.rows(devices))" in rows_view
    rooms = SCREEN[SCREEN.index("private func roomDevices("):SCREEN.index("private var teachCard")]
    assert "DeviceTileRows(devices: room.devices" in rooms
    assert "LazyVGrid(columns: columns" not in VIEW, "the room is still a plain two-column grid"


def test_an_enum_device_shows_its_choices_and_commands_on_the_tile():
    tile = _tile()
    quick = tile[tile.index("private var buttons: some View"):]
    assert "enumControls" in quick[quick.index('case "enum"'):quick.index('case "ir":')]
    body = tile[tile.index("private var enumControls"):tile.index("static func orderedButtons(")]
    assert "ForEach(device.choiceValues" in body and "ForEach(device.momentaryValues" in body
