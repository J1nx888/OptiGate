# Safety scanning

Safety scanning end to end: how a child's managed Android phone checks its own new photos, what a parent is told, and what never leaves the phone.

**Source:** on the phone, `android/app/src/main/java/org/optigate/app/` (`core/` the rules, `device/` the rest); on the box, `dashboard/services/safety_findings.py`, `safety_media.py`, `safety_vault.py`, `plain_photo.py`, `safety_alerts.py`, `phone_safety.py`, `safety_models.py`, `dashboard/safety_sweep.py`; the pages, `spa/src/pages/alerts/`, `spa/src/pages/devices/PhoneSafety*.tsx`.

**Related:** the design and what was measured · [US law for parents](safety-scanning-us-law.md) · [Protection away from home](away-from-home.md)

## At a glance

- **Off by default, per phone,** turned on and off only at home on the phone's device page. The child isn't told.
- **The phone does the checking.** No picture goes to the cloud or to anyone else.
- **Possibly sexual: a text alert and nothing more.** The picture is never copied, sent, or shown on the box. Two detectors look, and both must agree before there's an alert. When only one of them thinks so there is none, but that picture is never sent either.
- **Possible weapons or drugs, or flagged words:** a text alert, and the picture too when it's an ordinary photo. For one flagged only for its words, a stricter check must first find nothing possibly sexual in it. Any other picture stays on the phone.
- **The detectors are often wrong, both ways.** An alert says "possible", never "found". No alert doesn't mean there was nothing.

## What the box needs

Scanning itself runs on the phone, and the box serves the phone part of its models. The box's own checker (`safety-worker`) transcribes flagged videos and judges conversations. **It's optional**:

- `setup.sh` asks whether to install it, on a machine that can run it, and keeps the answer as `SAFETY_CHECKER` in `.env` (`yes` or `no`). To change it later, edit that line and run `sudo ./setup.sh`; `no` removes the container.
- It installs after everything else is up, so a download that fails is a warning and leaves the household filtered.
- **Without it** the phones check photos, videos, words and searches the same. Conversations aren't judged for bullying and grooming (the box drops what a phone sends, unread), and flagged videos get no transcript. While a phone has scanning on, System > Health says so, and so does the phone's own page (`dashboard/services/safety_checker.py`).

What it needs, which a filtering-only box doesn't:

- **Memory: 16 GB in the box.** `safety-worker` is capped at 8 GB with no swap (`docker-compose.yml`): Granite Guardian 8B takes about 5.4 GB while conversations wait to be judged, beside whisper's job. It runs llama.cpp with `--cache-ram 0`: its prompt cache would otherwise grow past the cap. With 8 GB in the whole box, the cap alone would take all of it.
- **A CPU with AVX2** (x86-64). whisper.cpp and llama.cpp are built for AVX2, AVX, FMA and F16C without AVX-512, so an image built on one machine runs on another; a CPU without AVX2 can't run them. OptiGate's own box is an Intel N100.
- **Two cores at the lowest priority.** The worker is pinned to cores 2 and 3 (`cpuset`), so the box needs at least four: Docker refuses to start it on fewer.
- **Heat: not measured.** The worker runs its two cores flat out while it judges or transcribes, and nothing pauses it on temperature. Give a fanless or small box room to breathe.
- **Disk and the first build:** the image downloads and checks whisper small.en (about 260 MB) and Granite Guardian 8B (4.9 GB) from their public sources, and compiles both programs, so installing it takes much longer than the rest. `setup.sh` asks for about 30 GB of free disk before offering it. `setup.sh` also downloads the box's share of the phone models (about 170 MB) from the public repository's release ([deployment.md, step 9](../server/deployment.md)).

The models' licences, and what was changed in each, are in `android/app/src/main/assets/safety/models-licenses.txt`.

## What is checked

