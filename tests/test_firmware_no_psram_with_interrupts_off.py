"""No PSRAM and no flash data are touched with interrupts off (0.13.25, 23 Dec 2026).

On 0.13.24 the board restarted with interrupt_watchdog 16 s into a call. The October note above
`s_ref_ring` in the voice files says this restart came once already from a PSRAM read inside a
spinlock while the other core wrote flash, and that pattern was back in sandy_events.c (whole
rows copied in PSRAM under its lock), in every audio stream buffer (FreeRTOS takes a stream
buffer's own lock, kept in its control block, on each send and receive, and the control block
was in PSRAM too), in xStreamBufferReset (it fills the buffer with interrupts off), in
status_set (its flash TABLE read under the lock) and on the two tasks with PSRAM stacks (a
queue copies its item into the task's stack with interrupts off). These checks read the
sources, so the pattern cannot come back by accident."""

from __future__ import annotations

import re
from pathlib import Path

from firmware_source import voice_source

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "firmware" / "brain-core" / "main"
SOURCES = sorted(MAIN.glob("*.c"))

_ENTER = re.compile(r"\b(?:port|task)ENTER_CRITICAL(?:_ISR|_SAFE)?\s*\(")
_EXIT = re.compile(r"\b(?:port|task)EXIT_CRITICAL(?:_ISR|_SAFE)?\s*\(")
_CALL = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
_NOT_CALLS = {"if", "for", "while", "switch", "return", "sizeof"}
# Plain copies, from ROM: nothing else is called with interrupts off.
_ALLOWED_CALLS = {"memcpy", "memset"}


