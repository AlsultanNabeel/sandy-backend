"""The app's pages agree with the server's layout model (`features/screen_layout.py`,
`UI_CUSTOMIZATION.md`): the same built-in pages, parts, features and size ranges by the same keys,
each part and feature with a name in both languages, every built-in page drawing all of its own
parts through `PageCanvas`, a part of one page drawn on another by its own page's code, the
editor saving through `/api/layout`, and every page reading again when Sandy changed it by talk."""
import re
from pathlib import Path

from app.features import screen_layout as SL
from app.services import schedule_sync

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "ios" / "SandyApp"
LAYOUT = APP / "Features" / "Layout"
CATALOG = (LAYOUT / "Engine" / "ComponentCatalog.swift").read_text(encoding="utf-8")
VIEWS = (LAYOUT / "ComponentViews.swift").read_text(encoding="utf-8")
STORE = (LAYOUT / "LayoutStore.swift").read_text(encoding="utf-8")
TODAY = (APP / "Features" / "Today" / "TodayView.swift").read_text(encoding="utf-8")
# «باقي اليوم», the page itself; TodayView shows its one large thing and draws a part put elsewhere.
DAY = (APP / "Features" / "Today" / "RestOfDayPage.swift").read_text(encoding="utf-8")
CONTROL = (APP / "Features" / "Control" / "ControlView.swift").read_text(encoding="utf-8")
LIFE = (APP / "Features" / "Life" / "LifeView.swift").read_text(encoding="utf-8")
API = (APP / "Core" / "Networking" / "APIClient+Layout.swift").read_text(encoding="utf-8")
L10N = (APP / "Localization" / "L10n+Layout.swift").read_text(encoding="utf-8")
DELEGATE = (APP / "App" / "SandyApp.swift").read_text(encoding="utf-8")
TABS = (APP / "App" / "MainTabView.swift").read_text(encoding="utf-8")


def _swift_list(src: str, start: str) -> list:
    i = src.index(start) + len(start)
    return re.findall(r'"([a-z_]+)"', src[i:src.index("]", i)])


def test_the_app_knows_the_servers_pages_parts_and_features_by_the_same_keys():
    assert _swift_list(CATALOG, "static let builtinPages: [String] = [") == list(SL.BUILTIN)
    assert _swift_list(CATALOG, "static let features: [String] = [") == list(SL.FEATURES)
    sections = CATALOG[CATALOG.index("static let sections"):CATALOG.index("static let features")]
    starter = CATALOG[CATALOG.index("static let starter"):]
    for page in SL.BUILTIN:
        assert _swift_list(sections, f'"{page}": [') == list(SL.SECTIONS[page])
        assert _swift_list(starter, f'"{page}": [') == list(SL.STARTER[page])


def test_the_app_clamps_each_kind_to_the_servers_ranges():
    for kind, caps in SL.CAPS.items():
        body = CATALOG[CATALOG.index(f"case .{kind}:"):]
        got = re.search(r"minSpan: (\d+), maxSpan: (\d+), defaultSpan: (\d+)", body).groups()
        assert tuple(int(x) for x in got) == caps["span"], kind
        heights = re.search(r"heights: \[([^\]]*)\]", body).group(1)
        assert [h.strip().lstrip(".") for h in heights.split(",")] == list(caps["heights"]), kind
        styles = re.search(r"styles: \[([^\]]*)\]", body).group(1)
        assert [st.strip().lstrip(".") for st in styles.split(",")] == list(caps["styles"]), kind
    for name in ("maxPages", "maxPerPage", "maxTotal", "maxTitle"):
        server = {"maxPages": SL.MAX_PAGES, "maxPerPage": SL.MAX_PER_PAGE, "maxTotal": SL.MAX_TOTAL,
                  "maxTitle": SL.MAX_TITLE}[name]
        assert f"static let {name} = {server}" in CATALOG


