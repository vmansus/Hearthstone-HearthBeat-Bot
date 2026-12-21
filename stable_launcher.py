"""Small installed entry point; it never starts games or owns a Worker."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import traceback

from src.stable_entry import data_directory,select_runtime,request_existing,atomic_json


def main(argv):
    data=data_directory(sys.executable);data.mkdir(parents=True,exist_ok=True)
    if argv[:1]==['--entry-check']:
        if len(argv)!=2:raise ValueError('Invalid entry check arguments')
        record=select_runtime(data)
        atomic_json(Path(argv[1]),dict(verified=True,version=record['version'],application=record['application'],data=str(data)))
        return 0
    if argv not in ([],['--background']):raise ValueError('Unsupported fixed launcher arguments')
    if request_existing(data):return 0
    record=select_runtime(data)
    environment=os.environ.copy();environment.update(EMBERARK_DATA_DIR=str(data),
        EMBERARK_CONFIG_PATH=str(data/'ui_config.json'),PYINSTALLER_RESET_ENVIRONMENT='1')
    application=Path(record['application'])
    executable=Path(record['launcher']) if record.get('mode','full')=='full' else application/'EmberArk.exe'
    subprocess.Popen([str(executable),*argv],cwd=executable.parent,env=environment,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    return 0


if __name__=='__main__':
    try:raise SystemExit(main(sys.argv[1:]))
    except Exception as error:
        data=data_directory(sys.executable);data.mkdir(parents=True,exist_ok=True)
        (data/'entry-error.log').write_text(traceback.format_exc(),encoding='utf8')
        if sys.argv[1:2]!=['--entry-check']:
            ctypes.windll.user32.MessageBoxW(None,str(error),'HearthBeat Bot',0x10)
        raise SystemExit(1)