def _code(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


def _regions(code: str):
    """The code from each ENTER_CRITICAL to the last EXIT_CRITICAL before the next ENTER: an
    early exit (`if (same) { EXIT; return; }`) does not end the region it returns from."""
    enters = list(_ENTER.finditer(code))
    for i, m in enumerate(enters):
        start = code.index(")", m.end()) + 1
        stop = enters[i + 1].start() if i + 1 < len(enters) else len(code)
        exits = list(_EXIT.finditer(code, start, stop))
        assert exits, "an ENTER_CRITICAL with no EXIT_CRITICAL after it"
        yield code[start:exits[-1].start()]


def _psram_names(code: str) -> set[str]:
    """Pointers this file points into PSRAM."""
    return set(re.findall(
        r"\b(\w+)\s*=\s*(?:heap_caps_[mc]alloc|heap_caps_realloc)\s*\([^;]*MALLOC_CAP_SPIRAM",
        code)) | set(re.findall(r"\b(\w+)\s*=\s*psram_stream_new\s*\(", code))


def _flash_tables(code: str) -> set[str]:
    """`static const` arrays: in flash, read through the cache."""
    return set(re.findall(r"\bstatic\s+const\b[^;={]*?\b(\w+)\s*\[[^\]]*\]\s*(?:\[[^\]]*\]\s*)*=",
                          code))


def _body(code: str, name: str) -> str:
    m = re.search(rf"\b{name}\s*\([^;{{]*\)\s*\{{", code)
    assert m, name
    i, depth = m.end() - 1, 0
    for j in range(i, len(code)):
        depth += {"{": 1, "}": -1}.get(code[j], 0)
        if depth == 0:
            return code[i:j + 1]
    raise AssertionError(name)


def test_the_checks_see_the_locks_there_are():
    found = {f.name for f in SOURCES if list(_regions(_code(f.read_text(encoding="utf-8"))))}
    assert {"sandy_events.c", "sandy_status.c"} <= found
    assert any(name.startswith("sandy_voice") for name in found)


def test_no_psram_pointer_is_touched_with_interrupts_off():
    bad = []
    voice_names = _psram_names(_code(voice_source()))
    assert "s_ref_ring" in voice_names   # one voice file fills it, another reads it under a lock
    for f in SOURCES:
        code = _code(f.read_text(encoding="utf-8"))
        names = voice_names if f.name.startswith("sandy_voice") else _psram_names(code)
        for region in _regions(code):
            bad += [f"{f.name}: {n}" for n in names if re.search(rf"\b{n}\b", region)]
    assert not bad, bad


def test_no_flash_table_is_read_with_interrupts_off():
    bad = []
    for f in SOURCES:
        code = _code(f.read_text(encoding="utf-8"))
        tables = _flash_tables(code)
        for region in _regions(code):
            bad += [f"{f.name}: {t}" for t in tables if re.search(rf"\b{t}\s*\[", region)]
    assert not bad, bad
    status = _code((MAIN / "sandy_status.c").read_text(encoding="utf-8"))
    assert "TABLE" in _flash_tables(status)   # the check does see the table it guards


def test_nothing_is_called_or_formatted_with_interrupts_off():
    bad = []
    for f in SOURCES:
        for region in _regions(_code(f.read_text(encoding="utf-8"))):
            if '"' in region:
                bad.append(f"{f.name}: a string (in flash)")
            calls = {c for c in _CALL.findall(region) if "EXIT_CRITICAL" not in c}
            calls -= _NOT_CALLS | _ALLOWED_CALLS
            bad += [f"{f.name}: {c}()" for c in sorted(calls)]
    assert not bad, bad


def test_the_events_ring_moves_rows_outside_its_lock():
    code = _code((MAIN / "sandy_events.c").read_text(encoding="utf-8"))
    assert "s_ring" in _psram_names(code)
    add = _body(code, "events_add")
    assert "s_ring[slot] = e;" in add and "s_written[slot] = true;" in add
    flush = _body(code, "events_flush")
    assert "const event_t e = s_ring[slot];" in flush
    assert "s_written[slot]" in flush


def test_no_freertos_object_keeps_its_lock_in_psram():
    """WithCaps(MALLOC_CAP_SPIRAM) puts the control block, and its spinlock, in PSRAM."""
    bad = []
    for f in sorted(MAIN.rglob("*.[ch]")):
        code = _code(f.read_text(encoding="utf-8"))
        for m in re.finditer(r"\bx(?:StreamBuffer|MessageBuffer|Queue|Semaphore\w*|EventGroup)"
                             r"Create\w*WithCaps\s*\(", code):
            bad.append(f"{f.name}: {m.group(0)}")
    assert not bad, bad
    helper = _code((MAIN / "include" / "sandy_psram.h").read_text(encoding="utf-8"))
    new = _body(helper, "psram_stream_new")
    assert "heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM)" in new
    assert "xStreamBufferCreateStatic(bytes, 1, store, ctl)" in new


def test_every_psram_stream_has_a_static_control_block():
    for f in SOURCES:
        code = _code(f.read_text(encoding="utf-8"))
        for ctl in re.findall(r"psram_stream_new\s*\([^,]+,\s*&(\w+)\)", code):
            assert re.search(rf"\bstatic\s+StaticStreamBuffer_t\b[^;]*\b{ctl}\b", code), \
                (f.name, ctl)


def test_no_stream_buffer_is_reset():
    """xStreamBufferReset fills the whole buffer with interrupts off: read it empty."""
    for f in SOURCES:
        code = _code(f.read_text(encoding="utf-8"))
        assert not re.search(r"\bx(?:Stream|Message)BufferReset\s*\(", code), f.name
    voice = _code(voice_source())
    assert "xStreamBufferReceive(s_preroll, tmp, sizeof(tmp), 0)" in _body(voice, "preroll_drop")


def test_a_task_on_a_psram_stack_takes_no_queue_item_into_it():
    """A queue copies its item out with interrupts off: into a static, never the stack."""
    bad = []
    for f in SOURCES:
        code = _code(f.read_text(encoding="utf-8"))
        for fn in re.findall(r"xTaskCreate\w*WithCaps\s*\(\s*(\w+)\s*,[^;]*MALLOC_CAP_SPIRAM",
                             code):
            body = _body(code, f"static void {fn}")
            for item in re.findall(r"\bxQueue(?:Receive|Peek)\s*\(\s*\w+\s*,\s*&(\w+)", body):
                if not re.search(rf"\bstatic\b[^;]*\b{item}\b", body):
                    bad.append(f"{f.name}: {fn} takes into {item} on its stack")
            if re.search(r"\b(?:accept|recv|send|select|lwip_\w+)\s*\(", body):
                bad.append(f"{f.name}: {fn} waits on lwIP on its stack")
    assert not bad, bad


def test_an_interrupt_handler_touches_no_psram_and_no_flash_table():
    bad = []
    for f in SOURCES:
        code = _code(f.read_text(encoding="utf-8"))
        names = _psram_names(code) | _flash_tables(code)
        for fn in re.findall(r"\bIRAM_ATTR\s+(\w+)\s*\(", code):
            body = _body(code, fn)
            bad += [f"{f.name}: {fn} {n}" for n in names if re.search(rf"\b{n}\b", body)]
    assert not bad, bad
