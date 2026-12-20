import sys


def use_utf8_output() -> None:
    """Windows のコンソール既定 (cp874 等) だと日本語・タイ語・記号の print が UnicodeEncodeError になる。"""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
