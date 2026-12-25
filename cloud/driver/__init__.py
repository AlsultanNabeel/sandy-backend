"""The browser's driver: browser-use, and nothing of the server.

browser-use reads whatever a page says and carries dozens of libraries, so it is kept apart from
the server's keys. This package is all that touches it, and imports nothing of `app`
(`tests/test_browser_driver.py`): the server decides, this only drives.

It runs in one of two places, the same code in both (`agent.run`):

  * in the server's own process, given its desk (`features/browser_agent.Desk`) directly;
  * on a machine of its own that holds no key (`python -m driver`, ARCHITECTURE_MAP §2.4g), where
    the desk is a socket to the server (`integrations/driver_link`).
"""

# What the two sides say to each other; raised when a message changes meaning.
PROTO = 1
# The header a machine's ticket, and each run's ticket to its page, is shown in.
TICKET = "X-Sandy-Ticket"
CONTROL_PATH, PAGE_PATH = "/driver", "/driver/page"
# What the machine is started with, and all it is given.
SERVER_VAR, TICKET_VAR = "SANDY_DRIVER_SERVER", "SANDY_DRIVER_TICKET"
