"""Collectors de donnees : chaque source de marche implemente `BaseCollector`."""

from app.collectors.base import BaseCollector, RawListing
from app.collectors.demo import DemoCollector
from app.collectors.facebook import FacebookCollector
from app.collectors.registry import available_collectors, get_collector, get_enabled_collectors

__all__ = [
    "BaseCollector",
    "RawListing",
    "DemoCollector",
    "FacebookCollector",
    "available_collectors",
    "get_collector",
    "get_enabled_collectors",
]
