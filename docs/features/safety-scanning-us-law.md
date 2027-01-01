# OptiGate safety scanning: a US legal reference for parents

For safety scanning of photos, videos, texts and searches ([the walkthrough](safety-scanning.md) says what is scanned today). Section 3 sets rules the code must follow, and section 4 is the text for the alert's "next steps" page.

> **Not legal advice.** This is general information about US law, written for parents and for the people who build OptiGate. It isn't legal advice and creates no lawyer-client relationship. Laws differ between states and change over time. Sources are listed in section 10, with what was checked and what wasn't. If you are dealing with a real situation, especially one involving police, talk to a lawyer in your state.

---

## 1. The short version

- **A sexual image of anyone under 18 is illegal to make, copy, keep or send in the US.** That applies to parents. It applies when the child took the picture of themself. It applies to a copy made automatically by software, once you know the software makes it.
- **So OptiGate never copies such an image.** When the scanner thinks an image or video might be sexual, only a text description leaves the phone. Nothing goes to the box, the admin portal, a backup or anyone else, and no thumbnail is made.
- **If you get that alert:** don't screenshot, forward or save the image. If an adult or a blackmailer may be involved, keep the phone as it is and report it (section 4).
- **Reading a teen's messages is a grayer area.** Federal courts have allowed a parent to consent for a minor child in good faith. Some states require everyone in a conversation to consent, and at least one state's top court refused to make an exception for parents. Software that captures messages as they arrive can count as "interception".
- **Monitoring your own minor child is not the same as spyware.** Federal law makes it a crime to make, sell or advertise a device mainly useful for secretly intercepting communications. OptiGate is built and described as a parent's tool for their own minor child's phone, and must stay that way.

---

## 2. Federal law on sexual images of minors

### 2.1 What the law covers

- **"Minor"** means anyone under 18 (18 U.S.C. § 2256(1)).
- **"Sexually explicit conduct"** includes actual or simulated sex acts and **"lascivious exhibition of the anus, genitals, or pubic area"** (§ 2256(2)(A)). Nudity alone isn't automatically covered. Whether an image is "lascivious" is decided case by case, which is one reason software can't make that call.
- **"Visual depiction"** includes digital data "capable of conversion into a visual image", stored or transmitted, "whether or not stored in a permanent format" (§ 2256(5)). **An image file, a cached copy, a thumbnail and an encrypted copy are all covered**: each one can be turned back into the picture.
- **Possession:** it is a federal crime to knowingly possess, or **knowingly access with intent to view**, material containing such an image (§ 2252A(a)(5)). Making, receiving and sending it are separate, more serious crimes (§§ 2251, 2252, 2252A).
- **Drawn or AI-made images:** § 1466A separately covers obscene images that show, or appear to show, a minor, and says the minor depicted **need not actually exist** (§ 1466A(c)). This is why OptiGate never generates any sexual imagery, not even for testing.

### 2.2 Automatic copies made by software

Courts have looked at copies a computer makes on its own, such as a web browser's cache:

- In *United States v. Romm*, 455 F.3d 990 (9th Cir. 2006), cached images supported a possession conviction. The defendant knew about his cache files and had accessed and deleted them. As a later opinion quotes it, *Romm* says a person possesses an image if they "seek it out and exercise dominion and control over it", and must at least know the images are stored on something in their possession.
- In *United States v. Kuchinski*, 469 F.3d 853 (9th Cir. 2006), the conviction for images the man had downloaded was upheld. But the court held that images sitting in browser cache files he **didn't know about and couldn't access or control** should not have been counted when setting his sentence.

**What this means for OptiGate:** its design is documented, so everyone running it knows what it does. If OptiGate kept a thumbnail, preview, upload-queue copy or server copy of a possibly sexual image, a household couldn't claim they didn't know about it. **That's why the rule is "no copy at all", enforced in the code, rather than "a hidden, encrypted copy".**

### 2.3 Parents have no general exemption, but there is a narrow defense

Federal law has **no exemption for parents**, and none for images the child made themself. There is one narrow **affirmative defense** to a *possession* charge. It applies if the person:

