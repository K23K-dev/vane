from __future__ import annotations

import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "quantdesk.app:app",
        host=os.environ.get("QUANTDESK_HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT") or os.environ.get("QUANTDESK_PORT", "8765")),
        reload=False,
    )


if __name__ == "__main__":
    main()
