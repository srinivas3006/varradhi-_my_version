"""Utility package exports for apps.core.utils

Expose commonly used helpers so static analyzers can resolve imports
like `from apps.core.utils import structured_log`.
"""
from .logging import structured_log

__all__ = ['structured_log']
