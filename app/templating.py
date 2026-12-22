"""Jinja2 templates, shared by all routes."""

from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.config import MOROCCO

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


def label(value: str) -> str:
    """in_progress -> In progress"""
    return value.replace("_", " ").capitalize()


def duration(value) -> str:
    """2 days, 3 h, 5 min: only the two largest units, which is enough to compare."""
    minutes = int(value.total_seconds()) // 60
    days, hours, minutes = minutes // 1440, minutes % 1440 // 60, minutes % 60
    if days:
        return f"{days} day{'s' if days > 1 else ''} {hours} h"
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min" if minutes > 0 else "Less than 1 min"


templates.env.filters["label"] = label
templates.env.filters["duration"] = duration
templates.env.filters["datetime"] = lambda value: (
    value.astimezone(MOROCCO).strftime("%d/%m/%Y %H:%M")
)
templates.env.globals["STATUS_COLORS"] = {
    "open": "secondary",
    "assigned": "info",
    "in_progress": "primary",
    "closed": "success",
    "cancelled": "dark",
}

# Side bar: group, then (text, address, start of the addresses of its pages).
templates.env.globals["NAVIGATION"] = [
    (
        "Maintenance",
        [("Interventions", "/", "/interventions"), ("Reports", "/reports", "/reports")],
    ),
    ("Inventory", [("Stock", "/stock", "/stock")]),
    (
        "Data",
        [("Imports", "/imports", "/imports"), ("Reference data", "/reference/sites", "/reference")],
    ),
]
