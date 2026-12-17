"""Separate writable user data from versioned application resources."""
import os
from pathlib import Path


def user_data_dir():
    override=os.environ.get('EMBERARK_DATA_DIR')
    return Path(override) if override else Path(os.environ.get('LOCALAPPDATA',Path.home()))/'EmberArk'


def config_path(resource_root):
    override=os.environ.get('EMBERARK_CONFIG_PATH')
    return Path(override) if override else Path(resource_root)/'ui_config.json'
