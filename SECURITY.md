# Security and privacy

This initial release is intended for one trusted operator. Keep Relay, Cuttlefish, ADB and Docker management interfaces private. A browser origin check and a busy flag do not authenticate users. A connected client controls the Android guest. Disconnecting leaves its apps, files and account sessions in place.

Use a separate Android guest for experiments. Avoid personal accounts on the same guest. Microphone access in the PWA is opt-in. WebRTC media flows directly between the browser and the guest, independently of the HTTP reverse proxy.

Please keep credentials, WireGuard profiles, raw signaling data, guest screenshots and private station information out of public issues. Report sensitive problems privately to the repository owner.
