"""Windows ownership for application Workers; never assign the game process."""
import ctypes
import subprocess
import uuid
import win32api
import win32job
import win32con


class WorkerJob:
    def __init__(self):
        self.handle = win32job.CreateJobObject(None, 'Local\\EmberArk.Worker.' + uuid.uuid4().hex)
        try:
            info = win32job.QueryInformationJobObject(self.handle, win32job.JobObjectExtendedLimitInformation)
            info['BasicLimitInformation']['LimitFlags'] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(self.handle, win32job.JobObjectExtendedLimitInformation, info)
        except Exception as exc:
            self.close()
            raise OSError('Worker ownership could not be established: '+str(exc)) from exc

    def spawn(self, command, **kwargs):
        if self.handle is None:
            raise OSError('Worker owner has already closed')
        kwargs['creationflags'] = kwargs.get('creationflags', 0) | 0x00000004  # CREATE_SUSPENDED
        process = subprocess.Popen(command, **kwargs)
        try:
            win32job.AssignProcessToJobObject(self.handle, int(process._handle))
            resume = ctypes.WinDLL('ntdll').NtResumeProcess
            resume.argtypes = [ctypes.c_void_p]
            resume.restype = ctypes.c_long
            if resume(int(process._handle)) != 0:
                raise OSError('Unable to resume owned Worker')
            return process
        except Exception as exc:
            process.kill()
            process.wait(timeout=5)
            raise OSError('Worker could not be assigned to its controller: '+str(exc)) from exc

    def terminate(self):
        if self.handle is not None:
            win32job.TerminateJobObject(self.handle, 1)

    def adopt(self, process):
        """Used only for an explicitly verified existing application child."""
        handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE | win32con.PROCESS_QUERY_INFORMATION, False, process.pid)
        try:
            if not win32job.IsProcessInJob(handle, self.handle):
                win32job.AssignProcessToJobObject(self.handle, handle)
        finally:
            win32api.CloseHandle(handle)

    def close(self):
        if self.handle is not None:
            handle, self.handle = self.handle, None
            win32api.CloseHandle(handle)