1. had **fewer than three** such images, **and**
2. **promptly and in good faith**, without keeping a copy or letting anyone but police see it, either **took reasonable steps to destroy** each image **or reported it to a law enforcement agency and gave the agency access** (§ 2252A(d); § 2252(c) is the same).

Notes:

- It is a defense raised after a charge, not permission. It assumes you act **promptly** and keep **no copies**.
- **"Destroy" and "report" aren't equal choices when someone else may be involved.** If an adult, a stranger or a blackmailer is behind the image, destroying it can destroy evidence. Reporting to police (or the CyberTipline, which passes reports to police) is the safer route.
- Whether a parent briefly looking at an image on the child's own phone is "knowingly accessing with intent to view" isn't something a statute or case answers directly. A brief, good-faith check to understand what is happening, with no copy made, is the kind of conduct the § 2252A(d) defense and NCMEC's guidance describe. That is a reasonable reading, not a guarantee. If you suspect an adult is involved, you can skip looking entirely and report.

### 2.4 Reporting duties don't fall on households or on the project

- The federal duty to report to NCMEC's CyberTipline falls on **"providers"** (§ 2258A(a)): an electronic communication service or a remote computing service (§ 2258E(6)). A remote computing service is defined as providing storage or processing **"to the public"** (§ 2711(2)).
- A family's own box, used only by that household, doesn't serve the public. OptiGate's developers run no service and receive no household data. **Our reading: neither is a "provider".**
- Even real providers aren't required to monitor or scan users (§ 2258A(f)).
- **Families are still free to report**, and NCMEC encourages it (section 4).

---

## 3. What OptiGate does, and deliberately doesn't, because of these laws

These rules apply to every household and can't be switched off.

| Rule | Why |
|---|---|
| A possibly sexual image or video is **never copied off the child's phone**: no upload, no thumbnail, no preview, no copy in the upload queue, logs or crash reports | § 2256(5) covers any data that can become the image; *Romm* covers known automatic copies |
| **No setting, button or hidden option** can upload such an item, and a test checks this | The software is public; no household should be able to misconfigure itself into a crime |
| **Uncertain means sexual:** if the scanner isn't sure, the item takes the text-only path | A mistake must lead to *not* storing, never to storing |
| The alert carries **text only**: category, time, where it is on the phone, any text read from the image, whether it was deleted, and a **file fingerprint** (a SHA-256 hash) | A hash or a sentence can't be "converted into a visual image" (§ 2256(5)), so it isn't a visual depiction. That's our reading, consistent with how child-safety groups exchange hashes. |
| The phone's original is **never deleted** by OptiGate | Deleting could destroy evidence; the decision belongs to the parent and, where relevant, police |
| Nothing goes to a **company server**, ours or anyone's; everything stays on the household's own box | Keeps the project out of the "provider" role and holds no family's data in one place |
| No sexual imagery is ever generated or downloaded to **test** the scanner, and no images of children are used in any test set | § 1466A covers images that only appear to show a minor; scraped datasets can contain illegal images unnoticed |
| Non-sexual flagged items (violence, words in images, drugs) **may** be stored on the box: encrypted, 14 days, never in backups, every view logged | No equivalent legal problem; kept minimal anyway |

---

## 4. If you get an alert: next steps (draft text for the app's page)

### 4.1 "An image or video on [name]'s phone may contain sexual content"

**OptiGate did not copy this image or video.** It is only on [name]'s phone. The detector can be wrong (swimwear, medical photos and art sometimes trigger it).

1. **Don't screenshot, forward, save, upload or AirDrop it**, not even to your own phone or to another parent. In the US, copying or sending a sexual image of anyone under 18 is illegal, even to help.
2. **Talk calmly with your child.** Ask whether someone sent it, asked for it or is pressuring them, or whether it was shared between friends. They are not in trouble for telling you, and if someone is threatening them, it is not their fault.
3. **If an adult, a stranger, or anyone demanding money or more pictures is involved:**
   - **Don't pay** and don't send anything. Paying rarely stops the threats.
   - **Don't delete** the messages or the account. Block the person if you need to, but keep everything; it is evidence.
   - Report the account using the app's own report button.
