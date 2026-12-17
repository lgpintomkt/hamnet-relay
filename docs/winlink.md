# Winlink notification delivery through HAMNET

Relay submits pending access requests to a Winlink RMS Telnet Post Office. It uses Winlink B2F on TCP 8772 and a native callsign recipient. The operator does not have to send a message. The website keeps the approval code, HAMNET VoIP, RF and EchoLink contacts. The owner still verifies and approves each new browser.

## Tactical sender for station alerts

Register a [Winlink tactical address](https://winlink.org/content/tactical_addresses)
under your callsign in Winlink Express, protect it with a password and confirm
it is active. Use only a name you control. The following example submits
through CR7CKE and addresses mail from WEBDV-CR7CKE to CR7CKE.

```toml
[notifications]
enabled = true
mycall = "CR7CKE"
tactical_from = "WEBDV-CR7CKE"
recipient = "CR7CKE@winlink.org"
route = "cms"
```

Save the tactical password with `sudo bash wsl.sh mail-tactical-login WEBDV-CR7CKE`.
This leaves the primary login from `mail-login` unchanged. The tactical password
is stored separately outside the checkout. Pat opens its send-only session
with the primary callsign and includes the tactical address as an auxiliary.
The public contact stays unchanged. If recipient is omitted the public
Winlink contact is used. Without tactical_from the primary login is the sender.

Restart Relay and run `sudo bash wsl.sh mail-test`. Confirm the actual From
address and receipt in the personal mailbox. CMS acceptance alone does not
confirm delivery. Winlink [blocks self-delivery](https://winlink.org/content/how_send_message_yourself).
When the message sender and recipient are identical, real alerts are paused
and tests use the TEST echo service. Never use TEST for approval notices.

## Delivery options

Set route in [notifications]. All three options use TCP 8772. No SMTP server or domain is needed. The isolated sender asks the WSL manager to make the connection.

| Route | Behavior |
| --- | --- |
| hamnet | Only the listed gateways through WebDV WireProxy. |
| hamnet-first | Try those gateways first. On connection or transfer failure, try cms.winlink.org over the station Internet connection. |
| cms | Default in the new example. Connect directly to cms.winlink.org. Skip the SOCKS listener setup. |

A secure login failure stops that attempt. Set the sender's Winlink password locally with `sudo bash wsl.sh mail-login` before using CMS. Do not put credentials in the TOML file.

## Upgrade in WSL

1. Stop the old manager with Ctrl+C and run `sudo bash wsl.sh stop` before updating. This also stops the previous optional Postfix service if installed. Its old mail volume is not mounted or migrated. Never restart that service to retry alerts. Do not remove the authorization volume.
2. Keep the existing WebDV WireProxy HTTP server tunnel. Add this section to **~/webdv.conf** in the station's Ubuntu WSL distribution. Keep the existing peer, keys and AllowedIPs unchanged. Use a separate listener from the HOIP bridge.

   ```ini
   [Socks5]
   BindAddress = 127.0.0.1:11080
   ```

   Restart only WebDV WireProxy. Keep this terminal open.

   ```bash
   wireproxy -n -c ~/webdv.conf && wireproxy -c ~/webdv.conf -i 127.0.0.1:9080
   ```

3. In the updated repository, keep your existing station.toml. On a first installation use `cp -n station.toml.example station.toml`. Verify contact.winlink.address is the intended mailbox and review every [[contact.winlink.gateways]] entry. Set the sender in [notifications] to an authorized Winlink identity. The WebDV hostname and the station name do not establish this identity. Confirm the gateway accepts the sender and permits delivery to the intended mailbox, particularly for self-addressed mail. Replace any previous notifications section. Never put passwords or WireGuard keys in station.toml.

   ```toml
   [notifications]
   enabled = true
   mycall = "YOURCALL"
   route = "hamnet-first"
   ```

   Use a real authorized sender in place of YOURCALL. Add `[contact.echolink]` with `callsign = "CQ0USE"` if absent. For hamnet or hamnet-first, append the tables in docs/gateways.toml once if missing. The gateway list uses these endpoints in order.

   | Gateway | IPv4 address | TCP |
   | --- | --- | --- |
   | DB0BT | 44.149.130.136 | 8772 |
   | DM0CR | 44.149.130.40 | 8772 |
   | DM0BT | 44.149.130.164 | 8772 |
   | DB0EDQ | 44.149.177.226 | 8772 |

   The supplied DB0ZAV address 44.225.81.188 is outside the configured HAMNET route and is rejected. Do not expand AllowedIPs. Contact the gateway operator for a current routed address.

4. No account password is needed for an unchallenged exchange. If a Winlink secure-login challenge is required, use `sudo bash wsl.sh mail-login` on the station. It reads a hidden password into /etc/hamnet-relay/winlink/password outside the checkout. An empty value removes it. Only a challenge response is sent for secure login. The generic Telnet service string is separate. Use only trusted gateways, as this transport does not authenticate the gateway cryptographically.
5. Start the manager from the updated checkout. The image builds Pat v0.17.0 and checks offline message composition. Pat runs with --send-only through a container-local connection to the station gateway. Each attempt uses a temporary mailbox and config in memory. Winlink Express can still collect your incoming mail.

   ```bash
   sudo bash wsl.sh hamnet 44.148.209.191 cr7cke-2.wg.hamnet.cloud
   ```

6. From a separate WSL terminal, send a single real test to the configured mailbox and review logs.

   ```bash
   sudo bash wsl.sh mail-test
   sudo bash wsl.sh mail-logs
   ```

   Check your mailbox through the intended Winlink client. An accepted message indicates a gateway acknowledgment only. An already known or rejected MID is not proof of receipt. Check the recipient, account, gateway policy, and logs. A missing gateway socket means the manager is not running with alerts enabled. If all gateways fail, check the dedicated SOCKS listener, tunnel and reachability. No outbound TCP 25 or inbound mail ports are required.

## Operation

The service reads the pending list from the approval volume read-only every ten seconds. Enabling alerts includes existing pending requests. It groups up to 16 entries, waits at least three minutes between successful batches, and retries failures with backoff. Each unchanged batch retains one message ID across gateway attempts. Changed batches can result in repeated notices after an interrupted transfer. An alert already in transit can outlive a request. No cookies or approval links are mailed. Inbound mail is deferred. Replies never grant access.

Check the live pending list, confirm the callsign independently, and replace the example code including leading zeros.

```bash
sudo bash wsl.sh pending
sudo bash wsl.sh approve 01234567
```

To disable, stop the manager, run `sudo bash wsl.sh stop`, set enabled to false, then start again. If using the experimental voice helper, use its updated local web files for the new contact display.
