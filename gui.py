#!/usr/bin/env python3
"""gui.py — Kindle 관리 맥 앱 (PyQt6). 2026-12-14부터 기본 창은 「Kindle 관리」(서재·컬렉션·클리핑·상태).

옛 USB 클리핑 도구는 메뉴 「레거시」 또는 `python gui.py --legacy` 로 연다.

tui.py(Textual)의 GUI 대응. 백엔드(kindle/ 패키지)는 완전히 공유하고,
동기화 실행은 sync_kfx.py 를 subprocess 로 그대로 부른다.

사용법:
    python gui.py                                    # 자동 감지
    python gui.py --kindle "/path/Internal Storage"  # 경로 직접 지정
"""

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

from PyQt6.QtWidgets import QApplication



def main() -> None:
    parser = argparse.ArgumentParser(description="Kindle 관리 GUI")
    parser.add_argument("--legacy", action="store_true", help="옛 USB 클리핑 도구로 시작")
    parser.add_argument("--kindle", default=None, metavar="PATH",
                        help="킨들 마운트 경로 (생략 시 자동 감지)")
    args = parser.parse_args()

    root = Path(args.kindle) if args.kindle else None
    if root is not None and not root.exists():
        print(f"오류: {root} 가 존재하지 않습니다.", file=sys.stderr)
        sys.exit(1)

    app = QApplication(sys.argv)
    app.setApplicationName("Kindle 관리")
    if args.legacy or root is not None:
        from kindle_gui.main_window import MainWindow
        window = MainWindow(kindle_root=root)
    else:
        from kindle_gui.manager_window import ManagerWindow
        window = ManagerWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
