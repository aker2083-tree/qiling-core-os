"""QiLing Core OS v0.2: bounded, evidence-based experience reuse.

Standard-library prototype. Providers supply task executors and verifiers.
Local SQLite state is not a model weight update, identity proof, or consciousness.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
import math
import os
import sqlite3
from typing import Any, Callable, Iterable
import uuid

SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Task:
    scope: str                 # explicit task family / policy revision
    payload: Any               # transient: never persisted by this module


@dataclass(frozen=True)
class Strategy:
    key: str                   # stable, versioned identifier, e.g. lookup@1
    execute: Callable[[Any], Any]


@dataclass(frozen=True)
class Assessment:
    passed: bool
    score: float               # task-specific, higher is better; 0..1
    reason_code: str           # short, non-sensitive, machine-readable evidence label

    def __post_init__(self):
        if type(self.passed) is not bool:
            raise ValueError("passed must be a boolean")
        if not isinstance(self.score, (float, int)) or isinstance(self.score, bool):
            raise ValueError("score must be numeric")
        if not math.isfinite(self.score) or not 0 <= self.score <= 1:
            raise ValueError("score must be finite and in [0, 1]")
        _identifier(self.reason_code, "reason_code")


@dataclass(frozen=True)
class Experience:
    run_id: str
    attempt: int
    scope: str
    strategy: str
    timestamp: str
    status: str                # verified, execution_error, verification_error
    passed: bool | None
    score: float | None
    reason_code: str


@dataclass(frozen=True)
class Prior:
    key: str
    verified: int
    passes: int
    pass_estimate: float
    mean_quality: float | None
    last_reason_codes: tuple[str, ...]


@dataclass
class RunResult:
    run_id: str
    initial_context: tuple[Prior, ...]
    attempts: list[Experience]
    output: Any = None

    @property
    def passed(self) -> bool:
        return any(e.passed is True for e in self.attempts)


def _identifier(value: str, field: str) -> str:
    if (not isinstance(value, str) or not value or len(value) > 120
            or any(not (c.isalnum() or c in "._-:@/") for c in value)):
        raise ValueError(f"{field} must be a short identifier, not free text")
    return value


class ExperienceStore:
    """Append-only by API; a local operator can still alter/delete SQLite data.

    Each attempted action produces an event. Only verified attempts are eligible
    for learning; unknown outcomes are recorded but not scored as failures.
    Store locally, outside the public source repository. No raw payloads/outputs.
    """

    def __init__(self, path: str | Path):
        self.path = str(Path(path).expanduser().resolve())
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        # New local state is owner-only by default on POSIX; an existing DB
        # and its parent directory remain under the operator's access controls.
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        with self._connect() as db:
            # Transactional initialization; fail rather than silently downgrade.
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, SCHEMA_VERSION):
                raise RuntimeError(f"Unsupported experience schema: {version}")
            db.execute("""
                CREATE TABLE IF NOT EXISTS experiences (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    attempt INTEGER NOT NULL CHECK(attempt > 0),
                    scope TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN
                        ('verified','execution_error','verification_error')),
                    passed INTEGER,
                    score REAL,
                    reason_code TEXT NOT NULL,
                    UNIQUE(run_id, attempt),
                    CHECK((status='verified' AND passed IS NOT NULL
                           AND passed IN (0,1) AND score IS NOT NULL
                           AND score BETWEEN 0 AND 1)
                          OR (status!='verified' AND passed IS NULL AND score IS NULL))
                )
            """)
            db.execute("""CREATE INDEX IF NOT EXISTS idx_experience_scope_strategy
                          ON experiences(scope, strategy, status, seq DESC)""")
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def append(self, event: Experience) -> None:
        _identifier(event.scope, "scope")
        _identifier(event.strategy, "strategy")
        _identifier(event.reason_code, "reason_code")
        with self._connect() as db:
            db.execute("""
                INSERT INTO experiences
                    (run_id, attempt, scope, strategy, timestamp, status,
                     passed, score, reason_code)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (event.run_id, event.attempt, event.scope, event.strategy,
                  event.timestamp, event.status, event.passed,
                  event.score, event.reason_code))

    def prior(self, scope: str, key: str, limit: int = 30) -> Prior:
        """Select recent, verified experiences for this exact scope and version."""
        _identifier(scope, "scope")
        _identifier(key, "strategy")
        if not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        with self._connect() as db:
            rows = db.execute("""
                SELECT passed, score, reason_code FROM experiences
                WHERE scope=? AND strategy=? AND status='verified'
                ORDER BY seq DESC LIMIT ?
            """, (scope, key, limit)).fetchall()
        # Laplace smoothing: unknown strategy has prior 0.5; evidence can
        # overturn preferences. A rolling window avoids permanent lock-in.
        n = len(rows)
        passes = sum(r["passed"] for r in rows)
        quality = sum(r["score"] for r in rows) / n if n else None
        return Prior(key, n, passes, (passes + 1) / (n + 2),
                     quality, tuple(r["reason_code"] for r in rows[:3]))

    def history(self, scope: str, limit: int = 100) -> list[dict[str, Any]]:
        _identifier(scope, "scope")
        if not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connect() as db:
            return [dict(row) for row in db.execute("""
                SELECT * FROM experiences WHERE scope=?
                ORDER BY seq DESC LIMIT ?
            """, (scope, limit)).fetchall()]


