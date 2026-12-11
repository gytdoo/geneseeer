from pathlib import Path

VERSION = '1.1.0'
# Which commit a binary was built from: written beside this file by deploy/build.sh. Empty when run from the code.
BUILD = next((kept.read_text().strip() for kept in [Path(__file__).with_name('BUILD')] if kept.is_file()), '')
