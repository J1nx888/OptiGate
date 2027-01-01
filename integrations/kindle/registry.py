"""Amazon Kindle's registry entry (internal #612, the internal design notes).

A parent approves which books a child may read in Chrome at
read.amazon.com, which OptiGate decrypts only for the devices of the
people it is switched on for (Site). The Kindle app can't be checked per
book, so those people's devices are denied the hosts it gets books from.
Off by default; while it is off, or on for nobody, nothing on the network
differs from an install without this folder.
"""
from __future__ import annotations

import integration_registry as r

from . import config

INTEGRATION = r.Integration(
    key="kindle",
    name="Amazon Kindle",
    content_type="books",
    enabled_setting=config.ENABLED_SETTING,
    person_sql="SELECT 1 FROM integration_people WHERE integration = 'kindle' AND user_id = ?",
    people_sql="SELECT user_id AS id FROM integration_people WHERE integration = 'kindle'",
    tile_kind=r.TILE_SITE,
    site_url="https://read.amazon.com/kindle-library",
    admin_links=((config.BOOK, "https://www.amazon.com/dp/{id}"),),
    item_links=((config.BOOK, "https://read.amazon.com/?asin={id}"),),
    image_hosts=(config.COVER_HOST,),
    approved_kinds=(config.BOOK,),
    admin_path="integrations/kindle",
    site=r.Site(
        host="read.amazon.com",
        domain_pattern=r"read\.amazon\.com",
        domain_note=(
            "Amazon's web reader: decrypted only for the people Amazon Kindle is switched on for, "
            "so OptiGate can check which books they open (Integrations > Amazon Kindle)."
        ),
        denied_hosts=config.DENIED_HOSTS,
    ),
)
