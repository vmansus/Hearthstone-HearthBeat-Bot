"""Crash evidence and bounded recovery for one exact client installation."""
from pathlib import Path
import os
import time


class ClientExitProbe:
    def __init__(self, client):
        self.client=client
        self.handle=None
        try:
            import win32api
            self.handle=win32api.OpenProcess(0x1000|0x100000,False,client.pid)
        except Exception:
            pass

    def evidence(self, dump_root=None):
        # Retaining a query handle before exit preserves its exit code and
        # avoids accidentally querying a reused PID.
        if self.handle is not None:
            try:
                import win32process
                code=win32process.GetExitCodeProcess(self.handle)
                if code not in (0,259):return 'exit_code:'+hex(code & 0xffffffff)
            except Exception:
                pass
        root=Path(dump_root) if dump_root is not None else Path(os.environ.get('LOCALAPPDATA',''))/'CrashDumps'
        dump=root/f'Hearthstone.exe.{self.client.pid}.dmp'
        try:
            if dump.stat().st_mtime>=self.client.created_at:return 'crash_dump:'+dump.name
        except OSError:
            pass
        return None

    def close(self):
        if self.handle is not None:
            self.handle.Close();self.handle=None


class RecoveryBudget:
    def __init__(self, clock=time.monotonic, limit=3, window=1800):
        self.clock=clock;self.limit=limit;self.window=window;self.attempts=[]

    def reserve(self):
        now=self.clock();self.attempts=[at for at in self.attempts if now-at<self.window]
        if len(self.attempts)>=self.limit:return False
        self.attempts.append(now)
        return True

    def retry_delay(self):
        return min(60,15*2**max(0,len(self.attempts)-1))


class ClientHealthPoller:
    """Keep GUI responsive and confirm fatal screens with separate samples."""
    def __init__(self, client, dll, clock=time.monotonic, reader=None):
        from concurrent.futures import ThreadPoolExecutor
        from src.client_session_tools import ClientSessionTools
        self.client=client;self.clock=clock;self.next_at=0;self.future=None
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='client-health')
        self.reader=reader or ClientSessionTools(client.pid,client.executable,dll,'game_info')
        self.last=None;self.fatal_count=0;self.closed=False
        from threading import Event
        self.closed_event=Event()

    def poll(self):
        if self.closed:return None
        if self.future is not None and self.future.done():
            future,self.future=self.future,None
            try:
                info=future.result()
                self.last=dict(info,observed_at=self.clock())
                self.fatal_count=self.fatal_count+1 if info.get('scene')=='FATAL_ERROR' else 0
            except Exception:
                self.last=None;self.fatal_count=0
        if self.future is None and self.clock()>=self.next_at:
            self.future=self.executor.submit(self.reader.execute)
            self.next_at=self.clock()+2
        return self.last

    def confirmed_fatal(self):
        sample=self.poll()
        return bool(self.fatal_count>=2 and sample and sample.get('scene')=='FATAL_ERROR'
                    and self.clock()-sample['observed_at']<5)

    def close(self):
        if self.closed:return
        self.closed=True
        future=self.future
        def cleanup(_=None):
            try:self.reader.close()
            except Exception:pass
            finally:self.closed_event.set()
        if future is not None and not future.done():future.add_done_callback(cleanup)
        else:cleanup()
        self.executor.shutdown(wait=False,cancel_futures=True)

    def wait_closed(self,timeout=3):
        return self.closed_event.wait(timeout)


class WorkerHealthFile:
    """The desktop must not attach to the same engine tick as its Worker."""
    in_worker=True
    def __init__(self, path, game_pid, worker_pid, clock=time.time):
        self.path=Path(path);self.game_pid=game_pid;self.worker_pid=worker_pid;self.clock=clock
        self.sequence=None;self.fatal_count=0;self.last=None
    def confirmed_fatal(self):
        from src.component_packet_store import read_packet
        try:packet=read_packet(self.path)
        except (OSError,ValueError):return False
        if (packet.get('game_pid')!=self.game_pid or packet.get('worker_pid')!=self.worker_pid
                or not 0<=self.clock()-packet.get('at',0)<8):return False
        if packet.get('sequence')!=self.sequence:
            self.sequence=packet.get('sequence');self.last=packet
            self.fatal_count=self.fatal_count+1 if packet.get('scene')=='FATAL_ERROR' else 0
        return self.fatal_count>=2 and packet.get('scene')=='FATAL_ERROR'
    def close(self):pass
    def wait_closed(self,timeout=3):return True


class WorkerHealthPublisher:
    def __init__(self, reader, path, worker_pid, game_pid):
        from threading import Event
        self.reader=reader;self.path=Path(path);self.worker_pid=worker_pid;self.game_pid=game_pid
        self.stopped=Event();self.thread=None
    def start(self):
        from threading import Thread
        from src.component_packet_store import PacketPublisher
        def run():
            writer=PacketPublisher(self.path);sequence=0
            try:
                while not self.stopped.is_set():
                    try:
                        result=self.reader.execute();sequence+=1
                        import sys
                        ui_reader=getattr(sys.modules.get('click'),'ui_reader',None)
                        ui=getattr(ui_reader,'cached',None)
                        extra={'action_ui':{'available':False}}
                        if ui_reader is not None and (not isinstance(ui,dict) or time.monotonic()-ui.get('received_monotonic',0)>=3):
                            try:ui=ui_reader.snapshot(.5)
                            except Exception:ui=None
                        if isinstance(ui,dict) and time.monotonic()-ui.get('received_monotonic',0)<3:
                            extra['action_ui']=dict(available=True,game_busy=ui.get('game_busy'),input_enabled=ui.get('input_enabled'),
                                choice_ready=bool((ui.get('choice') or {}).get('shown') and any(
                                    c.get('choice_ready') is not False for c in (ui.get('choice') or {}).get('cards',[]))))
                        writer.publish(dict(result,at=time.time(),sequence=sequence,worker_pid=self.worker_pid,game_pid=self.game_pid,**extra))
                    except Exception:pass
                    self.stopped.wait(2)
            finally:self.reader.close()
        self.thread=Thread(target=run,name='worker-health',daemon=True);self.thread.start()
    def close(self):
        self.stopped.set()
        if self.thread is not None:self.thread.join(2)


def rebind_validation_plan(path, old_game_pid, new_game_pid, old_worker_pid):
    """Carry only this Worker's active test through a verified new client."""
    from src.component_packet_store import read_packet,PacketPublisher
    path=Path(path)
    if not path.is_file():return False
    plan=read_packet(path)
    if (plan.get('state')!='active' or plan.get('game_pid')!=old_game_pid
            or plan.get('worker_pid') not in (None,old_worker_pid)):return False
    plan.update(game_pid=new_game_pid,worker_pid=None)
    plan['recovered_from_game_pid']=old_game_pid
    PacketPublisher(path).publish(plan)
    return True
