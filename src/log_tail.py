"""Non-blocking incremental file reader with exact offsets and partial-line safety."""
from dataclasses import dataclass
from pathlib import Path
import re

_CREATE_GAME = re.compile(rb'(?m)^D \d{2}:\d{2}:\d{2}\.\d{7} GameState\.DebugPrint(?:Game|Power)\(\) -[ \t]*CREATE_GAME[ \t]*\r?\n')


def latest_game_offset(path,chunk_size=256*1024):
    """Locate the latest complete game header without reading earlier games."""
    with Path(path).open('rb') as stream:
        stream.seek(0,2);end=stream.tell();carry=b''
        while end:
            start=max(0,end-chunk_size);stream.seek(start)
            data=stream.read(end-start)+carry
            for match in reversed(list(_CREATE_GAME.finditer(data))):
                if match.start()==0 and start:
                    stream.seek(start-1)
                    if stream.read(1)!=b'\n':continue
                return start+match.start()
            newline=data.find(b'\n')
            carry=data[:newline+1] if newline>=0 else data
            end=start
    return 0


@dataclass(frozen=True)
class TailLine:
    start:int
    end:int
    text:str


class LogTail:
    def __init__(self,path_provider,*,latest_game_only=False):
        self.path_provider=path_provider
        self.path=None
        self.offset=0
        self.generation=0
        self.available=False
        self.latest_game_only=latest_game_only

    def poll(self):
        path=self.path_provider()
        self.available=path is not None
        if path is None:return []
        path=Path(path)
        if path!=self.path or path.stat().st_size<self.offset:
            self.path=path;self.offset=latest_game_offset(path) if self.latest_game_only else 0;self.generation+=1
        result=[]
        with path.open('rb') as stream:
            stream.seek(self.offset)
            while True:
                start=stream.tell();raw=stream.readline()
                if not raw or not raw.endswith(b'\n'):break
                self.offset=stream.tell()
                result.append(TailLine(start,self.offset,raw.decode('utf8',errors='replace').rstrip('\r\n')))
        return result
