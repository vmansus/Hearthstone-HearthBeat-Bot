"""Write hashes and release notes; intentionally has no upload capability."""
import argparse,hashlib,json
from pathlib import Path


def main():
    p=argparse.ArgumentParser();p.add_argument('directory',type=Path);p.add_argument('--name',required=True);p.add_argument('--version',required=True);p.add_argument('--verification',type=Path,required=True);a=p.parse_args()
    verification=json.loads(a.verification.read_text(encoding='utf8'))
    if verification.get('state')!='passed' or verification.get('version')!=a.version:
        raise ValueError('A passing verification of this exact candidate version is required.')
    files=[a.directory/(a.name+'-'+a.version+suffix) for suffix in ('.exe','-source.zip')]
    def digest(path):
        value=hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b''):value.update(chunk)
        return value.hexdigest()
    hashes={path.name:digest(path) for path in files}
    (a.directory/'SHA256SUMS.txt').write_text(''.join(value+'  '+name+'\n' for name,value in hashes.items()),encoding='utf8')
    validated={key:verification.get(key) for key in ('single_file_only','foreground_unchanged','sidebar_scales','dependencies','no_game_started')}
    (a.directory/'release-info.json').write_text(json.dumps(dict(name=a.name,version=a.version,files=hashes,published=False,candidate=True,validation=validated),indent=2),encoding='utf8')
    (a.directory/'本地测试说明.md').write_text('''# 本地发布候选版

只需运行本目录的 EXE，不需要另行下载 Python、DLL 或模型。首次运行会自动展开内置文件，时间取决于磁盘性能。Windows 可能请求管理员权限；本地候选文件尚未进行代码签名。

测试前请先关闭旧控制程序。默认不会自动开局；使用盒子时请确认已开启推荐，使用本地 AI 时请安装 .NET 10 x64 运行时并选择标准套牌，检查客户端路径、卡组和对战模式，再点击开始。先用休闲模式验证换牌、出牌、结束回合及续局。

配置、日志、历史战绩保存在用户数据目录，沿用 %LOCALAPPDATA%/EmberArk。升级和移动下载的 EXE 不应清空数据。关闭主窗口会结束所属 Worker 和采集器，保留游戏客户端。重复打开只显示已有控制窗口。

这是本地候选版，尚未通过新电脑完整实战验证。SHA256SUMS.txt 用于核对文件。源码和一键构建流程在同目录的 source.zip 内。本次流程没有上传 GitHub。

Use it at your own risk. 自动化可能带来账号处罚、误操作、掉分、崩溃或数据丢失；不保证账号安全或适用于所有环境。本项目并非 Blizzard、网易或炉石盒子的官方产品。
''',encoding='utf8')
    print(json.dumps(hashes))


if __name__=='__main__':main()
