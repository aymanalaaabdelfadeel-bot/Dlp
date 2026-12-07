# Handover

Written at the end of a long build night. It is a briefing for someone who has never seen this repo,
not a changelog. Read it before you touch anything.

## Where things are

- Repository: `github.com/aymanalaaabdelfadeel-bot/Dlp`, branch `main`. The repo is called Dlp; the
  product is FileGuard. Do not rename either.
- Working copy used that night: `/downloads/fg/nilehope-fileguard-hardened`.
- Push as the owner, never force push:

  ```
  GIT_SSH_COMMAND="ssh -i /downloads/fileguard-deploy-key -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new" \
    git push git@github.com:aymanalaaabdelfadeel-bot/Dlp.git main:main
  ```

- CI is the `Validate FileGuard` workflow (`.github/workflows/ci.yml`), on every push and pull
  request. It is not new and it should not be duplicated: an ubuntu job runs `ruff`, the whole
  `pytest` suite and the console production build; Windows-only jobs run the two PowerShell test
  scripts (`tests/Test-DockerDiscovery.ps1`, `tests/Test-LocalPermissions.ps1`) and parse every `.ps1`;
  the .NET recovery tests run on both OSes; a container job builds and smokes the images. No badge,
  no required check.

## What is finished and verified

- **Every console screen is converted to the design system and Arabic-first**: overview, devices,
  recovery, shared folders, uploads, restore, file activity, access requests, audit trail,
  investigation timeline, share usage, system & database, console accounts, sign-in, settings.
  Latin values (hostnames, paths, addresses, codes) keep their own direction through `<bdi>`; the
  page itself is right-to-left.
- **Settings is translated**, including the sentences it builds itself (save and result notices, the
  WhatsApp provider paragraphs, the after-hours weekday chips, drill results). Translation lives in
  `apps/console/src/ar.ts`: `t("English")` looks the string up there, `t("English", "عربي")` wins
  over the dictionary, and a string with no entry falls back to English so a half-filled dictionary
  never breaks a screen.
- **The audit trail and timeline name their actions in Arabic** (`apps/console/src/auditActions.ts`),
  while the stored code stays the canonical name in the CSV/PDF export and on hover. An action with
  no entry shows the code rather than a guess.
- **Settings carries an index**: a sticky row of chips built from the headings the panels already
  render (`SettingsNav` in `Settings.tsx`).
- **The audit export date fields** are a text field that shows and accepts `30/11/2026` or
  `2026-11-30` and holds an ISO date (`apps/console/src/DateField.tsx`). An unreadable date is
  refused and both download buttons stay shut, because an export whose range was silently emptied
  would widen what the auditor asked for.
- **API refusals read in Arabic**: a refusal that carries a value arrives with a code and its values
  and the console writes the sentence from `refusals.json`; a fixed sentence is looked up in `ar.ts`
  and the server's own words show when there is no entry. 215 of 297 fixed sentences are translated
  in the dictionary, and the value-bearing ones are converted (see below). Proven on screen twice: a
  wrong password and the WhatsApp test button.
- **CI is green** at the head that closed the night. A flaky test was fixed on the way:
  `tests/test_afterhours.py::test_a_night_shift_working_its_own_hours_does_not_alert` saved a shift of
  0 to 23 and called it "always on"; the end hour is exclusive, so it failed whenever the suite ran
  between 23:00 and midnight Cairo time.

## Finished, but only proven on a synthetic set

Everything above was verified by running the console against a seeded SQLite database and reading the
screenshots. Nothing was exercised against a real hospital share, a real Active Directory, a real
Veeam server or a real Windows file server. Two things in particular cannot be proven off Windows:

- `cut_smb_user` actually closing sessions (`Get-SmbSession | Close-SmbSession` in
  `FileControlAgent.ps1`).
- The locked-file restore scenario, which runs only on Windows.

## Deliberately left in English, and why

- **82 fixed API sentences** are payload validation that only a client sending the wrong shape can
  reach: "Send group_map as an object of group DN to role", "events must be an array of at most 200
  objects", "must be text". A person using the console cannot produce them. Translating them would add
  a hundred dictionary entries nobody reads.
- **Codes, paths, hostnames and protocol names** stay Latin on purpose: `device.enroll`, `HOSP-FILE01`,
  `\\SRV01\\Records`, `STARTTLS`, `FC_WHATSAPP_TOKEN`. They are identifiers, and an auditor searches by
  them.

## Refusals that carry a value

**Done, on the owner's word (Dec 7, 2026).** The value-bearing sentences - the `ValueError` f-strings,
the `error=` f-strings and the two "cannot be inside <path>" messages - now name themselves.
`services/management/app/refusals.py` holds `Refusal`, a `ValueError` that carries a stable code and
the values that filled it, and `error_body()`, which is what every console endpoint answers with. A
plain `ValueError` answers exactly as it did before, so the 215 fixed sentences and the 82
payload-validation sentences are untouched.

