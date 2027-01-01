# Changelog

## 2.0.0 (2027-01-01)

2.0 is a large release. It brings OptiGate's own DNS server in place of
AdGuard Home, an Android app that protects a child's phone at home and
away, safety scanning of photos, videos, texts and searches on that
phone, three new integrations (Twitch, Discord and Amazon Kindle),
upgrading from the dashboard, and a full security review of the code.

### Security

- **1.0.x: a crafted address could get past a site's path rules and
  Crunchyroll's show check. Fixed in 2.0; upgrade to fix it.** The proxy
  judged a page by its decoded address, while the site was sent the
  address as written. So an address with an encoded `?`, a backslash or
  `..` in its path could be judged as an allowed page while naming
  another one, whatever the site then made of it. 2.0 refuses an address whose path can be read
  as another page, logged as "an address that could be read as a
  different page", which can't be approved, and refuses Crunchyroll
  requests of no known shape that are spelled ambiguously. Ordinary
  addresses, encoded titles included, are unaffected. Sites that are
  only checked by name, trusted or unlisted were never affected.
- **1.0.x: a certificate file that also held the private key was offered
  for download whole. Fixed in 2.0.** This concerns you only if you
  uploaded or restored your own CA certificate as one combined file:
  anyone on the home network could then get its key at `/ca-cert`. 2.0
  keeps and serves only the certificate, takes the key out of such a file
  when the dashboard starts, and says so on Events. Make a new CA
  certificate if it does.
- **1.0.x: a device whose HTTPS is checked by the proxy could get past
  those checks. Fixed in 2.0; upgrade to fix it.** Five ways did it: a
  dot after the site's name (`example.com.`), many connections opened at
  once, asking for a tunnel inside a connection the proxy had already
  decrypted, a connection so slow that the site's name arrived more than
  5 seconds late, and the site's address with another HTTPS port, such as
  8443. The ports Cloudflare's sites answer on are refused for these
  devices now. DNS blocking wasn't affected.
- **1.0.x: a device new to the network could be online unfiltered for up
  to an hour. Fixed in 2.0; upgrade to fix it.** So could one that had
  changed its hardware address, which phones can do by themselves. The box
  only found it with the hourly look for new devices. It now looks as soon
  as the device asks for the router, which takes seconds.
- **1.0.x: a computer could take another device's network address and get
  its rules. Fixed in 2.0; upgrade to fix it.** It worked for an address
  the computer had once had, while the device using it now was off, and
  also while the computer was paused. It needs administrator rights on the
  computer. Such an address now loses its internet within a minute and a
  half, until its own device is back, and Events says who took it.
- **1.0.x: a device could send data out before anyone signed in on it.
  Fixed in 2.0; upgrade to fix it.** It had no internet, but its name
  lookups were passed on, and a special program can hide data in those,
  slowly. The box answers them itself now, as it does for a paused device.
- A decrypted request's `Host` must match the name the device connected
  to (its SNI), so one site's approval can't be borrowed for another.
- Proxied devices no longer get any site's HTTPS DNS record, so
  Encrypted Client Hello can't hide the site's name from the proxy.
- The HTTPS router's status page, which is off the network unless you
  opened it, used the admin password and let anyone who reached it guess
  without a limit. It has a password of its own now, new at every start;
  System > Health says how to see it.
- Sign-in limits and request limits on the dashboard. A browser that has
  signed in before keeps working when someone else's wrong passwords lock
  sign-in out, and has a limit of its own.
- An address with `..` or an encoded `#` in it can't pass one YouTube video
  off as an approved one.
- YouTube Music and two more addresses of YouTube's embedded player are
  now blocked for a child limited to approved videos. All three played any
  video without the check. One is the player for schools, so a YouTube
  video in Google Classroom may not play for such a child. The Watch page
  and YouTube Kids aren't affected.
