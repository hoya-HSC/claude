"""폴더 비교 프로그램 실행 진입점: python main.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from folder_compare.app import main  # noqa: E402

if __name__ == "__main__":
    main()
