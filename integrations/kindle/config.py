"""Amazon Kindle's settings and fixed names (internal #612). A fresh install
stores no setting until a parent changes something."""
from __future__ import annotations

ENABLED_SETTING = "kindle_enabled"

# Other countries' web readers (capture K17, K32): they serve the same
# samples, and their own account's books. Looked up by hand on 2026-11-29;
# the last two are the names Japan's and Mexico's are an alias of, which
# answer in a browser too (K33). Never the alias of read.amazon.com: the
# DNS App re-checks alias targets, so denying it would deny the site.
OTHER_READER_HOSTS = (
    "read.amazon.ca",
    "read.amazon.cn",
    "read.amazon.co.jp",
    "read.amazon.co.uk",
    "read.amazon.com.au",
    "read.amazon.com.br",
    "read.amazon.com.mx",
    "read.amazon.de",
    "read.amazon.es",
    "read.amazon.fr",
    "read.amazon.in",
    "read.amazon.it",
    "read.amazon.nl",
    "lesen.amazon.de",
    "lire.amazon.fr",
    "leggi.amazon.it",
    "leer.amazon.es",
    "leer.amazon.com.mx",
    "ler.amazon.com.br",
    "lezen.amazon.nl",
    "d230rfisagmkyi.cloudfront.net",
    "d2r8gge4aa1fji.cloudfront.net",
)

# Where the Kindle app gets books (capture K66, 2026-12-05, Android): it
# can't be checked per book, since its connections aren't decrypted and
# don't name the book, so a switched-on person's devices are denied them
# (O8). Book delivery and download, the delivery list, and library sync.
# Never a host the web reader, sign-in or the Amazon site needs: the
# shared www./api.amazon.com and the picture hosts stay. The two CloudFront
# names the files came from look random and aren't listed.
APP_BOOK_HOSTS = (
    "kindle-digital-delivery.amazon.com",
    "cde-ta-g7g.amazon.com",
    "todo-ta-g7g.amazon.com",
    "prod.us-east-1.library-relay.kindle.amazon.dev",
    "sync.datamate.kindle.amazon.dev",
    "prod.us-east-1.mystique.digital-books.amazon.dev",
)

# Denied at DNS on every device of a switched-on person.
DENIED_HOSTS = OTHER_READER_HOSTS + APP_BOOK_HOSTS

# The one kind of thing a parent approves.
BOOK = "book"

# Amazon's pictures, covers among them.
COVER_HOST = "m.media-amazon.com"