- **1.0.x: one unusual "Regular expression" site rule could stop the
  others.** The HTTPS router refused its whole list over a rule it couldn't
  read, so later changes never reached it, and the DNS server skipped some,
  leaving the site open. The form now takes only what every part of OptiGate
  reads the same way. A rule saved earlier, or restored from a backup, that
  doesn't fit is left out, and System > Health and Events name it.
- **1.0.x: turning an integration on or off could undo your own rule for
  its site. Fixed in 2.0.** Turning it on opened the site to everyone,
  and turning it off deleted your rule. Now your rule keeps applying to
  everyone the integration isn't on for, and comes back as it was when
  you turn the integration off.
- **1.0.x: a category or schedule that blocks Crunchyroll's own site did
  nothing while the Crunchyroll integration was on. Fixed in 2.0.** After
  the upgrade such a block takes effect, so look at your schedules if
  Crunchyroll should stay open at those times. The same goes for Discord
  and Twitch.
- **1.0.x: Squid's status pages could be opened from a decrypted device**,
  and listed the other devices' open requests with their full addresses.
  They are off now.
- **1.0.x: password guesses sent at the same moment all got past the
  limit**, on the device sign-in page and the admin sign-in. Each guess now
  counts before its password is checked.
- **1.0.x: a device could make the HTTPS router connect to itself**, over
  and over, by connecting to its port directly, and slow HTTPS for the
  whole home. The router also has connection limits now.
- **1.0.x: anyone who could reach the dashboard could fill the disk** with
  200 MB uploads, without signing in. Large uploads go one at a time.
- The logs with a line for every connection are kept to 100 MB each.
- A made-up site name of 64,000 characters could use up the box's memory,
  and made-up names could fill Activity. The dashboard also has a memory
  limit now.
- An upgrade cut short by a power cut could leave filtering off, and
  running it again could report success. The box now finishes it at the
  next start.
- After the router was replaced, pauses, bedtimes and sign-ins could stop
  taking effect while the button still said Paused. They now always apply,
  and OptiGate tells you when the router answers with another hardware
  address. Until you confirm the new router, devices that join aren't
  filtered.
- One very long line in a downloaded block list can no longer stop the
  box's controller, and one odd filter-list rule can no longer hold back
  every other DNS rule. Such a rule is skipped and shown on Health.
- One block list that couldn't be read could stop every list after it from
  updating, and a very slow list server could hold them all up. Each list
  now stands alone and has a time limit, and a list cut short by a limit no
  longer replaces a complete one.
- A list address that leads to a device at home, through its spelling or its
  name, is refused.
- An upgrade is only ever checked against OptiGate's own release key, not
  against other kinds of keys the box may trust.
- Replacing the dashboard's certificate asks for the admin password, and
  local names can only be changed from inside the home.
- A security review of the whole box before 2.0: the upgrade service,
  `setup.sh`, the tunnel manager, the proxy, the dashboard's API and the
  Android app, each with its findings fixed.
- A second review, of everything the Android app and the box say to each
  other, with its 28 findings fixed. Among them: a phone finds its way
  back after a failed tunnel start, a changed home address or a wrong
  clock; removing OptiGate always frees the phone; a managed phone can't
  lose its internet because its device was deleted or a backup restored;
  one odd safety alert no longer holds up the rest; and a parent's code
  opens nothing after the parent left the app.

### Added

**Upgrading and installing**

- **Upgrade from the dashboard.** OptiGate checks GitHub once a day
  (turn it off on System > Settings) and says on Home when a new
  release is out. **Upgrade now** installs it after the admin password;
  the box's own upgrade service checks the release's signature, copies
  the database first, and can **Go back** if something goes wrong. A
  release with a new Android app says so, since the app is signed by the
  household. Boxes on 1.0.x upgrade to 2.0.0 by hand once.
- A one-line install: `curl … | sudo bash` runs `install.sh`, which
  clones OptiGate and runs `setup.sh`. `setup.sh` always asks for the
  box's address, and retries the first certificate.

