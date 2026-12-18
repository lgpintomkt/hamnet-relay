# Shorter waits between Relay sessions

Set RELAY_PREWARM=1 on the host manager to boot one clean, disposable Android
guest while the station is idle. The default is off. The manager runs one
lease at a time and consumes the standby before handing it to the backend.
No used guest is recycled. The next guest is created after cleanup.

## WSL test

Use a maintenance window. Stop the previous manager via Ctrl+C in its terminal,
then use the usual shutdown command, sudo bash wsl.sh stop. Starting the stack
recreates services. Keep the existing address, optional hostname, display profile
and any other environment options. For example, with the turbo profile installed:

```bash
sudo RELAY_PREWARM=1 RELAY_DISPLAY=turbo RELAY_FAST_UI=1 bash wsl.sh hamnet YOUR_IP YOUR_HOSTNAME
```

The manager runs on the host. No new Android image or GPU configuration is needed.
Wait for "Android standby ready" in the manager terminal before the first test.
An idle container named hamnet-relay-disposable is expected. It consumes memory,
power and CPU even without a connected operator. Check docker stats while idle.

1. Compare the time from approved connection to usable QSO One screen with
   prewarming disabled and enabled. Keep the display profile the same.
2. Check for "Guest handoff (standby)" after connection. Its timer covers
   the manager request and checks only. App startup, onboarding, media setup
   and the first frame still follow. The standby never signs in for the user.
3. Disconnect and verify the container ID changes. Connect after the next
   standby becomes ready. Confirm the login screen is clean, with no previous
   operator state. Test loss of the operator connection as well.
4. Reconnecting immediately can show "booting" while the new guest finishes
   starting. A failed standby falls back to on-demand boot. Idle launch
   failures have a 60-second retry delay. A cold launch is logged as "cold".

For rollback, stop the manager and stack as above, then repeat the launch
with RELAY_PREWARM=0. Keep prewarming disabled for any existing diagnostics
that assume there will be no container between sessions.
