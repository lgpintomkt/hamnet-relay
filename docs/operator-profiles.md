# Experimental QSO One profiles

Test only with your own disposable account, on a private device and trusted,
authenticated tunnel covering every HTTP and WebSocket hop. Relay's HAMNET
client still uses HTTP. This patch adds no TLS. Leave RELAY_PROFILES=0 for
other users until guest compatibility and isolation have been verified.

## Privacy and storage

With remember_browser=true an approved browser sees Save login info. It starts
unchecked on each connection. Check it to restore an existing profile and save
changes on Disconnect. Unchecked sessions do neither. Closing the tab before
Disconnect skips saving. Keep the tab open for confirmation. Delete saved login
and settings removes the backup. Forget this browser also removes approval.

One compressed AES-256-GCM encrypted app backup per approval is stored in the
access database. The key derives from the random approval cookie. The database
stores its digest, not the cookie. The station can see plaintext during use.
Anyone with your browser or cookie can use the profile. Reapproval or the same
callsign on another device cannot recover it. Revocation and expiry cleanup
on registry access delete the associated row. Database backups may retain
encrypted copies. Disabling the feature does not erase existing data. Delete
before disabling or revoke approval. Limit 25 MiB per backup before compression.

## Compatibility and rollout

Android LocalTransport normally keeps its archive inside private storage.
The guest must permit the existing ADB process to read and write that test
archive. This is an implementation detail, not a portable Android API.
A successful reinstall in the same guest does not prove compatibility. A
preflight checks access before sign-in. If blocked, leave SELinux and device
protections intact and connect unchecked. Even a successful transfer may omit
credentials, preferences or Android keys. No container copies are saved.

1. Merge the performance branch, apply the patch, run python3 -m unittest
   and node --test tests/*.cjs. Android and browser APIs are simulated.
2. Stop the manager and stack as usual during maintenance. Restart with
   your actual address and optional hostname. This rebuilds services.

       sudo RELAY_PROFILES=1 RELAY_NOTIFICATIONS=1 RELAY_PREWARM=1 RELAY_DISPLAY=turbo RELAY_FAST_UI=1 bash wsl.sh hamnet YOUR_IP YOUR_HOSTNAME

3. Check Save login info and connect. If blocked, record only the error.
   Never send cookies, credentials or backup data. Otherwise sign in, set
   a test preference, disconnect radio networks and press Relay Disconnect
   without signing out of QSO One.
4. Confirm the guest ID changes with docker ps. A second approved browser
   with the same callsign must have no saved profile. Verify an unchecked
   session in the first browser starts clean. Disconnect without saving.
5. Check Save login info again in the first browser. Verify login, settings,
   PTT, deletion and revocation. Roll back with RELAY_PROFILES=0.

RELAY_NOTIFICATIONS=1 separately grants Android notification permission
for remote sessions. Both flags default off. Relay never accepts QSO One's
own reduced-protection credential-backup prompt.