**DNS**

- **OptiGate's own DNS server** (Technitium DNS Server with OptiGate's
  DNS app) replaces AdGuard Home:
  [docs/server/technitium.md](docs/server/technitium.md).
  - **Check a name** on Rules and **Why?** on Activity explain
    exactly which list, rule or category decided a name:
    [docs/features/check-a-name.md](docs/features/check-a-name.md).
  - Filter lists understand includes, conditions and uBlock Origin's
    rule options, and show any line they skip and why:
    [docs/features/filter-lists.md](docs/features/filter-lists.md).
  - A **Custom rules** list and editor.
  - **Blocked services**: block a popular app or site with one switch,
    then choose who and when as for any category:
    [docs/features/blocked-services.md](docs/features/blocked-services.md).
  - The 5,000-domain cap on a category is gone.
  - Protection against DNS rebinding, a choice of DNS server release,
    and backup resolvers used only when the main one fails.
  - Activity shows every name looked up, per person, and Health shows the DNS
    server's state.

**The OptiGate Android app and away from home**

- **Protection away from home.** A child's phone reaches the box over
  OptiGate's own VPN tunnel wherever it is, so the same rules apply on
  mobile data and other Wi-Fi:
  [docs/features/away-from-home.md](docs/features/away-from-home.md).
  The box keeps its address up to date with a free dynamic DNS name,
  sends an alert when a phone stops checking in, and a phone at home
  goes straight to the box.
- **The OptiGate Android app** manages the phone (device owner):
  - **Bedtime, downtime and daily and per-app limits** on the phone
    itself, with reminders 15, 5 and 1 minute before a change; a parent
    can add time, lift a pause or take time back.
  - **Install approvals**: new apps wait for a parent's OK.
  - **Single-app mode** pins one app, and a **school allow list**
    lets only chosen apps work.
  - **Location**: the phone shares where it is, with **Locate now**;
    while sharing is on, the child can't turn Location off.
  - **Messages** from a parent to the children's phones.
  - **Check in now** on a phone's page asks it for a fresh report, and
    says whether it answered, heard but didn't report, or can't be
    reached.
  - **Parent options** on the phone open with a code from the
    dashboard; USB debugging can be turned on for an hour.
  - **Emergency bypass**: when the box is down, a parent can turn
    OptiGate's filtering off on the phone with the parent code, for a
    set time or until the box is back; a family-safe DNS filters it
    meanwhile.
  - **Android Auto works**: it refuses to start inside a VPN, so it is
    the one app outside the tunnel. The maps, music and message apps it
    shows stay filtered.
  - Protection starts after a restart, before the first unlock, and
    the app updates itself from the box.
  - A **phone setup guide** and a setup kit that needs no typed
    commands: [docs/features/phone-setup.md](docs/features/phone-setup.md).
- **The app's APK.** Each release with an app carries one unsigned APK,
  `optigate-<version>-unsigned.apk`, with its SHA-256, built by GitHub
  from the released code. Sign it once per release with your household's
  own key and upload it on the dashboard; the phones install it
  themselves: [docs/features/app-signing.md](docs/features/app-signing.md).
- **Remote admin**: a parent's phone can open the dashboard from outside
  the home over the same tunnel:
  [docs/features/remote-admin.md](docs/features/remote-admin.md).

**Safety scanning** (off by default)

