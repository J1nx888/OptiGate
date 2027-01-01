"""Amazon Kindle's access_log reasons for the Report page
(dashboard/services/report.py merges them; the SPA's wording is in
spa/src/integrations/kindle/text.json under "report"). Constants only.

Written by proxy.py (decision.py). A refused book or sample can be asked
for (report_approve.py); the rest name nothing to approve.
"""

REASON_LABELS = {
    "kd_book_approved": "You approved this Kindle book for this person.",
    "kd_book_not_approved": "This Kindle book isn't approved for this person.",
    "kd_sample_not_approved": "This is a sample of a Kindle book that isn't approved for this person.",
    "kd_bad_request": "It wasn't clear which Kindle book this was.",
    "kd_unknown_path": "This part of Amazon's reader is never allowed.",
}

UNAPPROVABLE_REASONS = {
    "kd_bad_request": "OptiGate couldn't tell which book this was for; there's nothing to approve.",
    "kd_unknown_path": "OptiGate doesn't know this part of Amazon's reader; there's nothing to approve.",
}
