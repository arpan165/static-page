"""Multi-schema JSON parser producing a unified, customer-partitioned JSONL output."""

from .pipeline import RunReport, run

__all__ = ["run", "RunReport"]
