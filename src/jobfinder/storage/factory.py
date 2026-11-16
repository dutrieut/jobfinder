from collections.abc import Callable

from jobfinder.config import StorageConfig
from jobfinder.storage.providers import SqliteStore, StoreClient
from jobfinder.user_path import db_path


def _build_sqlite(cli_data_path: str | None) -> StoreClient:
    return SqliteStore(path=db_path(cli_data_path))


_BUILDERS: dict[str, Callable[[str | None], StoreClient]] = {
    "sqlite": _build_sqlite,
}


def build_store(config: StorageConfig, cli_data_path: str | None = None) -> StoreClient:
    try:
        builder = _BUILDERS[config.storage_type]
    except KeyError:
        supported = ", ".join(sorted(_BUILDERS))
        raise ValueError(
            f"Unsupported storage type {config.storage_type!r} (supported: {supported})"
        ) from None
    return builder(cli_data_path)
