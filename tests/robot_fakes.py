"""What a robot says on its control link, and a server end that records what it is sent."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from app.api import control_ws
from app.integrations.robot_link import Link, RobotLinks, Sent


def says(node_id: str, body: Dict[str, Any], limited: bool = False) -> None:
    """The robot opens its link and says what it is; ``{"online": False}`` is the link closing."""
    link = Link(None, node_id, limited)
    if body.get("online") is False:
        control_ws._gone(link)
    else:
        control_ws._info(link, body)


def beats(node_id: str, body: Dict[str, Any], limited: bool = False) -> None:
    """A heartbeat on a link already open."""
    control_ws._beat(Link(None, node_id, limited), body)


def event(node_id: str, body: Any) -> None:
    control_ws._event(Link(None, node_id, False), body)


def ir_code(node_id: str, code: str) -> None:
    control_ws._ir(Link(None, node_id, False), code)


class Robots(RobotLinks):
    """Every robot is there and takes what it is sent, unless ``answer`` says otherwise. The
    real checks (whose device, which channel) still run."""

    def __init__(self, answer: Sent = Sent(True)) -> None:
        super().__init__()
        self.sent: List[Tuple[str, str]] = []
        self.answer = answer

    def _command(self, address: str, value: str) -> Sent:
        if self.answer.why != "offline":
            self.sent.append((address, value))
        return self.answer


def install(monkeypatch, answer: Sent = Sent(True)) -> Robots:
    robots = Robots(answer)
    monkeypatch.setattr("app.integrations.robot_link.get_robot_link", lambda: robots)
    return robots