class QiLingCoreV02:
    """Observe -> evaluate -> record -> select with past evidence on next run.

    The caller defines allowed strategies, scope and an independent verifier.
    Only these allowed callbacks are executed. No self-modifying code, network
    calls, scheduling, secrets handling or privilege changes are included.
    """

    def __init__(self, store: ExperienceStore, *,
                 history_window: int = 30, memory_enabled: bool = True):
        if type(history_window) is not int or not 1 <= history_window <= 500:
            raise ValueError("history_window must be between 1 and 500")
        self.store = store
        self.history_window = history_window
        self.memory_enabled = memory_enabled

    def context(self, scope: str, strategies: Iterable[Strategy]) -> tuple[Prior, ...]:
        # Proactive: assemble structured prior trajectory before choosing,
        # not just when a task explicitly requests a memory lookup.
        return tuple(
            self.store.prior(scope, s.key, self.history_window)
            if self.memory_enabled else Prior(s.key, 0, 0, .5, None, ())
            for s in strategies
        )

    def rank(self, scope: str, strategies: list[Strategy]) -> list[Strategy]:
        priors = {p.key: p for p in self.context(scope, strategies)}
        return sorted(strategies, key=lambda s: (
            -priors[s.key].pass_estimate,
            -(priors[s.key].mean_quality
              if priors[s.key].mean_quality is not None else .5),
        ))

    def run(self, task: Task, strategies: Iterable[Strategy],
            verify: Callable[[Any, Any], Assessment], *,
            max_attempts: int = 1) -> RunResult:
        _identifier(task.scope, "scope")
        choices = list(strategies)
        if not choices:
            raise ValueError("at least one allowed strategy is required")
        keys = [_identifier(s.key, "strategy") for s in choices]
        if len(keys) != len(set(keys)):
            raise ValueError("strategy keys must be unique")
        if type(max_attempts) is not int or not 1 <= max_attempts <= len(choices):
            raise ValueError("max_attempts must be between 1 and choice count")

        run_id = uuid.uuid4().hex
        initial = self.context(task.scope, choices)
        report = RunResult(run_id, initial, [])
        remaining = choices.copy()
        # Each allowed strategy can be tried at most once per run.
        for attempt in range(1, max_attempts + 1):
            strategy = self.rank(task.scope, remaining)[0]
            remaining.remove(strategy)
            timestamp = datetime.now(timezone.utc).isoformat()
            try:
                output = strategy.execute(task.payload)
            except Exception:
                # Do not persist exception strings; they may contain secrets.
                event = Experience(run_id, attempt, task.scope, strategy.key,
                                   timestamp, "execution_error", None, None,
                                   "execution_exception")
            else:
                try:
                    assessment = verify(task.payload, output)
                    if not isinstance(assessment, Assessment):
                        raise TypeError("verifier must return Assessment")
                except Exception:
                    event = Experience(run_id, attempt, task.scope, strategy.key,
                                       timestamp, "verification_error", None, None,
                                       "verifier_exception")
                else:
                    event = Experience(run_id, attempt, task.scope, strategy.key,
                                       timestamp, "verified", assessment.passed,
                                       float(assessment.score), assessment.reason_code)
                    report.output = output
            self.store.append(event)
            report.attempts.append(event)
            if event.passed is True or event.status == "verification_error":
                # Stop when evidence is successful or cannot be trusted.
                break
        return report


def explain(result: RunResult) -> dict[str, Any]:
    """Auditable decision summary; intentionally excludes raw task/output."""
    return {
        "run_id": result.run_id,
        "passed": result.passed,
        "initial_context": [asdict(p) for p in result.initial_context],
        "attempts": [asdict(e) for e in result.attempts],
    }
