"""Shared severity policy for desktop output and persisted Worker logs."""
import os,re

LEVELS={'DEBUG':10,'INFO':20,'WARNING':30,'ERROR':40}
DISPLAY_LEVELS=('INFO','WARNING','ERROR')
_PREFIX=re.compile(r'^\[[^\]]*\b(DEBUG|INFO|WARN|WARNING|ERROR|SYS)\]')


def normalized_level(value):
    value=str(value or 'INFO').upper()
    if value=='WARN':value='WARNING'
    if value not in LEVELS:raise ValueError('无效的日志级别：'+value)
    return value


def enabled(level,minimum=None):
    return LEVELS[normalized_level(level)]>=LEVELS[normalized_level(minimum or os.environ.get('EMBERARK_LOG_LEVEL','INFO'))]


def line_level(line):
    match=_PREFIX.match(line)
    if match:return 'INFO' if match[1]=='SYS' else normalized_level(match[1])
    if any(word in line for word in ('Traceback (most recent call last)','During handling of','direct cause of','启动失败','鼠标操作失败','报错','错误','Exception:','Error:','ERROR]')):return 'ERROR'
    if any(word in line for word in ('暂不可执行','未获确认','尚未确认','超时','失败','异常','WARN]')):return 'WARNING'
    if line.startswith(('等待','自动流程观察中','当前状态为','自动结束回合：开始','自动结束回合：点击调用')):return 'DEBUG'
    return 'INFO'


class LogFilter:
    def __init__(self,minimum=None):
        self.minimum=minimum
        self.traceback=False

    def accepts(self,line):
        return enabled(self.classify(line),self.minimum)

    def classify(self,line):
        if line.startswith('Traceback (most recent call last)'):
            self.traceback=True
        if self.traceback:
            if _PREFIX.match(line) or line.startswith('automation_exit:'):
                self.traceback=False
            else:
                if re.match(r'^[\w.]+(?:Error|Exception)(?::|$)',line):self.traceback=False
                return 'ERROR'
        return line_level(line)
