"""A number typed on an Arabic keyboard («٥٠») is a number. Swift's `Int(…)` and
`Double(…)` return nil for it, so a field that parsed with them silently fell back (a
budget of 0, a 25-minute focus whatever was typed). Every screen with a number field
reads it through the shared `Digits`. Focus has no typed numbers since 14 Dec (steppers)."""
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "ios" / "SandyApp"

SCREENS = [
    "Features/Life/SpendingPage.swift",
    # The detail card: its fields in BlockDetailCard, the draft that reads them in BlockDetail.
    "Features/Blocks/BlockDetailCard.swift+Features/Blocks/BlockDetail.swift",
    "Features/Tables/TableRowSheet.swift",
    "Features/Control/DeviceSheet.swift",
    # The six digits of a pairing code or an email code.
    "DesignSystem/CodeField.swift",
]


@pytest.mark.parametrize("screen", SCREENS)
def test_a_number_field_reads_arabic_digits(screen):
    src = "\n".join((APP / part).read_text(encoding="utf-8") for part in screen.split("+"))
    assert ".keyboardType(.numberPad)" in src or ".keyboardType(.decimalPad)" in src
    assert "Digits." in src, f"{screen} parses a typed number without Digits"
    for raw in ("Int(focusMin)", "Int(breakMin)", "Int(cycles)",
                'Double(budget.replacingOccurrences', "Int(dimmerMin", "Int(dimmerMax",
                "presence.filter(\\.isNumber)", "v.filter(\\.isNumber)"):
        assert raw not in src, f"{screen} still parses {raw}"
