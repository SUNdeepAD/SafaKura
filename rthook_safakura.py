"""
Runtime hook — runs before any app code.
Suppresses Tk's interactive console window, which crashes on macOS 26 Tahoe
(Finder/launchd launch) due to a new NSMenuItem assertion in AppKit.
"""
import os, sys

if getattr(sys, "frozen", False):
    # Ensure HOME is set (launchd strips it occasionally)
    if "HOME" not in os.environ:
        import pwd
        os.environ["HOME"] = pwd.getpwuid(os.getuid()).pw_dir

    # Tell Tcl/Tk this is NOT an interactive session — prevents console creation
    os.environ["TERM"] = "dumb"

    # Override TCL_LIBRARY to a patched copy where console.tcl is neutralised.
    # We do this here so it's set before _tkinter is imported.
    bundle   = os.path.dirname(sys.executable)          # .app/Contents/MacOS
    contents = os.path.dirname(bundle)                  # .app/Contents
    # PyInstaller places Tcl lib under Contents/Frameworks or Contents/MacOS
    for candidate in (
        os.path.join(contents, "Frameworks", "tk"),
        os.path.join(bundle, "tk"),
        os.environ.get("TK_LIBRARY", ""),
    ):
        if candidate and os.path.isdir(candidate):
            os.environ.setdefault("TK_LIBRARY", candidate)
            break
