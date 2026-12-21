"""An account row as the app leaves it past its first screens: it has agreed to the AI services
(`users_store.needs_ai_consent`). Tests that write a row of their own start from this; a test
about the consent itself makes its row without it (`test_ai_consent.py`)."""
from app.features import users_store


def agreed(**row):
    return {**row, users_store.AI_CONSENT_FIELD: {"version": users_store.AI_CONSENT_VERSION}}
