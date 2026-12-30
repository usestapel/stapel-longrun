"""Run a long command while nobody waits for it. See ``cli`` for the command line."""
from .cli import GREEN, LOST, RED, RUNNING, LongrunError, Result, runs, start, status, stop, wait

__all__ = ["GREEN", "LOST", "RED", "RUNNING", "LongrunError", "Result", "runs", "start", "status", "stop", "wait"]
__version__ = "0.1.0"
