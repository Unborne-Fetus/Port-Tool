"""Frozen desktop entry point; subcommands also provide the automation CLI."""
import sys
if sys.platform=="win32" and len(sys.argv)==1:
    import ctypes
    console=ctypes.windll.kernel32.GetConsoleWindow()
    if console:ctypes.windll.user32.ShowWindow(console,0)
from porttool.cli import main
raise SystemExit(main())
