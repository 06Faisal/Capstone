"""The exact question the app sends to Gemini about a new product, read from backend/app/ai.py (not copied), so the
eval always tests what the app really sends. Needs only plain Python: the app itself is not imported."""
import ast
from pathlib import Path

AI = Path(__file__).resolve().parent.parent / "backend" / "app" / "ai.py"


def _prompt() -> str:
    for node in ast.parse(AI.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "PROMPT" for t in node.targets):
            return ast.literal_eval(node.value)
    raise RuntimeError(f"PROMPT not found in {AI}")


def traits_prompt(context):
    v = context["vars"]
    return _prompt().format(name=v["name"], category=v["category"])