def test_every_part_and_feature_has_a_name_in_both_languages():
    ar, en = L10N[:L10N.index("en: [")], L10N[L10N.index("en: ["):]
    keys = [f"section.{s}" for s in SL.SECTION_HOME] + [f"feature.{f}" for f in SL.FEATURES]
    keys += [f"page.{p}" for p in SL.BUILTIN]
    for key in keys:
        assert f'"{key}": .text(' in ar, f"no Arabic name for {key}"
        assert f'"{key}": .text(' in en, f"no English name for {key}"
    assert "L10nLayout.ns" in (APP / "Localization" / "Localization.swift").read_text(encoding="utf-8")


def _cases(src: str, start: str) -> set:
    body = src[src.index(start):]
    body = body[:body.index("default: EmptyView()")]
    return set(re.findall(r'case "([a-z_]+)":', body))


def test_each_built_in_page_draws_all_its_parts_through_the_canvas():
    assert _cases(DAY, "struct DayPart: View") == set(SL.SECTIONS["today"])
    assert _cases(CONTROL, "private func sectionView(") == set(SL.SECTIONS["home"])
    for src, page in ((DAY, "today"), (CONTROL, "home"), (LIFE, "life")):
        assert f'LayoutStore.shared.model("{page}")' in src
        assert f'PageEditor(pageID: "{page}")' in src
        assert f'family: "{page}"' in src
    assert "LifePageCanvas()" in (APP / "Features" / "Blocks" / "LogView.swift").read_text(encoding="utf-8")


def test_a_part_of_one_page_is_drawn_on_another_by_its_own_page():
    body = VIEWS[VIEWS.index("struct ForeignPart"):]
    for page in SL.BUILTIN:
        if SL.SECTIONS[page]:
            host = {"today": "TodayView", "home": "ControlView"}[page]
            assert f'case "{page}": {host}(only: key)' in body
            src = TODAY if page == "today" else CONTROL
            assert "init(only: String? = nil)" in src
            assert ("DayPart(key: key" if page == "today" else "sectionView(only") in src


def test_the_store_saves_through_the_servers_route_against_its_revision():
    assert 'fetch("/api/layout")' in API
    assert 'fetch("/api/layout", method: "PUT", body: LayoutSave(doc: doc, base_rev: doc.rev))' in API
    assert "error.status == 409" in STORE
    assert "changedPages(since: doc)" in STORE


def test_a_change_by_talk_reaches_every_page():
    assert schedule_sync.SYNC_BY_KIND["layout"] == "layout"
    assert 'userInfo["sync"] as? String == "layout"' in DELEGATE
    assert "post(name: .sandyLayoutChanged" in DELEGATE
    assert "publisher(for: .sandyLayoutChanged)" in TABS
    assert "LayoutStore.shared.load(api: state.api)" in TABS


def test_the_devices_part_leaves_out_the_devices_he_placed_on_its_page():
    body = CONTROL[CONTROL.index("private func roomDevices("):]
    assert "let placed = Set(page.page.visible.filter { $0.kind == .device }.map(\\.ref))" in body
    assert "!placed.contains($0.name)" in body


def test_the_engine_tests_run_in_ci():
    # CI's ios job runs the gate for the app, and the gate runs the engine's package tests.
    workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert "scripts/gate full --area app" in workflow
    gate = (ROOT / "scripts" / "gate" / "checks.py").read_text(encoding="utf-8")
    assert '["swift", "test"], cwd=ctx.root / "ios"' in gate
    assert '"app: layout engine tests", {"app"}, FULL, layout_engine_tests' in gate
    package = (ROOT / "ios" / "Package.swift").read_text(encoding="utf-8")
    assert 'path: "SandyApp/Features/Layout/Engine"' in package
    # Foundation only: the package compiles with no UI framework.
    for f in (LAYOUT / "Engine").glob("*.swift"):
        imports = set(re.findall(r"^import (\w+)", f.read_text(encoding="utf-8"), re.M))
        assert imports <= {"Foundation"}, f.name
