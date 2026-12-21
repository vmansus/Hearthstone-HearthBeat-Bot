"""Separate writable user data from versioned application resources."""
import os
import sys
from pathlib import Path


def user_data_dir():
    override=os.environ.get('EMBERARK_DATA_DIR')
    return Path(override) if override else Path(os.environ.get('LOCALAPPDATA',Path.home()))/'EmberArk'


def config_path(resource_root):
    override=os.environ.get('EMBERARK_CONFIG_PATH')
    if override:return Path(override)
    if getattr(sys,'frozen',False):return user_data_dir()/'ui_config.json'
    return Path(resource_root)/'ui_config.json'