- On a managed phone, OptiGate checks new photos and videos (words in
  pictures included), texts in Google Messages, and searches and AI Mode
  questions in Chrome and the Google app. It alerts the parents to
  possibly sexual pictures, weapons or drugs, abusive words, and signs
  of grooming or bullying. A picture counts as possibly sexual only when
  two separate detectors agree, and in a video on two frames: fewer
  false alarms, but it can miss some. The phone does the checking, with help from
  the box (transcribing flagged videos, judging conversations); nothing
  goes to an outside service. A possibly sexual picture is never copied
  off the phone; other flagged photos are kept encrypted on the box for
  a parent to look at. Turning it on also checks the last 60 days.
  Transcribing and judging are the box's optional checker: setup asks
  whether to install it on a machine with four cores, 16 GB of memory
  and a CPU with AVX2. Without it, the phone's own checks work the same:
  [docs/features/safety-scanning.md](docs/features/safety-scanning.md).
  Read [the US legal notes](docs/features/safety-scanning-us-law.md)
  before turning it on.

**Integrations**

- **Twitch**: approved channels' live streams and past broadcasts on
  OptiGate's Watch page, with search and requests:
  [integrations/twitch/docs/setup.md](integrations/twitch/docs/setup.md).
- **Discord**: a child can join only the servers a parent approves; a
  refused join appears on Activity for one-tap approval:
  [integrations/discord/docs/setup.md](integrations/discord/docs/setup.md).
- **Amazon Kindle**: in Chrome, only books a parent approves open in the
  Kindle web reader; the Kindle app is kept from getting books:
  [integrations/kindle/docs/setup.md](integrations/kindle/docs/setup.md).
- YouTube: kids can ask for live streams (live is on per person),
  channels have Videos, Shorts and Favorites tabs, and a video can be
  asked for by pasting its link into the Kids Check.
- Integrations can name categories that block them.

**Dashboard**

- **A new admin interface**, for the computer and the phone, with seven
  places: Home (what needs you now), Children, Devices, Rules,
  Integrations, Activity and System.
- **A Home page** opens first: each child right now (schedule, pause,
  phone time) with Pause and More time, and in one place everything that
  waits for a parent: safety alerts, apps to approve, requests for time,
  sites and videos, and new devices. A search box finds a child, device,
  site, app or setting.
- **A new menu**: Home, Children, Devices, Rules, Integrations, Activity
  and System. A bar at the bottom of a phone's screen goes to the daily
  pages. Old addresses and bookmarks still work.
- **An Alerts page** (under Activity) lists every child's safety alerts,
  related ones together, with what a parent could do about each. A row
  never says what was found; opening one does, and is in Events.
- **A plain list of the children**: what is on for each now, what waits
  for you about them, their devices, and Pause. **Pause everyone** pauses
  all of them at once. Deleting a child is on their own page, under
  Account.
- **A child's page starts with now**: what schedule is on and what is
  next, whether they are online, and Pause, More time, Use another
  schedule and Send a message. Under it are tabs, the first with what
  waits for you about this child and their phone time today. Schedules
  says what each one does and who else it is for, and adds one for this
  child. Apps lists the phone's apps with today's use and one choice for
  each: allowed, some minutes a day, or not allowed. Sites and shows adds
  a site for them, or takes only them off one.
- **One Rules page** for schedules, categories, sites and filters, a tab
  each, in place of four pages. The less-used parts are folded, each
  saying how it stands. Old addresses and bookmarks open the right tab.
  Each rule says in words what it does and names who it applies to, and
  always-allowed sites are in the same list as the others.
- **One Devices page.** A device nobody chose for yet comes first, with
  "Whose is it?" answered there. Then a plain list: whose each device is,
  whether it is online or when it was last seen, and Pause. It filters by
  child and searches by name, maker or address, and **Select several**
  acts on more than one. Groups and Away from home are other tabs.
- **A device's and a group's page start with now** too: whose it is,
  whether it is online, what schedule is on, and Pause. Under it is one
  row per setting that says how it is, with Change beside it.
- **"Can they open it?"** on the Rules page: pick a child and type a site.
  It says yes or no and why, names the rule, and can allow the site for
  that child.
- **One page for all integrations**: what each does, which children it is
  for and what is waiting. Every integration's own page now
  has the same four tabs: what is waiting, what you approved, children, and
  setup. Away from home leads the list and the menu, on a page with its
  phones, your own phones and its settings.
