"""The building blocks: log, lists, schedules, his tables (phase three) and his pages (phase four).

Read and written by the brain (phase 2), /api/entries|items|schedules|kinds and
the schedule runner (phase 3); bootstrap creates the indexes.
"""

from __future__ import annotations

from app.blocks import boards, changes, entries, events, items, schedules, tables


def init_blocks(mongo_db) -> None:
    """Create every block's indexes once, on the raw handle, like the other stores."""
    entries.init_entries_store(mongo_db)
    items.init_items_store(mongo_db)
    schedules.init_schedules_store(mongo_db)
    changes.init_changes_store(mongo_db)
    events.init_events(mongo_db)
    tables.init_tables(mongo_db)
    boards.init_boards(mongo_db)
