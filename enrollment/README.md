# WebDV · Authenticator enrollment pilot

Use a test account first. Issue and import files only on the trusted station.
Use **ordinary Internet email, preferably on a desktop computer**. Never send
either file over HAMNET or radio. The offline page needs no network. Send a ZIP
of the HTML if your mail provider blocks HTML attachments. Do not circumvent
your organization's attachment rules.

## Station

Rebuild the backend by restarting the normal WSL launcher. Set
`RELAY_AUTO_LOGIN=1 RELAY_OVERLAYS=0 RELAY_DIALOG_PROBE=0`. Set
`RELAY_REQUIRE_OTP=1` to block the manual HAMNET session route. The default 0
preserves the manual route. This switch has no effect on separate local access.
Keep remember_browser enabled and keep the station clock synchronized.
The old password submission endpoint is removed. Old entries cannot sign in.
Delete an old entry from the UI or replace it by completing enrollment.

1. Approve the operator as usual. On their approved browser the operator
   reads the 16-character reference in QSO One setup. Verify callsign, reference
   and email destination with the person over an independent trusted channel.
2. Run from the repository root in WSL, substituting their reference and call.

       sudo bash tools/enroll.sh issue 0123456789abcdef CT7AFY

   This writes WebDV-0123456789abcdef.html in the current directory and prints
   its SHA-256. Send only this file via ordinary Internet. Confirm its full
   hash in a separate trusted conversation. A replacement file invalidates
   an earlier pending request. It does not erase the existing active login.
3. On a trusted desktop the operator verifies the HTML before opening it.
   In PowerShell use `Get-FileHash .\WebDV-0123456789abcdef.html -Algorithm SHA256`.
   Confirm the hash with the station. Open locally. Scan the QR once, keep
   the authenticator entry, enter a unique QSO One password, confirm the
   current code and download the encrypted reply. Do not reload partway.
   Only email the .webdv file. Never send the QR, secret, password or code.
4. Have the verified operator read back the 32 hexadecimal characters from
   their offline page independently of email. Supply that exact fingerprint
   as the last argument. Never take it from the incoming email or compute
   it from the untrusted attachment yourself.

       sudo bash tools/enroll.sh import 0123456789abcdef 0123456789abcdef.webdv 0123456789abcdef0123456789abcdef

   This accepts one encrypted reply for the issued browser within 24 hours.
   Never commit files. Remove both files and unneeded copies after import.
5. Refresh the original approved browser, confirm the licence, choose automatic
   login and use a code from the next 30-second interval. Reconnect with a new
   code each time. Five failures block automatic login for five minutes.
   Re-enroll after device loss, password change or a new browser approval.
   Use Delete saved login or revoke browser approval to remove the record.
   A code authorizes one connection. Revocation does not end an active guest.

## Security and operations

The offline tool creates a random 160-bit TOTP seed. RFC 6238, SHA-1, 6 digits,
30 seconds. Compact JWE with RSA-OAEP-256 and A256GCM protects the reply.
The public key is specific to one issue. Encryption alone does not establish
sender identity. Verify both fingerprints independently. QRCode.js is from
davidshimjs/qrcodejs, Git blob 993e88f396640f881b69f98db7a4d17401ef83ca,
with the MIT license included. There are no CDN dependencies.

Keep the Docker login_keys volume private. Losing it requires re-enrollment.
The separate authorizations volume holds encrypted records. Protect backups
of both. Station administrators, the running backend and emulator must be
trusted. Existing Android input automation can expose values locally, including
in process arguments. Sign-in waits for form dismissal, not proof of account
identity. Unexpected screens may interrupt login. The pilot supports only
printable ASCII email and passwords up to 128 characters.

HTTP permits observation and modification of the page, session cookie, OTP,
screen, audio and input. TOTP limits replay but cannot prevent live phishing,
session hijacking or a hostile station. Manual sign-in exposes the password
through remote keyboard or on-screen taps. Requiring OTP blocks the manual
entry route, but cannot stop users entering secrets inside an active Android
session. Never enter a reusable password into the relay page. Verify local
radio rules before deploying. Test only with consent and non-sensitive data.

Verify with `python3 -m unittest` and `node --test tests/*.cjs` (Node 20+
needed for the browser cryptography test). Test manual/OTP-only modes,
restarts, codes already used, denied access, and a failed Android login locally.

## Enrollment email

Set the address in your local station.toml, outside the public contact section.
For example, append the following table once, using your own Internet address.

```toml
[enrollment]
email = "operator@example.org"
```

Restart the backend after changes. Approved browsers that need enrollment get
the email address and a draft with their reference. New offline HTML files
also contain the return address. The station never sends the email for them.
