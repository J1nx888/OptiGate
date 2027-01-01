"""Twitch's access_log reasons for the Report page
(dashboard/services/report.py merges them; the SPA's wording is in
spa/src/integrations/twitch/text.json under "report"). Constants only.

Written by proxy.py, tw_unapproved_play by the Watch page's self-check
(kids.py) and tw_search by kid search (search.py). None can be fixed from the Report: a channel, a
label or a category is decided on Integrations > Twitch.
"""

REASON_LABELS = {
    "tw_channel_approved": "this Twitch channel is approved and its stream passed every check",
    "tw_stream_exception": "allowed by a parent's exception for this one Twitch stream",
    "tw_broadcast_approved": "this Twitch past broadcast is approved",
    "tw_broadcast_not_approved": "this Twitch past broadcast isn't approved",
    "tw_broadcast_gone": "this Twitch past broadcast is no longer on Twitch",
    "tw_not_approved": "this Twitch channel isn't approved",
    "tw_blocked_by_parent": "this Twitch channel is on the block list",
    "tw_state_unknown": "OptiGate couldn't check this Twitch stream (its live check is missing or too old)",
    "tw_not_live": "this Twitch channel wasn't live",
    "tw_category_blocked": "this Twitch stream was in a blocked category",
    "tw_label_refused": "this Twitch stream carried a label this person isn't allowed",
    "tw_bad_referer": "a Twitch player that wasn't opened from OptiGate's Watch page",
    "tw_blocked_shape": "a Twitch player request that could play something else -- never allowed",
    "tw_unapproved_play": "Twitch's player showed another channel or video than the one the Watch page "
                          "opened (the page closed it)",
    "tw_search": "searched Twitch from the Watch page",
}

UNAPPROVABLE_REASONS = {
    "tw_not_approved": "Twitch channels are approved on Integrations > Twitch.",
    "tw_blocked_by_parent": "This channel is on the Twitch block list. Unblock it on Integrations > Twitch first.",
    "tw_state_unknown": "OptiGate couldn't check the stream at the time; try again. There's nothing to approve.",
    "tw_not_live": "The channel wasn't live; there's nothing to approve.",
    "tw_category_blocked": "The stream's category is on the Twitch block list. A stream exception is given from "
                           "the child's request on Integrations > Twitch.",
    "tw_label_refused": "Labels are allowed per person on Integrations > Twitch, or for one stream from the "
                        "child's request.",
    "tw_broadcast_not_approved": "Past broadcasts are approved from the channel's Past broadcasts on "
                                 "Integrations > Twitch.",
    "tw_broadcast_gone": "Twitch no longer has this past broadcast; there's nothing to approve.",
    "tw_bad_referer": "Only the Watch page may open Twitch's player; there's nothing to approve.",
    "tw_blocked_shape": "This kind of Twitch player request is never allowed; there's nothing to approve.",
    "tw_unapproved_play": "The Watch page closed the player; there's nothing to approve. Channels are approved "
                          "on Integrations > Twitch.",
}

# The block page's words for a refused player (dashboard.py's /blocked):
# the child came from the Watch page, which says why and offers Ask.
_START_AGAIN = ("This stream didn't start properly.", "Go back to the Watch page and tap the channel again.")
_SEE_WHY = ("This stream can't play right now.", "Go back to the Watch page to see why.")
BLOCK_PAGE_TEXTS = {
    "tw_bad_referer": _START_AGAIN,
    "tw_blocked_shape": _START_AGAIN,
    **{reason: _SEE_WHY for reason in ("tw_not_approved", "tw_blocked_by_parent", "tw_state_unknown",
                                       "tw_not_live", "tw_category_blocked", "tw_label_refused",
                                       "tw_broadcast_not_approved", "tw_broadcast_gone")},
}