The Arabic is `apps/console/src/refusals.json`, keyed on the code, and `refusals.ts` builds the
sentence from it. Every value is isolated (`\u2068...\u2069`) so a path, a hostname or a phone number
keeps its own direction; a number the API computed reads in the console's digits. A code with no
entry, or a template missing a value, falls back to the server's English sentence rather than showing
a hole.

Still English on purpose: `telemetry.py` and the `agent_api.py` `event_id` refusal. The caller there is
the agent, not a person, and no console screen shows them. The four "could not be sent: <detail>"
refusals carry a translated frame and leave the provider's own message as it came.

`tests/test_refusals.py` is the contract: every code the API can send has Arabic, no Arabic is dead,
no template asks for a value its refusal does not carry, the English sentence is unchanged, and the
Arabic rendering is checked against the same rule the console applies.

## Open items with no owner yet

- **The legacy Jinja console** (`services/management/app/templates/*.html` and the page routes in
  `routes.py`) still exists behind the API. Through the frontend nginx it is unreachable: nginx
  serves the React app for every path and proxies only `/api/` and `/healthz`, so the sign-in a person
  reaches is the React one. The templates are dead weight and a temptation; deleting them is a
  separate commit, and only after confirming no hospital runbook tells IT to open the backend port
  directly.
- **The Drive zip is stale** since `f64c252`. Refresh with
  `git archive --format=zip --prefix=nilehope-fileguard/ HEAD -o /downloads/fileguard-<sha>.zip` then
  `tools google-drive update --file-id 1HMqmEl-FAN3BI20zQdbXHD3QPmRNVNFT --file-path ... --mime-type application/zip`.
- **Veeam**: the settings panel, the job feed and the verification request exist and are translated;
  the panel still has no document behind it (a job report the hospital can file), which was offered
  and never decided.
- **The real-data GAHAR pack** must be generated from his installed console; the sample packs in
  `/downloads` are design samples, not evidence.
- **The Dlp repo is public.** Changing that is his, in Settings → Danger Zone.

## The screenshot and refusal harness

It lives in `/tmp/fgshot` in the workspace box and it is the reason a claim in this repo can be backed
by pixels. It is not in the repo on purpose: it drives a preview build, not the product.

- `full_set.sh` - starts Flask on 8098 with a seeded SQLite database
  (`PYTHONPATH=/tmp/shim:services/management DATABASE_URL=sqlite:////tmp/fgshot/file.db
  SECRET_KEY=preview-only-secret-key-0123456789abcdef FC_ENV=development
  UPLOAD_APPROVAL_ENABLED=1 UPLOAD_STORAGE_ROOT=/tmp/fgshot/uploads`), signs in through the CSRF flow
  (GET `/api/console/session` for `csrf`, POST `/api/console/login` with `X-CSRF-Token`), starts
  `proxy.py` on 8099 with that session cookie, and shoots pages with
  `google-chrome --headless=new --window-size=1366,900 --screenshot=...`.
- **The proxy must forward the browser's own cookie**, not only the injected one. It did not at first,
  so the sign-in page could never hold a session and every submit failed the CSRF check before it
  reached the password - which looked exactly like a product bug and cost real time to find.
- `cdp.py` is a standard-library Chrome DevTools client (websocket handshake, masked frames) for
  anything that needs typing or clicking, which a screenshot flag cannot do. `refusal_login.py` fills
  the sign-in form through the native value setter plus an `input` event (React ignores a plain
  `value=` assignment) and screenshots the refusal; `refusal_settings.py` scrolls to a Settings panel
  and presses a button.
- Two traps: a `pkill` pattern written in the same bash call as the heredoc that creates a script
  kills that call - write the script in one call and run it in the next. And a relative URL passed to
  `--screenshot` writes a directory listing; always pass the full `http://127.0.0.1:8099/...` URL.

## Working rules that came from the owner

- Arabic-first with Latin values keeping their own direction; no English sentence inside an Arabic
  screen; no clipped or overflowing controls; a control that silently keeps its old value is a bug to
  fix at the cause.
- Any interpolated timestamp, date or number-plus-unit inside an Arabic sentence must be isolated
  (`<bdi dir="ltr">` or the `clock()` format) - and the fix must sweep every such interpolation, not
  the one that was spotted.
- Every new feature is a Settings-page toggle with its own adjustable settings. He edits settings from
  the web console, never by editing worker config files.
- Policy skips (size limit, extension allowlist) are configuration and must never read as faults in
  status or flood the outbox.
- Not approved, do not build: the size/mtime skip optimisation, the USN journal work, Tier-2 MySQL CI,
  agent expiry/disable, agent key rotation, a full-disk run, and the four low security findings.
