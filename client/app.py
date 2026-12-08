"""Aplikasi desktop Peserta (PyWebView). Jalankan: python -m client.app"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import webview
from client.bridge import Api
from shared import config

def main():
    page = os.path.join(config.BASE_DIR, "frontend", "client", "index.html")
    webview.create_window("Auction Room – Peserta", page, js_api=Api(), width=1160, height=780, min_size=(940, 640))
    webview.start()

if __name__ == "__main__":
    main()
