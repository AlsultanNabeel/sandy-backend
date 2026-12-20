"""The app's screens in his order (`Features/Layout`, `TodayView`, `ControlView`) agree with the
server's arrangement (`features/screen_layout.py`): the same sections and features by the same
keys, each with a name in both languages, every section drawn by its screen, the editor saving
through `/api/layout/<screen>` and the screen reading again when Sandy changed it by talk."""
import re
from pathlib import Path

from app.features import screen_layout as SL
from app.services import schedule_sync

APP = Path(__file__).resolve().parent.parent / "ios" / "SandyApp"
STORE = (APP / "Features" / "Layout" / "ScreenLayoutStore.swift").read_text(encoding="utf-8")
VIEWS = (APP / "Features" / "Layout" / "LayoutViews.swift").read_text(encoding="utf-8")
TODAY = (APP / "Features" / "Today" / "TodayView.swift").read_text(encoding="utf-8")
CONTROL = (APP / "Features" / "Control" / "ControlView.swift").read_text(encoding="utf-8")
API = (APP / "Core" / "Networking" / "APIClient+Layout.swift").read_text(encoding="utf-8")
L10N = (APP / "Localization" / "L10n+Layout.swift").read_text(encoding="utf-8")
DELEGATE = (APP / "App" / "SandyApp.swift").read_text(encoding="utf-8")


def _swift_list(src: str, start: str) -> list:
    i = src.index(start) + len(start)
    return re.findall(r'"([a-z_]+)"', src[i:src.index("]", i)])


def test_the_app_knows_the_servers_sections_and_features_by_the_same_keys():
    assert _swift_list(STORE, "static let features: [String] = [") == list(SL.FEATURES)
    for screen, sections in SL.SECTIONS.items():
        assert _swift_list(STORE, f'"{screen}": [') == list(sections)


def test_every_section_and_feature_has_a_name_in_both_languages():
    ar, en = L10N[:L10N.index("en: [")], L10N[L10N.index("en: ["):]
    keys = [f"section.{s}" for ss in SL.SECTIONS.values() for s in ss] + [f"feature.{f}" for f in SL.FEATURES]
    for key in keys:
        assert f'"{key}": .text(' in ar, f"no Arabic name for {key}"
        assert f'"{key}": .text(' in en, f"no English name for {key}"
    assert "L10nLayout.ns" in (APP / "Localization" / "Localization.swift").read_text(encoding="utf-8")


def _cases(src: str) -> set:
    body = src[src.index("private func sectionView("):]
    body = body[:body.index("default: EmptyView()")]
    return set(re.findall(r'case "([a-z_]+)":', body))


def test_each_screen_draws_every_one_of_its_sections_in_his_order():
    assert _cases(TODAY) == set(SL.SECTIONS["today"])
    assert _cases(CONTROL) == set(SL.SECTIONS["home"])
    for src, screen in ((TODAY, "today"), (CONTROL, "home")):
        assert f'ScreenLayoutStore(screen: "{screen}")' in src
        assert "ForEach(LayoutBlock.of(layout.shown(state)))" in src
        assert "LayoutEditor(store: layout" in src


def test_the_editor_and_the_store_use_the_servers_route():
    for call in ('fetch("/api/layout/\\(screen)")',
                 'fetch("/api/layout/\\(screen)", method: "POST"',
                 'fetch("/api/layout/\\(screen)", method: "DELETE")'):
        assert call in API
    assert "store.save(api: state.api, items: keep, hidden: off)" in VIEWS
    assert "await store.reset(api: state.api)" in VIEWS


def test_a_change_by_talk_reaches_an_open_screen():
    assert schedule_sync.SYNC_BY_KIND["layout"] == "layout"
    assert 'userInfo["sync"] as? String == "layout"' in DELEGATE
    assert "post(name: .sandyLayoutChanged" in DELEGATE
    for src in (TODAY, CONTROL):
        assert "publisher(for: .sandyLayoutChanged)" in src


def test_the_devices_section_leaves_out_the_devices_he_placed_by_themselves():
    body = CONTROL[CONTROL.index("private var roomDevices"):]
    assert "let placed = layout.placedDevices" in body
    assert "!placed.contains($0.name)" in body
