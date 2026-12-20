"""Outbound notification integrations for the SE-3 diagnostic console.

Only the Telegram transport lives here.  The package is import-safe: no
threads start and no network calls are made until a ``TelegramService`` is
constructed.
"""

from .telegram import TelegramError, TelegramService, register_routes

__all__ = ["TelegramError", "TelegramService", "register_routes"]
