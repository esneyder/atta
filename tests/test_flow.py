"""Compatibilidad: las bases y ayudas de los tests de flujo viven en flow_support.py.

Otros módulos de tests importan `FlowBase`, `MergeBase`, `JID`, `git`, etc. desde aquí; este
módulo las reexporta y no define tests (las bases no tienen métodos `test_`). Los tests están en
`test_flow_*.py`.
"""

import support  # noqa: F401
from flow_support import *  # noqa: F401,F403
