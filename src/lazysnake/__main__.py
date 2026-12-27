"""Allow ``python -m lazysnake``."""

import sys

if len(sys.argv) > 1 and sys.argv[1] == "--sequence_editor":
    from lazysnake.sequence_editor import main as sequence_editor

    sys.exit(sequence_editor(sys.argv[1:]))
if len(sys.argv) > 1 and sys.argv[1] == "--msg_editor":
    from lazysnake.msg_editor import main as msg_editor

    sys.exit(msg_editor(sys.argv[1:]))

from lazysnake.cli import main

sys.exit(main())
