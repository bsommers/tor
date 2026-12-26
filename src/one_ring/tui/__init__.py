"""Textual interface. Read-only: it shows the index and changes nothing in any repo."""

from .app import OneRingApp


def run_tui(ring, theme: str = "") -> None:
    OneRingApp(ring, theme=theme).run()
