# Security and privacy

Only allow trusted operators. Relay checks browser origins and limits concurrent access. Enforce authentication at the HTTPS gateway and restrict network access to authorized tunnel peers. A connected client controls the entire Android guest. Keep Relay, Cuttlefish, ADB and Docker management interfaces private.

Every accepted connection depends on the host manager creating a disposable container from a trusted clean image. The manager has Docker privileges. Keep its code, configuration and socket protected. The backend has no Docker socket. Guest containers share the backend network namespace and have NET_ADMIN. Use a dedicated machine. Verify the image and run the [live isolation checks](docs/station.md) before deployment.

Removal discards local guest changes. It does not revoke server-side sessions, securely erase underlying storage, rotate identifiers baked into the image or clear browser data. Sign out of QSO One when possible. A lost connection can stay active until heartbeat expiry. If Docker or the manager fails, isolate the station and confirm cleanup before resuming service.

Use a separate Android guest for experiments. Avoid personal accounts on the same guest. Microphone access in the PWA is opt-in. WebRTC media flows directly between the browser and the guest, independently of the HTTP reverse proxy.

Please keep credentials, WireGuard profiles, raw signaling data, guest screenshots and private station information out of public issues. Report sensitive problems privately to the repository owner.

The optional [HAMNET HTTP test profile](docs/hamnet-http.md) uses a separate loopback listener on 18080. Never forward the normal localhost listener to the tunnel. The WSL profile remembers locally approved browsers for 30 days by default. A copied cookie allows impersonation until expiry or revocation. Verify callsigns independently and revoke lost browsers. This limits unattended access but plain HTTP still allows interception and tampering. Keep tests supervised and free of credentials. Do not use this profile for unattended public operation.
