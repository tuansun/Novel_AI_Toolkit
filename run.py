"""Single entry point to launch Novel AI Toolkit Web Studio on localhost and local Wi-Fi."""

from __future__ import annotations

import argparse
import socket

import uvicorn


def _detect_lan_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Novel AI Toolkit — Local Web Studio")
    parser.add_argument("--host", default="0.0.0.0", help="Host để lắng nghe (mặc định: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="Cổng web GUI (mặc định: 8000)")
    parser.add_argument("--reload", action="store_true", help="Tự khởi động lại khi sửa code backend")
    args = parser.parse_args()

    lan_ip = _detect_lan_ip()
    print("=" * 60)
    print("  Novel AI Toolkit Studio v2.0 (Local LLM Web GUI)")
    print(f"  Máy tính : http://localhost:{args.port}")
    if lan_ip and args.host == "0.0.0.0":
        print(f"  Mạng LAN : http://{lan_ip}:{args.port} (mở trên điện thoại/tablet cùng Wi-Fi)")
    print("  Nhấn Ctrl+C để dừng.")
    print("=" * 60)

    uvicorn.run("backend.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
