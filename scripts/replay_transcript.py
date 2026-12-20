"""Replay a UTF-8 transcript using live Bedrock, without writing any data."""

import sys
from pathlib import Path
from replay_message import replay

replay(Path(sys.argv[1]).read_text(), False)
