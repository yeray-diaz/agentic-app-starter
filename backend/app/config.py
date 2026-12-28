"""Application configuration.

Everything is read from environment variables with safe defaults so the app runs with zero
setup (JSON-file store in ``backend/data``). MONGODB_URI switches storage to MongoDB.
"""

from __future__ import annotations

import os

APP_NAME = "agentic-app-starter"
APP_VERSION = "0.1.0"
DEFAULT_TIMEZONE = "UTC"

MONGODB_URI = os.environ.get("MONGODB_URI", "")
MONGODB_DB = os.environ.get("MONGODB_DB", "starter")

# Where the embedded fallback store lives when MONGODB_URI is unset.
DATA_DIR = os.environ.get("STARTER_DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(__file__)), "data"))