- **Activity** (it was the Report) opens on today and says in one sentence
  what was recorded. Then one row per site and child: how often, when
  last and why it was allowed or blocked, with Allow, Why? and each of
  its times. Its other parts are the sites visited most, and every name
  looked up. It has rolling periods and dates of your own. Every different
  search on the Watch page is listed, with its words. What children
  ask for is on Home, where a site can be allowed for everyone too.
- **One System page** for the box itself, in place of eleven. Health says
  what needs a look and what to do about it, and folds the parts that
  work; the switch that turns filtering off for the whole house is there
  too. Settings has one row for each setting, saying how it is now, and a
  box to find one. Events says in words what OptiGate noticed.
- **Lists fit a phone's screen**: each row is a card with its buttons in
  reach, instead of a table cut off at the side.
- **Holidays** for schedules, with a note on the Kids Dashboard.
- **Alerts on the children's devices**: a bell on the Kids Dashboard
  and push alerts (off by default).
- Filtering can be turned off for the whole house, and back on, from the
  dashboard.
- A redesigned device page for managed phones, summary first.
- Live monitoring of the network card, and blocking of DNS-pinned
  connections per device or person.
- A restore downloads the category lists again at once.

### Changed

- AdGuard Home is removed. DNS filtering, SafeSearch, YouTube
  Restricted Mode and the ad, tracker and malware lists now run in
  OptiGate's own DNS server.
- Faster Activity and Watch pages, and a policy that is rebuilt only after
  an edit.
- The database uses numbered migrations.

### Fixed

- Crunchyroll's player: the licence, next-episode and moved manifest
  addresses are allowed.
- A device's old address answering ARP no longer moves its binding.
- A new child or device never gets a deleted one's id, so it no longer
  takes over the old one's activity and watch history.
- Taking a child, group or device off a schedule while "Use another
  schedule" had it on for them left that choice behind. It held back
  every other schedule they have, bedtime included, for up to a day. The
  choice now ends with the change.
- A device flooding the DNS server with lookups no longer pushes the
  other devices' lookups out of Activity: only its own are left out.
- Whether OptiGate checks for new versions is now part of a backup.
- One malformed line in a downloaded filter list no longer stops the
  lists after it from updating.
- Many smaller fixes from a full review of the code.

### Upgrading from 1.0.x

- Upgrade as usual (`install.sh` again, or `git pull` and
  `sudo ./setup.sh`). DNS moves from AdGuard Home to OptiGate's own
  server; anything set in AdGuard's own screens has to be set again:
  [docs/server/deployment.md](docs/server/deployment.md#moving-from-adguard).

## 1.0.1 (2026-10-22)

Documentation only; no change to how OptiGate works.

- README: what the Report records and how stored secrets are protected,
  stated precisely.
- Code comments and docs no longer refer to internal notes by file paths
  that aren't part of this repository.

## 1.0.0 (2026-10-22)

The first public release.

- Per-person boundaries: sites, content categories and schedules for each
  child, a group, a device or the whole house, enforced on every device
  without configuring it.
- Network-level interception (ARP redirect and an `nftables` policy
  engine) as an opt-in Compose profile, with a captive portal that ties a
  new device to its person.
- DNS filtering with AdGuard Home: categories, SafeSearch and YouTube
  Restricted Mode, ad, tracker and malware lists.
- A Squid proxy with per-domain modes: checked by name and passed
  through, decrypted for page-level rules, or trusted.
- The admin dashboard: Report with one-tap approvals, Users, Domains,
  Categories, Schedules, Devices, Integrations, Health, Events and
  Settings, with encrypted backups.
- The Kids Dashboard at `https://optigate.home`: what is open now and
  next, site checks, requests, and what was newly approved.
- YouTube integration: approved channels and videos on OptiGate's Watch
  page, with search and requests.
- Crunchyroll integration: approval show by show.
