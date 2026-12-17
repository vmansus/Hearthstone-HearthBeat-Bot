"""Scoped recovery of one HSAng installation after actionable recommendations stop."""
from pathlib import Path
import json,time
from src.component_packet_store import read_packet,PacketPublisher


class GuardedBoxLaunch:
    """Arm activation protection before a new process executes application code."""
    def __init__(self, executable, arguments=(), *, device=None, cancelled=lambda:False):
        import frida,psutil
        from src.background_launch import FOCUS_SOURCE
        self.device=device or frida.get_local_device()
        self.pid=None;self.session=None;self.script=None;self.resumed=False
        self.executable=Path(executable).resolve()
        try:
            if cancelled():raise RuntimeError('box_recovery_cancelled')
            self.pid=self.device.spawn([str(self.executable),*arguments],cwd=str(self.executable.parent))
            if Path(psutil.Process(self.pid).exe()).resolve()!=self.executable:raise RuntimeError('box_launch_identity_changed')
            self.session=self.device.attach(self.pid)
            self.script=self.session.create_script(FOCUS_SOURCE);self.script.load()
            if self.script.exports_sync.status().get('armed') is not True:raise RuntimeError('box_focus_guard_not_armed')
            if cancelled():raise RuntimeError('box_recovery_cancelled')
            self.device.resume(self.pid);self.resumed=True
        except Exception:
            if self.pid is not None:
                try:self.device.kill(self.pid)
                except Exception:pass
            self.close();raise
    def close(self):
        if self.script is not None:
            try:self.script.exports_sync.release()
            except Exception:pass
            self.script=None
        if self.session is not None:
            try:self.session.detach()
            except Exception:pass
            self.session=None


class BoundBoxRestarter:
    def __init__(self, pid, executable, game_pid, cancelled=lambda:False):
        import psutil
        self.game_pid=int(game_pid);self.executable=Path(executable).resolve();self.cancelled=cancelled
        process=psutil.Process(int(pid))
        if Path(process.exe()).resolve()!=self.executable or process.name().casefold()!='hsang.exe':raise RuntimeError('box_binding_changed')
        self.created=process.create_time();self.pid=process.pid
        self.arguments=process.cmdline()[1:]
        self.guard=None;self.release_at=0
    def maintain(self):
        if self.guard is not None and time.monotonic()>=self.release_at:
            self.guard.close();self.guard=None
    def restart(self):
        import psutil
        from src.box_component_collector import resolve_box_process
        if self.cancelled():raise RuntimeError('box_recovery_cancelled')
        games=[]
        for process in psutil.process_iter(['name']):
            if (process.info.get('name') or '').casefold()=='hearthstone.exe':games.append(process.pid)
        if games!=[self.game_pid] and set(games)!={self.game_pid}:raise RuntimeError('box_may_be_shared_with_another_client')
        pid,exe=resolve_box_process(self.pid,self.executable)
        process=psutil.Process(pid)
        if pid!=self.pid or process.create_time()!=self.created:
            # A manual restart already replaced our instance: reconnect to it,
            # never terminate a newly discovered process on an old request.
            self.pid=pid;self.created=process.create_time();self.arguments=process.cmdline()[1:]
            return pid,False
        if Path(process.exe()).resolve()!=self.executable or not process.is_running():raise RuntimeError('box_binding_changed')
        if self.cancelled():raise RuntimeError('box_recovery_cancelled')
        self.close()
        process.terminate();process.wait(5)
        if self.cancelled():raise RuntimeError('box_recovery_cancelled')
        self.guard=GuardedBoxLaunch(self.executable,self.arguments,cancelled=self.cancelled)
        self.pid=self.guard.pid;self.created=psutil.Process(self.pid).create_time();self.release_at=time.monotonic()+45
        return self.pid,True
    def close(self):
        if self.guard is not None:self.guard.close();self.guard=None


class BoxRecoveryController:
    """Heartbeat alone is never evidence of a working recommendation feed."""
    def __init__(self, game_pid, state_path, clock=time.time):
        self.game_pid=int(game_pid);self.clock=clock;self.writer=PacketPublisher(state_path)
        self.attempts=[];self.keys=set();self.last_at=0;self.status='idle';self.error=None
        try:
            old=read_packet(state_path)
            if old.get('game_pid')==self.game_pid:
                self.attempts=old.get('attempts',[]);self.keys={tuple(x) for x in old.get('match_keys',[])};self.last_at=old.get('last_at',0)
        except (OSError,ValueError):pass
    def reserve(self, request, match, health):
        now=self.clock()
        if (request.get('state')!='requested' or request.get('game_pid')!=self.game_pid
                or not 0<=now-request.get('updated_at',0)<4
                or request.get('match_id')!=match.match_id
                or request.get('session_id')!=getattr(match,'session_id',None)
                or match.phase not in ('mulligan','player_turn')):return False
        if (health.get('game_pid')!=self.game_pid or not 0<=now-health.get('at',0)<8
                or health.get('scene')!='GAMEPLAY'):return False
        ui=health.get('action_ui') or {}
        if ui.get('available') is not True:return False
        if (ui.get('game_busy') is True or ui.get('input_enabled') is False) and not ui.get('choice_ready'):return False
        key=(request.get('session_id'),request.get('match_id'))
        self.attempts=[at for at in self.attempts if 0<=now-at<1800]
        if key in self.keys or now-self.last_at<120:return False
        if len(self.attempts)>=2:
            self.status='exhausted';self.error='box_restart_budget_exhausted';self.save();return False
        self.attempts.append(now);self.keys.add(key);self.last_at=now;self.status='restarting';self.error=None;self.save();return True
    def save(self):
        self.writer.publish(dict(game_pid=self.game_pid,attempts=self.attempts,match_keys=[list(k) for k in self.keys],last_at=self.last_at,status=self.status,error=self.error,updated_at=self.clock()))
    def finished(self,error=None):
        self.error=str(error) if error else None
        self.status='failed' if error else 'waiting_for_recommendation';self.save()
    def recovered(self):
        if self.status=='waiting_for_recommendation':self.status='recovered';self.save()
