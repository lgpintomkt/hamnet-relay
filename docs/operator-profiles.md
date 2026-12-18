# Private Android disks on WSL (experimental)

Use a separate test station or maintenance window. Keep this disabled for
other operators until you have tested your exact Android image, radio setup,
browser approval and network. Requires Python 3.11+ on the host. Use the same
manager and backend revision. No change to your installed APK or clean image
is required. Do not rebuild the Android image between tests.

## Start

1. Stop the previous manager via Ctrl+C, then run sudo bash wsl.sh stop.
   Keep the same checkout and station configuration. Confirm sufficient real
   free space on the Windows drive as well as in WSL.
2. Check that the existing image contains the tools used for private sessions.
   This command starts only a short offline shell. It does not boot Android.

       sudo docker run --rm --pull=never --network none --entrypoint /bin/bash hamnet-relay-clean:wsl -ec 'test -x /relay-base/bin/launch_cvd && test -x /relay-base/bin/stop_cvd && tar --version | grep -q GNU && command -v gzip && echo "Tools present"'

3. With remember_browser=true, launch using your usual address and optional
   hostname. The new flag replaces RELAY_PROFILES. The normal start script
   rebuilds the backend. Use a protected, authenticated tunnel end to end.
   The HAMNET client still uses HTTP and WS and this patch does not add TLS.

       sudo RELAY_OVERLAYS=1 RELAY_NOTIFICATIONS=1 RELAY_PREWARM=1 RELAY_DISPLAY=turbo RELAY_FAST_UI=1 bash wsl.sh hamnet YOUR_IP YOUR_HOSTNAME

4. Use only your own approved test browser. Reload the PWA, closing older tabs.
   Check Save login info. This discards the clean standby and boots a separate
   private guest. The first boot installs the APK. Start with a harmless
   preference before using an account. Disconnect radio networks, press
   Disconnect in Relay, and keep the tab open until saving completes.
5. The manager prints the private boot time and compressed disk size. Verify
   the container ID changes with docker ps. Reconnect checked from the same
   browser. Confirm the local preference survived. After this succeeds, try a
   test login and check that authentication and audio survive another cycle.
   QSO One can still expire or reject its own sessions.
6. Confirm a second approved browser with the same callsign sees no profile.
   Check the first browser with saving unchecked. Both must start clean.
   Test cancellation, deletion, reboot and revocation before wider use.
   For rollback stop the manager and stack and relaunch with RELAY_OVERLAYS=0.

## Scope and safeguards

The default remains unchecked each time. Unchecked sessions do not load or
update saved disks and still use normal pre-warming. Private sessions use
launch_cvd with a fixed HOME, unchanged flags and copy-on-write disks.
A clean standby never becomes a private guest. A private guest is never
reused as a standby. Standard Android LocalTransport is no longer involved.

On explicit Disconnect the manager stops QSO One, writes a random test marker,
syncs Android, stops Cuttlefish, and streams a sparse gzip tar of the dedicated
Cuttlefish home. This includes writable Android disk state, settings, app data,
messages, secrets and VM support files. It is not limited to QSO One. No Docker
image, RAM dump or full container is saved. Extraction runs inside a new guest
container only. The guest remains plaintext during use. stop_cvd is not a
guarantee of filesystem consistency. The marker detects resets, not corruption
of individual files or expiry of a login.

The backend encrypts each chunk using AES-GCM with an independent per-save
key derived from the approved browser cookie. Only authenticated chunks are
sent for extraction. A small encrypted manifest selects the active generation
after the entire stream succeeds. A cancelled save before commit leaves the
old generation in place. If the tab closes after pressing Disconnect, reconnect
to verify the outcome. A changed image, APK, launch configuration or missing
marker blocks the session. Do not delete the old profile to troubleshoot.
Legacy LocalTransport archives cannot be imported automatically.

The station owner, anyone controlling the browser, or someone holding its
cookie could access the profile. Never use a shared browser. Losing the cookie
prevents recovery. Delete saved login and settings removes the profile while
keeping approval. Forget this browser, revocation and expiry cleanup remove
associated rows. Disabling overlays does not erase existing data. Database
backups can retain encrypted copies.

Limit 1 GiB compressed per generation. A replacement needs space for both
generations plus SQLite overhead. Incomplete generations are pruned on the
next private launch or revocation. Deleted SQLite pages can be reused but the
file and WSL virtual disk may not shrink automatically. The guest disk free
space check cannot predict Windows host exhaustion. Monitor both.

Run python3 -m unittest and node --test tests/*.cjs. Tests use synthetic disk
data and simulated guest operations. The tool check cannot establish whether
your host image supports launching Cuttlefish directly, device registration,
preserving overlays or resuming WebRTC. Capture manager errors if these fail.
Never share the archive, access database, cookies or credentials.
