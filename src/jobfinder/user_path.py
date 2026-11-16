import os
from pathlib import Path

from platformdirs import user_config_path, user_data_path

JOBFINDER_CONFIG_ENV = "JOBFINDER_CONFIG_PATH"
JOBFINDER_DATA_ENV = "JOBFINDER_DATA_PATH"
_APPNAME = "jobfinder"


def config_dir(cli_config_path: str | None = None) -> Path:
    if cli_config_path is not None:
        return Path(cli_config_path)
    if env := os.environ.get(JOBFINDER_CONFIG_ENV):
        return Path(env)
    return user_config_path(_APPNAME, appauthor=False, roaming=True)


def data_dir(cli_data_path: str | None = None) -> Path:
    if cli_data_path is not None:
        return Path(cli_data_path)
    if env := os.environ.get(JOBFINDER_DATA_ENV):
        return Path(env)
    return user_data_path(_APPNAME, appauthor=False)


def db_path(cli_data_path: str | None = None) -> Path:
    return data_dir(cli_data_path) / "jobfinder.db"
