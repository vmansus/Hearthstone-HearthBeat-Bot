"""One bounded, read-only cache request to an explicitly bound client."""
from pathlib import Path
from threading import Event


def read_client_cache(pid, executable, source):
    import frida
    import psutil
    actual = Path(psutil.Process(pid).exe()).resolve()
    if actual != Path(executable).resolve() or actual.name.casefold() != 'hearthstone.exe':
        raise ValueError('Cache reader client binding mismatch')
    ready = Event()
    messages = []
    session = frida.attach(pid)
    try:
        from src.main_thread_bridge import bind_main_thread_source
        script = session.create_script(bind_main_thread_source(source, pid))
        def receive(message, data):
            messages.append(message)
            ready.set()
        script.on('message', receive)
        script.load()
        if not ready.wait(5):
            raise TimeoutError('Client cache reader did not respond')
    finally:
        session.detach()
    message = messages[-1]
    if message.get('type') != 'send':
        raise RuntimeError(message.get('description', 'Client cache reader failed'))
    payload = message['payload']
    if payload.get('error'):
        raise RuntimeError(payload['error'])
    return payload
