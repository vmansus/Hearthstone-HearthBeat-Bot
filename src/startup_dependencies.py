"""Expected, actionable startup failures, kept separate from Worker crashes."""
class StartupDependencyError(RuntimeError):
    pass

def box_processes():
    import psutil
    boxes=[p.pid for p in psutil.process_iter(['name'])
           if (p.info.get('name') or '').casefold()=='hsang.exe']
    return boxes

def component_box_pid():
    boxes=box_processes()
    if not boxes:
        raise StartupDependencyError('未检测到炉石盒子（HSAng.exe）。请启动盒子并开启推荐功能，再点击开始自动对战。')
    if len(boxes)!=1:
        raise StartupDependencyError(f'检测到 {len(boxes)} 个炉石盒子进程，无法确定推荐来源；请保留需要使用的盒子后重试。')
    return boxes[0]
