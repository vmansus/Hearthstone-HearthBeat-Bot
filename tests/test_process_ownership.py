"""Real Windows process tests using disposable sleepers, never the game."""
import json,subprocess,sys,tempfile,time,unittest,uuid
from pathlib import Path
import psutil
from src.owned_processes import WorkerJob
from src.desktop_instance import DesktopInstance


class OwnershipTests(unittest.TestCase):
 def wait_gone(self, pid):
  try:psutil.Process(pid).wait(timeout=6)
  except psutil.NoSuchProcess:pass
  self.assertFalse(psutil.pid_exists(pid))
 def test_job_close_kills_child_and_collector_but_not_unrelated_process(self):
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'pids.json'
   code="import subprocess,sys,json,time;from pathlib import Path;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);Path(sys.argv[1]).write_text(json.dumps([__import__('os').getpid(),p.pid]));time.sleep(60)"
   job=WorkerJob()
   outsider=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],creationflags=subprocess.CREATE_NO_WINDOW)
   try:
    process=job.spawn([sys.executable,'-c',code,str(path)],creationflags=subprocess.CREATE_NO_WINDOW)
    end=time.monotonic()+6
    while not path.exists() and time.monotonic()<end:time.sleep(.03)
    self.assertTrue(path.exists());pids=json.loads(path.read_text())
    job.close()
    for pid in pids:self.wait_gone(pid)
    self.assertIsNone(outsider.poll());process.wait(timeout=3)
   finally:
    job.close();outsider.terminate();outsider.wait(timeout=3)
 def test_forced_owner_exit_also_kills_owned_worker(self):
  code="from src.owned_processes import WorkerJob;import subprocess,sys,time;j=WorkerJob();p=j.spawn([sys.executable,'-c','import time;time.sleep(60)'],creationflags=subprocess.CREATE_NO_WINDOW);print(p.pid,flush=True);time.sleep(60)"
  owner=subprocess.Popen([sys.executable,'-c',code],stdout=subprocess.PIPE,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
  try:
   child=int(owner.stdout.readline());owner.terminate();owner.wait(timeout=3);self.wait_gone(child)
  finally:
   if owner.poll() is None:owner.terminate();owner.wait(timeout=3)
   owner.stdout.close()
 def test_duplicate_instance_requests_existing_window_and_exit_releases_lease(self):
  with tempfile.TemporaryDirectory() as directory:
   key='test-'+uuid.uuid4().hex
   first=DesktopInstance(key,directory);second=DesktopInstance(key,directory)
   try:
    self.assertTrue(first.owner);self.assertFalse(second.owner)
    second.request_show();self.assertTrue(first.consume_show());self.assertFalse(first.consume_show())
   finally:second.close();first.close()
   third=DesktopInstance(key,directory)
   try:self.assertTrue(third.owner)
   finally:third.close()
