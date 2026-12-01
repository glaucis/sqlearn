"""sqlearn's validation against the mathematics and every comparable library.

Each runner under ``validation/sqlearn/`` mirrors a module of the package
(ADR 0025); ``python -m validation`` runs them all and writes their results
beside them as JSON. Development only: never installed.
"""

import os

# `uv run` puts its Python's folder first on the PATH, and a system's Python has
# the system's tools beside it: the locked ones go first again (ADR 0084).
# A relative folder would be another one after a change of folder.
if os.path.isabs(os.environ.get("SQ_TOOLS", "")):
    os.environ["PATH"] = os.pathsep.join(
        [os.environ["SQ_TOOLS"], os.environ.get("PATH", "")]
    )
