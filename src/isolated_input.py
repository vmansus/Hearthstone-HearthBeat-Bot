"""Virtual mouse consumed by the bound client's normal IInput pipeline."""
import json
import random
from pathlib import Path
import threading
import time
from src.client_ui_reader import SOURCE,load_main_thread_script
from src.window_geometry import read_window_geometry,WindowUnavailable

class IsolatedClientInput:
    is_isolated = True
    natural_timing = False
    def __init__(self,client,dll_path):
        self.client=client;self.dll_path=Path(dll_path).resolve()
        self.session=None;self.script=None;self.lock=threading.RLock();self.previous=(0,0)

    def _geometry(self,hwnd):
        import win32process
        if not self.client.is_alive() or win32process.GetWindowThreadProcessId(hwnd)[1]!=self.client.pid:
            raise WindowUnavailable('虚拟输入客户端绑定已变化')
        return read_window_geometry(hwnd)

    def _request(self,command):
        import frida
        with self.lock:
            if not self.client.is_alive():raise WindowUnavailable('虚拟输入客户端已退出')
            if self.script is None:
                if not self.dll_path.is_file():raise WindowUnavailable('虚拟输入组件缺失')
                source=SOURCE.replace("utf('ReadOnlySnapshot')","utf('SessionTools')").replace("utf('Take'),0","utf('Push'),1")
                source=source.replace('const value=invoke(take,ptr(0),ptr(0),exception);',"const arg=api('mono_string_new','pointer',['pointer','pointer'])(domain,utf(request.command));const args=Memory.alloc(Process.pointerSize);args.writePointer(arg);const value=invoke(take,ptr(0),args,exception);")
                source=source.replace('rpc.exports={snapshot(){','rpc.exports={snapshot(command){').replace('const request={resolve,reject};pending=request;armMainThreadCallback();','const request={resolve,reject,command};pending=request;armMainThreadCallback();')
                self.session=frida.attach(self.client.pid)
                try:self.script=load_main_thread_script(self.session,source.replace('DLL_PATH',json.dumps(str(self.dll_path))),self.client.pid)
                except Exception:
                    session,self.session=self.session,None;self.script=None
                    if session is not None:session.detach()
                    raise
            try:
                result=self.script.exports_sync.snapshot(command)
                if result.get('game_pid')!=self.client.pid or result.get('error') or result.get('handled') is not True:
                    raise WindowUnavailable('虚拟输入未确认：'+str(result))
                return result
            except Exception as error:
                if 'ui_main_thread_timeout' not in str(error):
                    session,self.session=self.session,None;self.script=None
                    if session is not None:session.detach()
                raise

    def _send(self,geometry,phase,point,button=None):
        if self._geometry(geometry.handle)!=geometry:raise WindowUnavailable('虚拟输入期间窗口已变化')
        x,y=map(int,point);w,h=geometry.size
        if not 0<=x<w or not 0<=y<h:raise WindowUnavailable('虚拟输入坐标越界')
        command='|'.join(map(str,[phase,w,h,x,y]+([] if button is None else [button])))
        result=self._request(command);self.previous=(x,y);return result

    def move(self,hwnd,point):
        with self.lock:return self._send(self._geometry(hwnd),'move',point)

    def click(self,hwnd,point,button):
        if button not in ('left','right'):raise WindowUnavailable('无效鼠标按钮')
        with self.lock:
            geometry=self._geometry(hwnd);b=0 if button=='left' else 1
            self._send(geometry,'move',point)
            self._send(geometry,'down',point,b)
            try:time.sleep(random.uniform(.05,.085) if self.natural_timing else .065)
            finally:self._send(geometry,'up',point,b)

    def drag(self,hwnd,start,end):
        with self.lock:
            geometry=self._geometry(hwnd)
            for p in (start,end):
                if not 0<=p[0]<geometry.size[0] or not 0<=p[1]<geometry.size[1]:raise WindowUnavailable('虚拟拖动坐标越界')
            self._send(geometry,'move',start);self._send(geometry,'down',start,0)
            try:
                # Match click(): let the client consume the down edge at the
                # source before the first movement changes the hover target.
                time.sleep(.065)
                for i in range(1,9):
                    fraction=i/8
                    if self.natural_timing:fraction=fraction*fraction*(3-2*fraction)
                    self._send(geometry,'move',tuple(round(a+(b-a)*fraction) for a,b in zip(start,end)))
                    time.sleep(.02)
            finally:self._send(geometry,'up',self.previous,0)

    def close(self):
        with self.lock:
            try:
                if self.script is not None:self._request('detach')
            finally:
                session,self.session=self.session,None;self.script=None
                if session is not None:session.detach()
