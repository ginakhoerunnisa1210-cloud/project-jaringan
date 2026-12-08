"""Aplikasi desktop Admin (PyWebView). Jalankan: python -m server.admin"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import webview
from client.bridge import Api
from shared import config

def main():
    page = os.path.join(config.BASE_DIR, "frontend", "admin", "index.html")
    webview.create_window("Auction Room – Admin", page, js_api=Api(), width=1220, height=800, min_size=(1000, 660))
    webview.start()

if __name__ == "__main__":
    main()
