import os

COUNTRY: str = os.getenv("PLAYLISTER_COUNTRY", "US")
COMMENT_LIMIT: int = int(os.getenv("PLAYLISTER_COMMENT_LIMIT", "100"))
MATCH_THRESHOLD: int = int(os.getenv("PLAYLISTER_MATCH_THRESHOLD", "85"))
LOW_THRESHOLD: int = int(os.getenv("PLAYLISTER_LOW_THRESHOLD", "65"))
REQUEST_TIMEOUT_S: float = float(os.getenv("PLAYLISTER_REQUEST_TIMEOUT", "90"))
RESULT_TTL_S: float = float(os.getenv("PLAYLISTER_RESULT_TTL", "600"))
