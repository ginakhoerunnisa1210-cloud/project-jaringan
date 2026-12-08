"""Titik masuk server lengkap:  python -m server.main"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server.auction_manager import FullServer

if __name__ == "__main__":
    FullServer().run()
