"""Confirm only the client's visible startup rating screen, through virtual input."""
from pathlib import Path

def startup_point(snapshot):
    if snapshot.get('scene')!='LOGIN' or snapshot.get('ready') is not True:return None
    controls=[c for c in snapshot.get('controls',[]) if c.get('name')=='FullscreenClickCatcher']
    if len(controls)!=1:return None
    p=controls[0].get('point') or {}
    if p.get('z',0)<=0:return None
    x,y=round(p['x']),round(p['y'])
    if not (0<=x<snapshot['width'] and 0<=y<snapshot['height']):return None
    return x,y


def continue_startup(client,cancelled=lambda:False):
    from src.card_catalog import data_root
    from src.client_session_tools import ClientSessionTools
    from src.client_binding import window_for_client
    from src.window_geometry import read_window_geometry
    from src.isolated_input import IsolatedClientInput
    root=data_root()
    reader=ClientSessionTools(client.pid,client.executable,root/'ui/EmberArk.SessionTools.v30.dll','startup_screen')
    bridge=None
    try:
        first=reader.execute();point=startup_point(first)
        if point is None or cancelled():return False
        hwnd=window_for_client(client);geometry=read_window_geometry(hwnd)
        fresh=reader.execute()
        if fresh.get('instance')!=first.get('instance') or startup_point(fresh) is None:return False
        if (fresh['width'],fresh['height'])!=geometry.size or cancelled():return False
        bridge=IsolatedClientInput(client,root/'ui/EmberArk.InputBridge.v5.dll')
        bridge.click(hwnd,startup_point(fresh),'left')
        # Up is scheduled for the next Unity frame; do not unregister the
        # provider before the normal UI consumes that release.
        bridge._request('status');bridge._request('status')
        return True
    finally:
        try:
            if bridge is not None:bridge.close()
        finally:reader.close()
