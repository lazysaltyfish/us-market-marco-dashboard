"""Shared pytest fixtures: offline network guard, seed_dir, and session-scoped seed-loaded tmp_db."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from tracker import db
from tracker.config import SEED_DIR
from tracker.fetchers.seed_loader import import_seeds
from tracker.fetchers.stitcher import rebuild_composites


class NetworkBlockedError(RuntimeError):
    """Raised when a non-live test attempts to open a network socket."""


@pytest.fixture(autouse=True)
def _block_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Block all socket.connect calls unless the test carries @pytest.mark.live or @pytest.mark.browser."""
    if request.node.get_closest_marker("live") is not None:
        return
    if request.node.get_closest_marker("browser") is not None:
        return

    def _guard(*args, **kwargs):
        raise NetworkBlockedError(
            f"Outbound network blocked during offline test {request.node.nodeid!r} (args={args!r})"
        )

    monkeypatch.setattr(socket.socket, "connect", _guard)
    monkeypatch.setattr(socket.socket, "connect_ex", _guard)


@pytest.fixture(scope="session")
def seed_dir() -> Path:
    """Path to committed real seed CSV snapshots (data/seed)."""
    return SEED_DIR


@pytest.fixture(scope="session")
def tmp_db(tmp_path_factory: pytest.TempPathFactory, seed_dir: Path):
    """Session-scoped SQLite connection loaded offline from committed data/seed/ + stitched composites."""
    db_path = tmp_path_factory.mktemp("seed_db") / "market_tracker.sqlite3"
    conn = db.connect(db_path)
    import_seeds(conn, seed_dir=seed_dir, stitch=False)
    rebuild_composites(conn)
    yield conn
    conn.close()


@pytest.fixture()
def empty_db(tmp_path: Path):
    """Function-scoped empty migrated SQLite connection for isolated mutation tests."""
    conn = db.connect(tmp_path / "empty.sqlite3")
    yield conn
    conn.close()
