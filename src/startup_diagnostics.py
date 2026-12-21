"""Per-attempt startup evidence, separate from match Workers and their logs."""
import json
from pathlib import Path
import time
import uuid


class StartupDiagnostics:
    def __init__(self,directory,pid,generation,emit,clock=time.monotonic):
        self.path=Path(directory)/('startup-%s-%s-%s.jsonl'%(pid,generation,uuid.uuid4().hex[:8]))
        self.pid=pid;self.generation=generation;self.emit=emit;self.clock=clock
        self.started=clock();self.signature=None;self.last_at=-10.
        self.write_failed=False

    def __call__(self,packet):
        now=self.clock();packet=dict(packet)
        signature=(packet.get('phase'),packet.get('scene'),packet.get('error'),packet.get('update_hook'))
        if signature==self.signature and now-self.last_at<10:return
        self.signature=signature;self.last_at=now
        record=dict(packet,at=time.time(),elapsed_seconds=round(now-self.started,2),generation=self.generation)
        try:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            with self.path.open('a',encoding='utf8') as stream:stream.write(json.dumps(record,ensure_ascii=False)+'\n')
        except OSError as error:
            if not self.write_failed:
                self.write_failed=True
                self.emit(dict(phase='diagnostic_error',message='启动诊断写入失败：'+str(error)))
        # Full traceback stays in the local JSONL; keep GUI status readable.
        visible={k:v for k,v in record.items() if k!='traceback'}
        visible['diagnostic_path']=str(self.path)
        self.emit(visible)


def startup_message(packet):
    phase=packet.get('phase');scene=packet.get('scene') or '未知'
    if phase=='finding_client':return '正在查找配置路径的炉石进程与窗口'
    if phase=='launching_client':return '未找到指定客户端，正在通过配置的战网启动'
    if phase=='client_found':return '已找到炉石 PID %s，正在确认游戏场景'%packet.get('game_pid')
    if phase=='reading_state':return '已找到炉石，正在读取场景状态'
    if phase=='read_error':return '客户端状态读取失败，重试中：'+str(packet.get('error',''))[:240]
    if phase=='login_error':return '启动页面处理失败，重试中：'+str(packet.get('error',''))[:240]
    if phase=='waiting_scene':return '已识别游戏场景 %s，等待可进入的大厅或对局'%scene
    if phase=='ready':return '已确认游戏场景 %s，正在绑定 Worker'%scene
    if phase=='timeout':return '客户端已找到，但就绪识别未通过；最近场景：'+scene
    if phase=='failed':return '启动阶段失败：'+str(packet.get('error',''))[:240]
    if phase=='mode_validation':return '正在检查当前场景与配置模式'
    if phase=='diagnostic_error':return packet.get('message','启动诊断写入失败')
    return packet.get('message','启动阶段：'+str(phase))
