"""WSGI production entrypoint for Gunicorn / Waitress."""

from aeronexus import create_app

app = create_app()
