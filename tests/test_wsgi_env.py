"""Production's entrypoint never lets a `.env` file override the platform's config vars: a
stray file in the slug would otherwise replace Heroku's keys and database with its own."""
import ast
from pathlib import Path


def test_production_loads_a_dotenv_without_overriding_the_platform():
    src = (Path(__file__).resolve().parents[1] / "cloud" / "wsgi.py").read_text(encoding="utf-8")
    calls = [n for n in ast.walk(ast.parse(src))
             if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "load_dotenv"]
    assert calls
    for call in calls:
        override = {k.arg: k.value for k in call.keywords}.get("override")
        assert override is None or (isinstance(override, ast.Constant) and override.value is False)
