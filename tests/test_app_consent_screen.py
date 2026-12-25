"""The app asks before anything of his goes to the AI services (App Store 5.1.2(i)).

The consent screen comes right after sign-in, before setup and before the app, names each
kind of data and the service it goes to, in both languages, links the privacy policy and
the terms, and keeps his yes on the account (`POST /api/consent`). Saying no signs him out:
the app has nothing to offer without the services.
"""
import re
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "ios" / "SandyApp"


def _read(rel):
    return (APP / rel).read_text(encoding="utf-8")


def test_consent_comes_before_setup_and_the_app():
    state = _read("App/AppState.swift")
    assert re.search(r"enum Stage \{ case launching, auth, consent, onboarding, chat, updateRequired \}", state)
    assert "!consentGivenCached ? .consent : onboardingDoneCached ? .chat : .onboarding" in state
    # Launching straight into the app needs both, so a phone with no known yes is asked.
    assert "onboardingDoneCached && consentGivenCached" in state
    root = _read("App/SandyApp.swift")
    assert re.search(r"case \.consent:\s+ConsentView\(\)", root)


def test_his_yes_is_kept_on_the_account():
    view = _read("Features/Onboarding/ConsentView.swift")
    assert "state.giveConsent()" in view
    assert '"/api/consent", method: "POST"' in _read("Core/Networking/APIClient+Auth.swift")
    # No answer from the server is never taken for a yes.
    assert "consentNeeded ?? true" in _read("Core/Networking/APIClient+Auth.swift")


def test_no_signs_him_out():
    assert "state.signOut(" in _read("Features/Onboarding/ConsentView.swift")


def test_it_links_the_policy_and_the_terms():
    view = _read("Features/Onboarding/ConsentView.swift")
    assert "AppLinks.privacyPolicy" in view and "AppLinks.terms" in view


def test_each_service_is_named_in_both_languages():
    table = _read("Localization/L10n+Consent.swift")
    ar, en = table.split("en: [")
    for name in ("Microsoft Azure OpenAI", "OpenAI", "Google Gemini", "Exa", "Steel"):
        assert name in ar and name in en, name


def test_the_server_s_refusal_brings_him_back_to_the_consent_screen():
    # A new version of what is sent, or a yes the phone thought it had: the server answers
    # 403 `consent_needed` to everything but the consent screen's own routes, and the app
    # goes to that screen rather than showing an error on every tab.
    client = _read("Core/Networking/APIClient.swift")
    assert 'code == 403 && auth && machine == Self.consentCode' in client
    assert "onConsentNeeded?()" in client
    assert 'consentCode = "consent_needed"' in client
    state = _read("App/AppState.swift")
    assert "api.onConsentNeeded" in state
