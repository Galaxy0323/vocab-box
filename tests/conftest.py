"""pytest 配置：把项目根目录加入 sys.path，使测试能 import main"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
