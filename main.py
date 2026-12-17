import sys
import argparse
import os
from pathlib import Path


def run_foreground(native_dir=None, *, one_game_test=False, mulligan_test=False,
                   fresh_game_test=False, on_initialized=None):
    from time import sleep
    import keyboard
    from FSM_action import system_exit, AutoHS_automata, init
    from print_info import print_info_init
    from constants import constants

    if native_dir is not None:
        import click
        import get_screen
        click.configure_message_input(native_dir)
        get_screen.enable_background_capture()

    if os.environ.get('HS_GAME_MODE')=='battlegrounds_solo':
        raise ValueError('酒馆战棋模式已移除，请使用构筑对战。')

    if native_dir is None:
        print("物理输入模式：请保持炉石窗口和左侧盒子推荐面板可见")
    else:
        print("MESSAGE 模式：后台读取窗口，不使用系统鼠标")
    if native_dir is None:
        print("按 Ctrl+Q 可随时停止自动化并退出程序")
    from print_info import set_log_level
    set_log_level(os.environ.get('EMBERARK_LOG_LEVEL','INFO'))
    sleep(2)
    print_info_init()
    init()
    if on_initialized is not None:
        on_initialized()
    if native_dir is None:
        keyboard.add_hotkey("ctrl+q", system_exit)
    try:
        AutoHS_automata(stop_after_requeue=one_game_test or fresh_game_test,
                        stop_after_mulligan=mulligan_test,
                        fresh_game_test=fresh_game_test)
    except KeyboardInterrupt:
        print("automation_exit:KeyboardInterrupt", flush=True)
    except SystemExit as exc:
        print(f"automation_exit:SystemExit:{exc.code}", flush=True)
        raise
    else:
        print("automation_exit:completed", flush=True)


def main(argv):
    if argv and argv[0] == "box":
        from src.box_recommendations import main as read_box

        return read_box(argv[1:])
    if argv and argv[0] == "message":
        from src.message_input import main as run_message

        return run_message(argv[1:])
    if argv:
        if argv in (["-h"], ["--help"]):
            print("实时推荐读取见 python main.py box --help，离线发送见 python main.py message --help")
            print("自动操作：python main.py --message-native-dir <Hearthstone-Script 原生文件目录>")
            print("原有物理输入：python main.py --physical-input")
            return 0
    parser = argparse.ArgumentParser(description="按盒子推荐操作当前炉石窗口",
                                     allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--message-native-dir", type=Path)
    modes.add_argument("--physical-input", action="store_true")
    parser.add_argument("--one-game-test", action="store_true",
                        help="完成当前对局、自动续局并处理下一局换牌后退出")
    parser.add_argument("--fresh-game-test", action="store_true",
                        help="从下一局换牌开始完整对局，结算后再续局换牌并退出")
    parser.add_argument("--mulligan-test", action="store_true",
                        help="启动一局，提交盒子换牌动作后退出，最多运行四分钟")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code)
    native_dir = args.message_native_dir or os.environ.get("HS_MESSAGE_NATIVE_DIR")
    if not args.physical_input and not native_dir:
        print("需要 --message-native-dir；物理鼠标模式须显式指定 --physical-input",
              file=sys.stderr)
        return 2
    if (args.one_game_test or args.fresh_game_test) and args.physical_input:
        print("有界整局测试仅用于 MESSAGE 模式", file=sys.stderr)
        return 2
    if args.one_game_test and args.fresh_game_test:
        print("两种整局测试模式不能同时指定", file=sys.stderr)
        return 2
    if args.mulligan_test and (args.physical_input or args.one_game_test
                              or args.fresh_game_test):
        print("--mulligan-test 仅能单独用于 MESSAGE 模式", file=sys.stderr)
        return 2
    return run_foreground(None if args.physical_input else native_dir,
                          one_game_test=args.one_game_test,
                          mulligan_test=args.mulligan_test,
                          fresh_game_test=args.fresh_game_test)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