| | |
|---|---|
| **Checked** | New photos on the phone's own storage since scanning was turned on: the camera, screenshots, downloads, and pictures apps save there, hidden folders included (chat apps keep theirs there) |
| **The last 60 days** | Once, when scanning is turned on: the photos already on the phone taken or added in the 60 days before, hidden folders included. Only while the phone is plugged in, after new photos, newest first; the device page shows how far it is. What it finds is alerted like a new photo, and the alert says it came from this scan and gives the file's date |
| **Words in them** | Upright, printed-looking words: a word list and an abuse model. The alert carries the words read, at most 2,000 characters |
| **Texts and searches** | internal #535, under the same switch. Texts in Google Messages (SMS, MMS, RCS), sent and received, with the 5 before and 2 after (design 11.1). Searches once submitted in Chrome and the Google app, and questions once sent in their AI Mode (English only, design 11.4), with the 5 searches before and the 2 after; search alerts are listed only unless "Push search alerts" is on (11.2). Other browsers aren't read: approving one in install approvals lets its searches go unchecked |
| **Read counts** | Each reader (the SMS and MMS databases, Google Messages' screen and notifications, Chrome, the Google app) sends the box how many texts or searches it read since scanning was turned on, and when it last read one: never words, numbers or names. The device page lists them, so a reader that reads nothing on a phone shows (design 11.3). This tells the box when the child last texted or searched |
| **Not checked yet** | Other chat apps (Snapchat, Instagram, TikTok and the rest), and photos already on the phone from more than 60 days before scanning was turned on |
| **Can't be checked** | Media inside another app's private storage, pictures only in the cloud, other devices, a file that can't be decoded or is over 64 MB |
| **Not looked for in pictures** | Violence: it flagged too many ordinary photos of people. It stays planned for words |

A photo deleted before it could be checked is an alert of its own, with nothing about its content. One is usually nothing; several in a row may be worth a conversation.

## The two paths

A picture of one colour all over, such as a pocket shot or a covered lens, counts as blank. Any detail at all, and it's checked like the rest.

1. **The nudity models first** (Marqo and NudeNet). Both at their thresholds send the photo down the **sexual path**: a text record (which file, which folder, when) and nothing else. The app's code has no way to send a picture from here, and the box would refuse it. **Only one at its threshold** raises no alert for nudity, but the photo can't be sent for anything else either: it goes on to steps 2 and 3, text only. In a video, both must agree on **two frames**.
   - **Why both:** each alone flags ordinary pictures too often. On a child's real phone, one was enough to flag 4 of 8 ordinary videos; with this rule none was (measured).
   - **What it costs:** real nudity that only one of them sees raises no alert. How much that is hasn't been measured.
2. **Then weapons and drugs** (SigLIP). A flagged photo raises an alert, and is sent only if **all** of this holds:
   - it is one plain JPEG or PNG: no video or second picture in it, not see-through, at most 32 MB;
   - with its metadata removed (place, time, camera, thumbnail) and turned upright, it is checked **again**, and is still flagged and still not possibly sexual.

3. **Last, its words**: one flagged for nothing else is sent only if, besides all of that, a stricter check finds nothing possibly sexual in the whole picture, in large pieces of it, or in any photo found in it, and the words still flag it. One with a photo too dark or flat to judge, or with several photos found as one, isn't sent. A very small photo in it, up to about 64 px, mostly isn't looked at. If it isn't sure, the alert carries the words alone.

The thresholds have a fixed floor in the code: a picture at or over either one is never sent, and no setting changes that.

## The picture's way to the box

1. The phone encrypts it under a key of its own, wrapped by one in the phone's secure hardware, where the child can't open or delete it.
2. It is sent once the box has the alert, in small signed parts through the tunnel. One cut off goes on from there.
3. The box encrypts each part as it arrives, checks the whole again, and keeps it at most 14 days. It is never in a backup.
4. The phone deletes its copy when the box has it, when scanning is turned off, or after 3 days. A picture that couldn't be sent in 3 days is an alert of its own.

## What a parent does

- **A push** says only that an item on a phone was flagged, and every page has a banner until someone opens it. A push ntfy refuses isn't lost: it goes with the next one, or the box tries again within 5 minutes, until it gets through or the alert is opened.
- **Activity > Alerts** lists every child's new alerts and any with a picture; Handled shows the rest. Alerts of the same child, type and contact within 3 days are one row, self-harm never. **The device page** lists its own phone's at its top, with the handled ones in its Safety scanning group. Neither says what was found until an alert is opened, which shows what a parent could do about it. Opening one, looking at its picture, marking and deleting are all in Events, by name. All of it works from away; turning scanning on or off doesn't.
- **A possible sexual content alert** shows the next steps of the [legal reference](safety-scanning-us-law.md). Don't copy, screenshot or send the picture, not even to the other parent.
- **We talked about it, Reviewed and False alarm** only mark the alert, or every alert of a row. If some of them were never opened, the page asks first. If a picture is still on the box, it asks whether to delete it.
- **Deleting** an alert, or clearing the handled ones, can't be undone. Keep one you may report: its text is the only record on the box of which file it was.
- **False alarm** is counted. It never makes scanning less cautious.

## When it isn't fully working

The device page says how scanning stands, and a banner and push follow when it can't work:

| It says | What it means |
|---|---|
| Checking new photos and videos | Every model passed its check |
| Waiting | A model is still being checked or downloaded |
| No access | The phone couldn't give the app access to its photos |
| Limited: all-files access is off | Hidden folders can't be read. It needs a USB debugging hour to turn on again |
| Limited: a model failed its check | Photos wait until it is downloaded again or the app is updated |
| Alerts haven't reached OptiGate, since when | At its last check-in the phone held alerts for over an hour that the box hasn't taken (`safetyReport.ts`); shown with scanning off too, and without a push |

## Where to change things

| To change | Edit |
|---|---|
| The sexual path's floor and levels | `core/SafetyFloor.kt` (only with a measurement; see the design, section 5) |
| What counts as blank | `core/Detail.kt` (only with a measurement) |
| What flags a photo, and the share | `core/VerdictRule.kt`; SigLIP's prompts, `safety-models/prompts.txt` (a new model release) |
| Which flagged photos may be sent | `core/UploadCheck.kt` **and** `dashboard/services/safety_media.py`: both must agree |
| What a plain photo is | `core/JpegStripper.kt`, `PngStripper.kt`, `SamsungTrailer.kt` **and** `dashboard/services/plain_photo.py` |
| How photos are found | `device/MediaFinder.kt`, `MediaWatch.kt`, `HiddenMedia.kt` |
| The queue and sending | `device/PhotoQueue.kt`, `PhotoVault.kt`, `core/PhotoUploader.kt` |
| The alerts, the push, clearing | `dashboard/services/safety_findings.py` |
| Storing, showing and destroying a photo | `dashboard/services/safety_media.py`, `safety_vault.py` |
| How long things are kept | `safety_findings.RETENTION_DAYS` (alerts and their photos), `safety_media.ABANDONED_AFTER`, `core/QueuedPhoto.kt` (the phone) |