4. **Report and get help:**
   - **A child in immediate danger: call 911.**
   - **Report to NCMEC's CyberTipline** at [report.cybertip.org](https://report.cybertip.org), or call **1-800-843-5678** (24 hours). NCMEC reviews each report and passes it to the right law enforcement agency. A teen can also report on their own.
   - **Or report to the FBI** at [tips.fbi.gov](https://tips.fbi.gov) or **1-800-CALL-FBI** (1-800-225-5324), or call your local police.
   - **Get support:** NCMEC at gethelp@ncmec.org or 1-800-THE-LOST.
   - **Stop it spreading:** [Take It Down](https://takeitdown.ncmec.org) is NCMEC's free service for nude or sexual images taken **when the person was under 18**. It makes a digital fingerprint **on the phone itself**. The image isn't uploaded; only the fingerprint is shared with participating platforms so they can remove copies. Use it **on your child's phone**; don't move the image to another device first. (For images taken at 18 or older, use [StopNCII.org](https://stopncii.org).)
5. **If police are already involved,** leave the phone as it is and follow their advice.

### 4.2 "An item was deleted before it could be checked"

Nothing about its content is known. A single deletion is usually nothing. Several in a row may be worth a calm conversation.

### 4.3 Possible self-harm or suicide risk

The detector often misreads jokes and slang ("kms", song lyrics). Treat the alert as a reason to check in, not proof.

- **Ask directly and calmly** whether they are thinking about hurting themselves. Asking doesn't put the idea in their head; it opens the door.
- **If someone is in immediate danger: call 911.**
- **988 Suicide & Crisis Lifeline:** call or text **988**, or chat at [988lifeline.org](https://988lifeline.org). Free, confidential, 24/7, and also for worried family members ([help someone else](https://988lifeline.org/help-someone-else/)).
- **Crisis Text Line:** text **HOME** to **741741** (Spanish: **HOLA**).
- Keep medicines, sharp objects and firearms locked away while you work it out.
- Avoid punishment or arguments about the phone in the moment; the goal is that they keep talking to you.

---

## 5. State laws

**Every state** has its own laws against sexual images of minors, alongside the federal ones. Many states have also passed **teen "sexting" laws** that treat images shared **between minors** more lightly (a citation, a misdemeanor, or a diversion program instead of a felony). **These lighter rules protect minors, not adults.** A parent who copies or forwards the image is still covered by the full state and federal laws.

Four examples, checked against the statute text:

- **Texas (Penal Code § 43.261):** a minor who sends such an image to another minor, or keeps one, commits a Class C misdemeanor, rising to Class B or A for repeat offenses or intent to harass. There's a defense when the image showed only the two minors, who were in a dating relationship and **not more than two years apart in age** (or married), and it went only between them (§ 43.261(e)). A minor who **didn't make or ask for** an image received from another minor and **destroyed it within a reasonable time** has a defense to the possession charge (§ 43.261(f)).
- **Florida (§ 847.0141):** a first offense by a minor is a **noncriminal violation** (8 hours of community service, a $60 civil penalty, or a cyber-safety program; no jail). A second is a first-degree misdemeanor, a third a felony. A minor who **didn't ask** for the image, **reported it** to a parent, guardian, school or police, and **didn't pass it on** commits no possession offense (§ 847.0141(1)(b)).
- **Pennsylvania (18 Pa.C.S. § 6321):** a minor who sends a sexually explicit image **of themself**, or keeps or views one of another minor aged 12 or older, commits a **summary offense**. Sending another minor's image is a third-degree misdemeanor; doing it to harass or cause distress is a second-degree misdemeanor. The court must first consider a **diversion program**, and records are expunged on completion. **There is no defense for a minor who received an image without asking for it.** The section doesn't cover the most explicit images (sex acts), which fall under the full child-pornography law.
- **Illinois (705 ILCS 405/3-40):** a minor who sends an indecent image of another minor can be found a **"minor in need of supervision"**, a non-criminal finding, and ordered to get counseling or do community service. Other criminal laws can still apply.

The pattern: **the lighter treatment is only for minors, and it varies widely.** Florida and Texas protect a child who reports or destroys an image they didn't ask for. Pennsylvania doesn't. This guide doesn't list every state. Search "[your state] sexting law minors", and read the statute on your state legislature's own website.

---

## 6. Reading a teen's messages

#535 would have OptiGate read a teen's texts and chat messages, mainly from notifications as they arrive, and possibly from the screen. Different laws apply here.

### 6.1 Federal: consent, and "vicarious consent" by a parent

- The federal Wiretap Act allows interception when **one party** to the communication consents (18 U.S.C. § 2511(2)(d)). That doesn't cover interception "for the purpose of committing any criminal or tortious act".
- A teen doesn't consent to their parent reading their messages. Several federal appeals courts let a **parent consent on behalf of a minor child**: "vicarious consent". Washington's Supreme Court listed the Second, Sixth, Seventh and Tenth Circuits as reading the federal law this way (*State v. Christensen*, below).
- The leading case is *Pollock v. Pollock*, 154 F.3d 601 (6th Cir. 1998): a mother recorded her 14-year-old daughter's phone calls. The court allowed vicarious consent where the parent has a **good-faith, objectively reasonable basis for believing it is necessary for the child's welfare**. It added that a parent simply *saying* it was in the child's interest isn't enough.
- Not every court has decided the question. It is strongest when the parent acts on a real safety concern.

### 6.2 States: some require everyone's consent, and one refused a parent exception

- About a dozen states require **all parties** to a conversation to consent before it is recorded or intercepted. Washington, California, Florida and Pennsylvania are commonly listed, but **check your state's own law**.
- **Washington's Supreme Court refused to create a parent exception.** In *State v. Christensen*, 153 Wn.2d 186 (2004), a mother used the speakerphone on the family's cordless-phone base to listen to her daughter's call with her 17-year-old boyfriend, and later testified about it.
  - The court held the conversation was private and neither person had consented.
  - It noted that federal courts allow parents to consent vicariously, but said **Washington's privacy act "contains no such parental exception"**, and declined to create one.
  - The mother's testimony was inadmissible, and the conviction it supported was reversed for a new trial.
- So in at least one all-party-consent state, "I'm the parent" was not a defense to intercepting a minor's conversation.

### 6.3 Capturing messages as they arrive can be "interception"

- Federal courts generally say "intercept" means capturing a communication **at the same time** it is sent, not reading it later from storage.
- In *Luis v. Zang*, 833 F.3d 619 (6th Cir. 2016), the court let a Wiretap Act claim go forward over monitoring software that **captured messages in near real time**, and held that the software's **maker** could be liable too.
- **What this means for OptiGate:** reading notifications or the screen **as messages arrive** is closer to "interception" than reading old messages saved on the phone. It is not, as one research report suggested, automatically safe because it happens on the device. In one-party federal terms, it rests on vicarious consent (6.1). In all-party states it is riskier (6.2).

### 6.4 Messages saved on the phone

- The Stored Communications Act protects messages held by **communication services** (phone carriers, email and chat providers). One federal appeals court held it **doesn't cover data stored on a personal cell phone** (*Garcia v. City of Laredo*, 702 F.3d 788 (5th Cir. 2012)). Reading texts already saved on the child's phone (the 60-day SMS history) is therefore on firmer federal ground than capturing them live. State laws can still apply.

### 6.5 What this means in practice

- The guide recommends that parents use #535 **only for a minor child, on a phone the parent provides, for safety reasons**, which is the vicarious-consent setting.
- The docs tell US users that **all-party-consent states are riskier**, and point Washington readers to *Christensen*.
- **Alerts only, never a feed**, and short-lived snippets keep what is captured to the minimum the safety purpose needs. That is good practice and supports "good faith".
- **Messages other people wrote to the child** are part of what is captured. That is unavoidable in message monitoring, and one more reason to keep the data minimal and short-lived (14 days).

---

## 7. Parental monitoring versus spyware

### 7.1 The law on spyware

- **Using** secret monitoring software on another **adult** (a spouse, a partner, an adult child) without consent can break the Wiretap Act and state laws.
- **Making, selling or advertising** a device knowing its design makes it **"primarily useful for the purpose of the surreptitious interception"** of communications is a separate federal crime, up to 5 years (18 U.S.C. § 2512). In 2014 the seller of the **StealthGenie** phone spyware pleaded guilty under these provisions and was fined $500,000 ([DOJ](https://www.justice.gov/opa/pr/man-pleads-guilty-selling-stealthgenie-spyware-app-and-ordered-pay-500000-fine)).

### 7.2 Why this matters to OptiGate, which is public software

Parental-control software is legal and widely sold. The line § 2512 draws is about **what the software is primarily useful for, and how it is presented**. For OptiGate to stay clearly a parental tool:

- **It manages a minor child's phone, set up by the parent with the phone in hand.** Setup requires a factory reset and USB, and Android then shows that the device is managed. It can't be installed quietly on someone's existing phone.
- **The phone visibly shows it is managed by OptiGate**, and the app is visible. Only the *scanning* is not announced; the management is not hidden.
- **The docs and the project never describe it as a way to watch someone secretly**, never as a tool for monitoring an adult, and never mention spouses or partners except to say "don't".
- **It doesn't hide itself:** no disguised icon, no fake name, no concealment of the app.
- **The household's data stays on the household's box**, not with the project. (In *Luis v. Zang*, the maker's exposure came partly from storing intercepted messages on its own servers.)
- **At 18, monitoring stops.** The docs say to turn the scanner off, or remove management, when a child turns 18 (the age of majority in most states; a few set it higher, such as Alabama and Nebraska at 19 and Mississippi at 21), unless the adult child knowingly agrees.

### 7.3 The "child is not told" choice

The app says nothing on the child's phone about the scanner. Whether to tell the child is a **parenting decision for each household**, made for a minor child on a managed phone the parent provides. For every household:

- the choice is theirs, and many families choose to tell their teen that a safety scanner is on, without saying when it alerts;
- telling the teen also strengthens the "good faith, child's welfare" basis in section 6;
- it must **never** be used on an adult.

---

## 8. Children's privacy laws

- **COPPA** (the federal children's online privacy law) applies to **operators** of commercial websites and online services that collect personal information from children under 13. A parent running OptiGate on their own box, and an open-source project that collects nothing, aren't such operators.
- **State design-code and social-media laws** for minors target online platforms, not a family's own equipment.
- **Illinois BIPA** (biometric privacy) covers things like face geometry and voiceprints and excludes photographs. OptiGate classifies whole images and transcribes speech; it doesn't build face or voice templates. (BIPA can apply to individuals, not only companies, so this design point matters.)

---

## 9. What this guide doesn't settle

- **No court has ruled on a design like OptiGate's**: on-device scanning with text-only alerts. Section 3 applies the statutes and the cache cases by reasoning.
- **Vicarious consent** for reading a teen's messages is accepted by some federal courts and rejected by at least one state supreme court; it is unsettled elsewhere.
- **Whether notification reading counts as "interception"** hasn't been decided for this kind of software.
- **States aren't covered one by one.** Four (Texas, Florida, Pennsylvania, Illinois) were checked against the statute text.
- **If a real case arises, talk to a lawyer in your state** before doing anything beyond the safety steps in section 4.

---

## 10. Sources and what was checked

Checked 2026-11-22. "Read" means the text was read from the source listed; "summary" means only secondary summaries were read.

| Source | Used for | Status |
|---|---|---|
| [18 U.S.C. § 2256](https://www.law.cornell.edu/uscode/text/18/2256) | Definitions: minor, sexually explicit conduct, visual depiction | Read (Cornell LII) |
| [18 U.S.C. § 2252A](https://www.law.cornell.edu/uscode/text/18/2252A), [§ 2252](https://www.law.cornell.edu/uscode/text/18/2252) | Possession offense; the fewer-than-three defense | Read |
| [18 U.S.C. § 1466A](https://www.law.cornell.edu/uscode/text/18/1466A) | Obscene images that appear to show a minor; minor need not exist | Read |
| [18 U.S.C. § 2258A](https://www.law.cornell.edu/uscode/text/18/2258A), [§ 2258E](https://www.law.cornell.edu/uscode/text/18/2258E), [§ 2711](https://www.law.cornell.edu/uscode/text/18/2711) | Provider reporting duty; "provider"; "to the public"; no duty to monitor | Read |
| [18 U.S.C. § 2511](https://www.law.cornell.edu/uscode/text/18/2511), [§ 2512](https://www.law.cornell.edu/uscode/text/18/2512) | One-party consent; spyware devices | Read |
| *United States v. Romm*, 455 F.3d 990 (9th Cir. 2006) | Known cached copies can be possession | Its rule is as **quoted in *Kuchinski*** (read in full). Romm's own text was paywalled or blocked everywhere tried. |
| *United States v. Kuchinski*, 469 F.3d 853 (9th Cir. 2006) ([FindLaw](https://caselaw.findlaw.com/us-9th-circuit/1391767.html)) | Unknown cache files: not counted at sentencing | **Read in full** |
| *Pollock v. Pollock*, 154 F.3d 601 (6th Cir. 1998) ([CRIN summary](https://legallibrary.crin.org/pollock-v-pollock/)) | Parental vicarious consent; the standard | Summary (CRIN), backed by *Christensen*'s description. The opinion itself was blocked on every host tried. |
| *State v. Christensen*, 153 Wn.2d 186 (2004) ([FindLaw](https://caselaw.findlaw.com/court/wa-supreme-court/1077506.html)) | No parent exception under Washington's all-party law; federal circuits that allow vicarious consent | **Read in full** |
| *Luis v. Zang*, 833 F.3d 619 (6th Cir. 2016) ([govinfo](https://www.govinfo.gov/content/pkg/USCOURTS-ca6-14-03601/pdf/USCOURTS-ca6-14-03601-0.pdf)) | Real-time monitoring software can intercept; maker liability | Summary |
| *Garcia v. City of Laredo*, 702 F.3d 788 (5th Cir. 2012) ([Justia](https://law.justia.com/cases/federal/appellate-courts/ca5/11-41118/11-41118-2012-12-12.html)) | Stored Communications Act doesn't cover data on a personal phone | Summary |
| [DOJ: StealthGenie guilty plea (2014)](https://www.justice.gov/opa/pr/man-pleads-guilty-selling-stealthgenie-spyware-app-and-ordered-pay-500000-fine) | § 2512 enforcement against a spyware seller | Summary of the DOJ release |
| Texas Penal Code § 43.261 ([FindLaw, current as of 2026-01-01](https://codes.findlaw.com/tx/penal-code/penal-sect-43-261/)) | Teen sexting example | Read in two copies (FindLaw and texas.public.law), which agree. The official site loads its text by script and couldn't be read automatically. |
| [Florida Statutes § 847.0141 (2024)](https://www.flsenate.gov/Laws/Statutes/2024/847.0141) | Teen sexting example | Read (official, 2024 edition) |
| [Pennsylvania 18 Pa.C.S. § 6321](https://www.legis.state.pa.us/WU01/LI/LI/CT/HTM/18/00.063.021.000..HTM) | Teen sexting example | Read (official) |
| Illinois 705 ILCS 405/3-40 ([Onecle copy](https://law.onecle.com/illinois/705ilcs405/3-40.html)) | Teen sexting example | Read from a copy of the 2013 version (official site failed). Check for later amendments. |
| FBI field-office sextortion pages (for example [FBI Charlotte](https://www.fbi.gov/contact-us/field-offices/charlotte/news/financially-motivated-sextortion-cases-on-the-rise-fbi-charlotte-warns)) | FBI reporting: tips.fbi.gov, 1-800-CALL-FBI | From search summaries of several FBI pages; fbi.gov blocks automated reading |
| [NCMEC sextortion](https://www.missingkids.org/theissues/sextortion), [CyberTipline](https://www.missingkids.org/gethelpnow/cybertipline), [Take It Down](https://takeitdown.ncmec.org/) | Next steps, reporting, removal | Read |
| [988 Lifeline](https://988lifeline.org/), [Crisis Text Line](https://www.crisistextline.org/) | Self-harm next steps | Read |
| States' ages of majority (19 in Alabama and Nebraska, 21 in Mississippi) | Section 7.2 | Common knowledge, not re-checked this session |
| All-party-consent state list | Section 6.2 | Only Washington is backed by a case read here; the others are "commonly listed" |

**Before publishing:** owner review. Optional, if anyone has access: read *Romm* and *Pollock* in full (both were blocked or paywalled everywhere tried; their rules here come from *Kuchinski*, *Christensen* and a case summary), and check the Illinois text against the official site.
