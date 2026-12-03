"""Fixed values shared by all functions. Keep in sync with docs/openapi.yaml and template.yaml."""

QUEUES = ("HARDWARE", "SOFTWARE", "NETWORK", "ACCESS")
PRIORITIES = ("LOW", "MEDIUM", "HIGH", "URGENT")

OPEN = "OPEN"
IN_PROGRESS = "IN_PROGRESS"
RESOLVED = "RESOLVED"
CLOSED = "CLOSED"
STATUSES = (OPEN, IN_PROGRESS, RESOLVED, CLOSED)

# Ticket lifecycle (Section 2.8). Any other transition is refused with 400. CLOSED is final.
ALLOWED_TRANSITIONS = {
    OPEN: {IN_PROGRESS, CLOSED},
    IN_PROGRESS: {RESOLVED},
    RESOLVED: {IN_PROGRESS, CLOSED},
    CLOSED: set(),
}
REOPEN_WINDOW_DAYS = 7

# Cognito groups: one group per user.
EMPLOYEE = "Employees"
AGENT = "Agents"
ADMIN = "Admins"
ROLES = (EMPLOYEE, AGENT, ADMIN)

PAGE_SIZE = 25
MAX_BODY_BYTES = 16 * 1024

TITLE_MIN, TITLE_MAX = 5, 120
DESCRIPTION_MAX = 4000
COMMENT_MAX = 2000

MAX_FILES_PER_TICKET = 5
MAX_FILE_BYTES = 10 * 1024 * 1024
UPLOAD_URL_SECONDS = 300
# .har files are refused on purpose: they can contain live session tokens (SR-06).
ALLOWED_FILES = {
    ".png": {"image/png"},
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".pdf": {"application/pdf"},
    ".txt": {"text/plain"},
    ".log": {"text/plain"},
}
CLEAN_TAG_KEY = "GuardDutyMalwareScanStatus"
CLEAN_TAG_VALUE = "NO_THREATS_FOUND"
