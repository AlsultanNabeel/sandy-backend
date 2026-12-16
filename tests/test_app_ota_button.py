"""The app's «check for updates» button (`ControlView.nodeRow`, `DevicesStore.checkForUpdate`)
agrees with the server: it shows only with the server's switch, by the same name, and it
says the robot is checking only when the server answered that the ask went out."""
from pathlib import Path

from app.features import ota_check

CONTROL = Path(__file__).resolve().parent.parent / "ios" / "SandyApp" / "Features" / "Control"
VIEW = (CONTROL / "ControlView.swift").read_text(encoding="utf-8")
STORE = (CONTROL / "DevicesStore.swift").read_text(encoding="utf-8")


def test_the_button_shows_only_with_the_servers_switch():
    assert f'static let flag = "{ota_check.FLAG}"' in STORE
    gate = VIEW.index("if RobotUpdateAccess.shows(on: state.serverFeatures.on) {")
    button = VIEW.index('lang.s("control.node.update.check")')
    assert gate < button < VIEW.index("\n                    }\n", gate)


def test_checking_is_said_only_after_the_server_said_it_went_out():
    start = STORE.index("func checkForUpdate(")
    body = STORE[start:STORE.index("\n    }\n", start)]
    asked = body.index('notify(force ? "control.node.update.forced" : "control.node.update.asked")')
    assert body.index("try await api.checkNodeForUpdate(") < asked < body.index("} catch")
    for code, key in (("already_asked", "already"), ("offline", "offline")):
        assert f'error.code == "{code}"' in body and f'"control.node.update.{key}"' in body


def test_the_robot_row_shows_its_firmware_version_when_it_has_one():
    """`GET /api/nodes` carries `firmware_version`; a board never heard from has none, and
    then nothing is shown rather than «Version »."""
    start = VIEW.index("private func nodeRow(")
    row = VIEW[start:VIEW.index("if !store.demo {", start)]
    guard = row.index("if !node.firmwareVersion.isEmpty {")
    assert guard < row.index('lang.s("control.node.firmware"), node.firmwareVersion')


def test_update_now_is_its_own_button_behind_the_same_switch():
    gate = VIEW.index("if RobotUpdateAccess.shows(on: state.serverFeatures.on) {")
    end = VIEW.index("\n                    }\n", gate)
    block = VIEW[gate:end]
    assert "checkForUpdate(api: state.api, node: node, force: true)" in block
    assert 'lang.s("control.node.update.now")' in block
    start = STORE.index("func checkForUpdate(")
    body = STORE[start:STORE.index("\n    }\n", start)]
    assert "checkNodeForUpdate(nodeId: node.nodeId, force: force)" in body
    assert '"control.node.update.forced"' in body
