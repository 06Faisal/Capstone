"""Entry point: python app.py, then open http://127.0.0.1:8000

Puts `src` on the path so the package runs from a clone with no install step.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("coldchain.api.server:app", host="127.0.0.1", port=8000, reload=False)
