# Check-in mode: borrow by checking in, no member accounts

In **check-in mode** (`checked_in`) a makerspace has no member accounts. A visitor borrows by typing
their name; SpaceWorks matches it against an upstream check-in roster (for example the TinkerHub
check-in app) and accepts the request only from someone currently checked in at this space, for the
required purpose, with a project chosen. Staff still review every request and record the handover
evidence as usual.

> **Trust boundary.** The roster is public and carries no secret, so a match proves that *someone*
> with that name is checked in, not that the visitor is that person. It is a presence filter, not
> authentication. Rules: [Check-in gated requests](INVARIANTS.md#check-in-gated-requests).

## Accounts and staff sign-in

Visitors using check-in do not create a SpaceWorks account or enter a password. The public borrow,
self-checkout and machine-service forms use the confirmed roster name; they do not require an email
address, phone number, email verification or two-factor enrollment. The server still checks the roster
when the request is submitted. Turning `member_accounts` off also removes the member-area link and
account settings; it does not change the selected request policy.

Staff use their existing username and password when password sign-in is enabled. Check-in hosting does
not require social sign-in, an external identity provider or an email recovery setup. Email-code password
recovery and configured institutional OIDC remain optional, separate capabilities; enable them only if
your deployment needs them. Staff permissions, active-account checks, session protections and required
password changes still apply. Disabling member accounts never disables staff administration.

## 1. Modules

| Module | Setting | Why |
|---|---|---|
| `membership` | **off** | While it is installed every request needs an active member, and the mode cannot be set |
| `member_accounts` | off (recommended) | Nobody signs up; check-in mode ignores accounts anyway |
| `request_workflow`, `guest_handover`, `telegram`, `reports` | on | The request queue, front-desk handouts, staff alerts, the ledger |

The installer's check-in option starts from the `checkin` module profile and forces on `reports`,
`telegram`, `guest_handover`, `machines`, `machine_service`, `printing`, `maintenance` and
`procurement`, with `membership` off. Untick what you do not use.

## 2. Server settings (deployment defaults)

These are the **defaults** for every makerspace on the server. Each makerspace can override the roster
URL, purpose and provider name for itself (below); a field it leaves blank uses the value here. A
server with no per-makerspace values behaves exactly as these settings say.

| Variable | Default | Meaning |
|---|---|---|
| `CHECKIN_API_URL` | empty (no default roster) | Full URL of the default roster, fetched with a plain `GET`, no auth. Redirects are not followed |
| `CHECKIN_REQUIRED_PURPOSE` | `Working on a project` | Only rows with exactly this purpose (case-insensitive) may borrow. Must not be blank when `CHECKIN_API_URL` is set |
| `CHECKIN_PROVIDER_NAME` | empty | Name of your check-in system in borrower copy (e.g. `Maker Gate`). Empty uses "TinkerHub" for a TinkerHub roster URL, otherwise neutral wording |
| `CHECKIN_TIMEOUT` | `5.0` | Seconds before the roster counts as unavailable. Must be positive |
| `CHECKIN_CACHE_SECONDS` | `30` | Name-search cache in seconds. Submission and recent history each fetch a fresh roster |
| `CHECKIN_MAX_RESPONSE_BYTES` / `CHECKIN_MAX_ROWS` | `1048576` / `2000` | Larger rosters are refused as unavailable |
| `THROTTLE_CHECKIN_HISTORY_IP_BURST` | `10/min` | Burst limit per IP for anonymous recent history requests |
| `THROTTLE_CHECKIN_HISTORY_IP_HOUR` | `60/hour` | Hourly limit per IP for anonymous recent history requests |
| `THROTTLE_CHECKIN_HISTORY_MEMBER` | `30/hour` | Recent history requests per signed-in member or API client |
| `THROTTLE_CHECKIN_HISTORY_MID` | `20/hour` | Recent history requests per verified roster ID in a makerspace, charged after the name matches |

A non-positive timeout, or a blank purpose while `CHECKIN_API_URL` is set, stops the backend from
starting. The **upstream space ID** is not an environment variable; it is stored on the makerspace
(step 3).

The bundled, production, cloud and development Compose configurations forward all four
history throttle settings. Set overrides in the environment used by Compose and recreate the
backend. For a hand-managed deployment, set them in the backend process environment.

### Per-makerspace roster

A makerspace whose check-in system differs from the server default sets its own **roster URL**,
**required purpose**, **check-in system name** and **upstream space ID**, in the console or with the
command in step 3. Rules:

- **Blank means "use the server default"**, field by field. One exception: a makerspace with its own
  roster URL does not inherit `CHECKIN_PROVIDER_NAME` (that name belongs to the default roster), so it
  shows "TinkerHub" only for a TinkerHub URL, and neutral wording otherwise, until you name it.
- **The URL must be a public `https://` address.** A Space Manager types it and the server fetches it,
  so it is checked when saved *and again on every fetch*: an address that is, or resolves to, a
  private, loopback, link-local (including the `169.254.169.254` cloud-metadata address), carrier-NAT
  or otherwise internal network is refused, a URL carrying a username or password is refused, and
  redirects are never followed. The server's own `CHECKIN_API_URL` is operator-controlled and keeps its
  existing behaviour.
- Each roster is cached separately for the name search, so one makerspace's lookup never shows people
  from another makerspace's roster.
- A makerspace in check-in mode with no roster at all (none of its own, no server default) tells
  borrowers *Check-in is not set up for this makerspace yet* (a 503) rather than admitting anyone.

## 3. Turn it on

**Fresh install.** At **Who can submit borrow requests?** choose **4** (check-in API), then give the
roster URL, your space's number in the check-in system and the purpose. Setup writes the URL and
purpose to `.env` and applies the mode after creating the makerspace. If any answer is invalid, or
`membership` ends up ticked, it warns and keeps "an account is required"; read the warnings.

**From the console (Space Managers and superadmins).** **Settings → Members & access → Check-in**:
set **Who can submit borrow requests** to *Anyone checked in*, fill in the roster URL (blank uses the
server default shown in grey), the required purpose, the check-in system name and the upstream space
ID, press **Test connection**, then **Save check-in settings**. Saving refuses (and changes nothing)
while `membership` is installed, without a roster URL here or on the server, or without a space ID.
Other staff see the card read-only, and only while check-in is on.

**Existing install, from the command line.**

```bash
cd /opt/spaceworks
# 1. Add to .env (replace existing lines):
#    CHECKIN_API_URL=https://checkin.example.org/api/roster
#    CHECKIN_REQUIRED_PURPOSE=Working on a project
bash scripts/init-host-orchestration.sh
scripts/spaceworks-compose.sh bundled up -d

# 2. Make sure membership is off for the makerspace:
bash scripts/update.sh --modules-only --makerspace YOUR_SLUG

# 3. Select the mode and the upstream space ID together:
scripts/spaceworks-compose.sh bundled run --rm --no-deps -T backend --role management \
  python manage.py set_request_access --makerspace YOUR_SLUG --mode checked_in --checkin-space-id N
```

To give one makerspace its own roster instead of (or without) the `.env` default, add
`--checkin-api-url URL`, and optionally `--checkin-purpose TEXT` and `--checkin-provider-name NAME`
(an empty string clears a value back to the server default). The URL gets the same public-https check
as the console, and the change is audited as `checkin.settings_updated`.

It prints `Borrow requests for YOUR_SLUG: anyone checked in upstream and working on a project.` It
refuses (and changes nothing) while `membership` is installed, while neither the makerspace nor
`CHECKIN_API_URL` gives a roster URL, or without a positive space ID. Check the live policy at any time
with `... python manage.py list_modules --makerspace YOUR_SLUG --json` (the `request_access` field). The
console card, this command and the installer all go through the same writer.

To leave check-in mode, pick another option in the console card, or run the same command with
`--mode accounts` (signed-in accounts) or `--mode anyone` (no account, name and contact details).
Installing `membership` also overrides it.

## 4. What the roster must look like

A JSON array of objects. `null` is treated as an empty roster (nobody checked in), not an error.

```json
[
  {
    "mid": 4021,
    "name": "Asha Menon",
    "spaceId": 1,
    "purpose": "Working on a project",
    "projectName": "Line-following robot",
    "checkInTime": "2026-10-22T09:15:00+05:30",
    "checkOutTime": "2026-10-22T18:00:00+05:30"
  }
]
```

| Field | Rule |
|---|---|
| `mid` | Positive integer, unique per person. Rows sharing a `mid` are all ignored |
| `name` | Non-blank. Matched exactly after case-folding and collapsing spaces; punctuation counts |
| `spaceId` | Must equal the makerspace's check-in space ID. A row without it never matches |
| `purpose` | Must equal the makerspace's required purpose, else `CHECKIN_REQUIRED_PURPOSE` (case-insensitive) |
| `projectName` | Must be non-blank |
| `checkOutTime` | Optional; if present and in the past, the check-in has ended. Times must include a timezone |

Invalid rows are skipped. A non-2xx answer, a redirect, a timeout, invalid JSON, anything other than
an array or `null`, or a non-empty array with no valid row makes the service **unavailable**: borrowers
see an error and nobody is denied on a technicality. That is deliberate (fail closed).

Test the roster with **Test connection** in the console's Check-in card: it reads the roster once and
reports how many people it lists (and how many at your space ID), or why it could not: unreachable,
timed out, not JSON, not a list, a redirect, or a refused (private or internal) address. It never shows
the roster's own response. From the server you can also run:

```bash
curl -fsS "$CHECKIN_API_URL" | head -c 600
```

## 5. What borrowers see

**Everyone checks in, including signed-in staff and members** — an account is never a bypass in this
mode. The same applies to public self-checkout and public machine-job requests.

1. The borrow panel says **Borrow with check-in**. The visitor types their name as it appears in the
   check-in app and presses **Find me**.
2. Matches are listed with **That's me**. A match that cannot borrow says why: not checked in as the
   required purpose, no project chosen, or the session ended. A single eligible match is confirmed
   automatically.
3. They submit. The server re-reads the roster at that moment, so someone who checked out in between
   is refused with *You are not currently checked in.*
4. They get a reference token and a private status link. **My requests** keeps saved private
   status links in this browser, separately for each makerspace.

After confirming their name, visitors can choose **Show my recent requests**. SpaceWorks fetches a
fresh roster and checks the name and current eligibility again. The summary shows up to the three
newest hardware requests per status from that makerspace with matching roster provenance. It shows
statuses, dates, item names and request quantities. The owner accepted on 2026-11-28 that anyone
who knows the name of an eligible person on the public roster can see that person's recent summary.
The response omits private link tokens and totals per status. It uses `Cache-Control: private, no-store`.

Saved hardware and machine-service status links still work after upstream checkout. Reading them
does not require a SpaceWorks account, login, two-factor enrollment or another roster lookup.
Hardware status shows the requested, accepted, issued and returned quantities for that request,
including partial approvals and returns; these are not inventory stock counts.

Treat each saved link as private: anyone using the same browser can read its saved requests.
Remove saved entries on a shared browser when finished. Removing an entry clears that browser's
shortcut, not the request or the private link's read access. Keep the private link elsewhere if you
need to return from another browser or after clearing browser storage. The private status link is
the ongoing way back to a specific request. A typed name, roster identity, email or phone cannot
recover that link.

Signed-in personal accounts can also see their own requests in this makerspace without current
presence or community membership. Recent hardware history groups the latest three per status and
includes totals and private links, with the full list still available. Machine-service history uses
the request's member owner. A check-in principal is a stable walk-in record and confers no access to
an account's history.

Limits: 20 requests per person per hour (`THROTTLE_CHECKIN_MID`), plus per-IP limits, and at most 50
outstanding unreviewed account-less requests per makerspace (`ANONYMOUS_REQUEST_OUTSTANDING_LIMIT`). The
per-person limit counts only submissions whose typed name matched that person on the roster, so someone
who reads a person's roster entry cannot use up that person's limit with wrong names. Wrong guesses
count against the per-IP limits instead, which are checked before the roster is read.

Recent history has its own IP and member throttles before the roster fetch and its own per-person
budget after the match. Those calls use no lookup, submission or return allowance.

**Switching modes while someone has the form open.** If you change between *anyone* and *checked in*
while a visitor's form is open, their submit is refused with *This makerspace changed how requests
work. Reload the page.* and a **Reload** button, instead of errors about fields they were never shown.
A correct submission for the current mode is never affected. **Find me** also refuses, with the same
message the borrow form would give, when the borrow form, self-checkout, machine-service and printing
are all switched off, rather than matching a name nothing can use.

Borrower-facing text names your check-in system with the makerspace's **check-in system name**, else
`CHECKIN_PROVIDER_NAME` ("Confirm your name as it appears in *Maker Gate*"). Unset, it falls back to
"TinkerHub" only when the roster URL in use is TinkerHub's, and otherwise reads "as it appears on the
check-in list". The wrong-purpose refusal quotes the purpose in use.

## 6. What staff see

Requests arrive in **Requests** like any other, under the person's roster name (not what they typed),
with no email or phone. The request drawer has a **Checked in** row: purpose, project and when the
check-in was verified. Each roster person becomes a stable walk-in record, so their history, overdue
items and restrictions follow them across visits; restricting that record blocks their future
requests and self-checkouts. A restricted person can still **return** a tool they self-checked-out,
with the usual return photo and remark, so restriction never keeps hardware out longer; a suspended
record is refused everywhere and must return at the desk. Accept, issue and return use the ordinary request workflow. Issue requires a photo and
individual asset scans where applicable; a container is optional, and an assigned container requires
its matching QR scan. Return requires a photo and remarks. Telegram alerts go out if configured.

If borrowers report errors, check in this order: **Test connection** succeeds (above), the row's
`spaceId` matches the ID you set, and the purpose text matches exactly.

### Check-out and return after a policy change

Hardware submission, checkout and return fetch a fresh roster before writing and recheck
the effective check-in policy, roster binding and match eligibility under the makerspace
lock. Where the original walk-in record was converted to a full account, the person must
sign in as that account. New self-checkout loans carry the same verified roster provenance
as reviewed requests. Loans created without a roster binding lack cross-roster provenance.
A roster that reassigns an existing MID to someone else can reuse the local principal.
For that reason, keep MIDs unique to a person over time.

### Existing machine jobs after a roster change

Machine and printer submissions and uploads require a matching saved roster binding when
reusing an existing walk-in. Hardware requests record their own roster binding. A later request
cannot establish which roster created a legacy identity, and a deployment-default URL change
leaves no per-space settings audit. If the walk-in is refused, ask the space's staff to verify the
person's identity and help them sign in with their own account. Staff can use the normal walk-in
conversion flow where appropriate. That account keeps ownership of the existing jobs and uploads.

### Recent history after a roster change

Each hardware request verified through check-in records a binding to the roster URL and upstream
space ID used at verification. The summary shows only requests bound to the current roster. Imported
requests start with no binding, even if the target is later configured with the source roster URL
and space ID. A missing, suspended or inactive check-in record gives an empty summary, and opening
the summary creates no walk-in record. Restricted visitors can still see their recent requests while
eligible on the roster.

During the 1.0.1 upgrade, `hardware_requests/0027_checkin_roster_binding` fills the binding only for
legacy check-in requests with a makerspace-specific roster URL, a verification timestamp, and no
recorded roster URL change, upstream space ID change or tenant import at or after that timestamp.
A fresh upgrade skips legacy requests that used only the deployment-default `CHECKIN_API_URL`.
If an earlier installation acquired bindings for the wrong roster, run the following for each
affected makerspace before making history available to borrowers.

```bash
scripts/spaceworks-compose.sh bundled run --rm --no-deps -T backend --role management \
  python manage.py clear_checkin_roster_binding --makerspace YOUR_SLUG
```

The command clears all saved roster bindings for that makerspace. The requests and their private
links remain available. Requests verified after the cleanup record their current roster binding.
A contention error rolls back the entire clear. Retry after the competing operation finishes.
