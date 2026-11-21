from collections.abc import Callable
from pathlib import Path

from jobfinder.config import StorageConfig
from jobfinder.storage.providers import SqliteStore, StoreClient


def _build_sqlite(path: Path) -> StoreClient:
    return SqliteStore(path=path)


_BUILDERS: dict[str, Callable[[Path], StoreClient]] = {
    "sqlite": _build_sqlite,
}


def build_store(config: StorageConfig, db_path: Path) -> StoreClient:
    """The configured store; a file-based one keeps its data in `db_path`."""
    try:
        builder = _BUILDERS[config.storage_type]
    except KeyError:
        supported = ", ".join(sorted(_BUILDERS))
        raise ValueError(
            f"Unsupported storage type {config.storage_type!r} (supported: {supported})"
        ) from None
    return builder(db_path)
