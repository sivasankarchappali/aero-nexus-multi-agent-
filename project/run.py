"""Local development and Windows production runner (Waitress)."""

from __future__ import annotations

import os

from waitress import serve

from aeronexus import create_app

app = create_app()

if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "5000"))
    print(f"Starting AeroNexus on http://{host}:{port}")
    serve(app, host=host, port=port)
