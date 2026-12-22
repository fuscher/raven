"""Windows dependencies supplied by the OS or Microsoft's own installer."""
import re
from pathlib import PureWindowsPath

_RUNTIME = re.compile(
    r"(?:(?:api|ext)-ms-win-[\w.-]+|ucrtbase[d]?|msvcrt[d]?|"
    r"(?:msvcp|msvcr|vcruntime|vccorlib|concrt|vcomp|vcamp|atl|mfc(?:m)?)[0-9][\w.]*)\.dll"
    r"|(?:vc_redist[.\w-]*|vcredist[.\w-]*)\.exe",
    re.IGNORECASE,
)


def microsoft_runtime(path):
    return bool(_RUNTIME.fullmatch(PureWindowsPath(path).name))
