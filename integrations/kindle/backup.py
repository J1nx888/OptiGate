"""What a backup carries of Amazon Kindle (common/backup.py's
FolderBackup): everything a parent decided. Nothing in it is secret.
Constants only: common/stored_secrets.py reads this file.
"""

TABLES = ("kd_books", "kd_approvals")
SETTINGS = ("kindle_enabled",)
EXCLUDED_TABLES = {"kd_lookups": "what Amazon answered about an ID; asked again when needed"}
