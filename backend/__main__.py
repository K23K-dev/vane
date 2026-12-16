from __future__ import annotations

import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "backend.main:app",
        host=os.environ.get("VANE_HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT") or os.environ.get("VANE_PORT", "8765")),
        reload=False,
    )


if __name__ == "__main__":
    main()
