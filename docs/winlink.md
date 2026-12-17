# Automatic Winlink alerts

The optional alerts container runs its own send-only Postfix instance. It delivers to the Winlink Internet mail exchangers through the station's regular Internet connection. The WebDV connection stays on HAMNET HTTP. The alerts service publishes no ports and the Postfix SMTP network listener is removed. No mailbox, incoming MX record, Dovecot, WireProxy forwarding or Winlink password is required.

## Before enabling

Use a publicly resolvable fully qualified mail hostname and a sender address on a domain you are authorized to send from. Ask the owner of the station's Internet connection whether outgoing SMTP on TCP 25 is available. The destination sees the Internet egress IP. A name pointing only at the HAMNET WireGuard address does not establish that IP's identity. Check matching public forward and reverse DNS and a suitable SPF policy with your provider. This container does not set up DNS, DKIM or a third-party relay. Even valid messages may be filtered. If direct delivery is unavailable, leave automatic alerts off and continue using contact options.

Stop the existing manager with Ctrl+C, run `sudo bash wsl.sh stop` and edit the existing `station.toml`. Verify `address` under `[contact.winlink]` is your own Winlink mailbox. The example uses CR7CKE@winlink.org. Keep the existing RF and VoIP settings. Add the following sections once or edit them in place. Replace both example.org values before enabling.

```toml
[contact.echolink]
callsign = "CQ0USE"

[notifications]
enabled = true
hostname = "mail.example.org"
sender = "relay@example.org"
```

Start the usual station in WSL. Run the other commands from another WSL terminal in the same checkout.

```bash
sudo bash wsl.sh hamnet 44.148.209.191 cr7cke-2.wg.hamnet.cloud
```

```bash
sudo bash wsl.sh mail-test
sudo bash wsl.sh mail-logs
sudo bash wsl.sh mail-queue
```

The test submits one real message to the configured mailbox. A local queue ID only confirms submission. Check the latest log entries for the recipient and delivery status. A deferred message will retry, a bounced message was rejected and a sent status means the next server accepted it. Retrieve the test in Winlink before depending on alerts. An empty queue alone proves nothing about delivery. If connection attempts time out, check outbound TCP 25 and DNS from Docker. Do not open incoming firewall ports. Delivery uses opportunistic STARTTLS. Avoid putting secrets in messages.

## Normal use

The worker reads pending approvals every ten seconds from the read-only approval volume. Enabling this feature also includes existing unexpired pending requests. Each alert includes a self-reported callsign, request code and UTC expiry. No cookies or approval links are mailed. The recipient is fixed by the station. The subject includes //WL2K for the [Winlink acceptlist](https://winlink.org/content/how_manage_your_acceptlist_account_spam_control).

Up to 16 new requests are grouped per message, with at least three minutes between messages. Failed local submissions are retried. Postfix retries queued mail for up to four hours. A crash between submission and recording the queue result can create a duplicate. Normal stops retain the queue and notification history. Once queued, an alert may outlive its request. Check the live list and verify the operator independently before approval.

```bash
sudo bash wsl.sh pending
sudo bash wsl.sh approve 01234567
```

Replace the example code, preserving any leading zeros. Replies never approve requests. When mail is delayed operators can call or text on HAMNET VoIP, call on the listed RF repeater or use the separate EchoLink contact. Connectivity between repeaters is not assumed.

Disable alerts by stopping the station with `sudo bash wsl.sh stop`, setting `enabled = false` under notifications and restarting. Existing unsent queue entries can resume if you enable the service again. The operator helper from the voice patch has its own local web files. Refresh those files from this updated checkout for the new contact display.

## Winlink client gateways

Port 8772 is for Winlink client sessions, separate from SMTP delivery. The optional DB0ZAV listing (44.225.81.188 port 8772) is unverified and outside the station's 44.128.0.0/10 WireGuard route. Check the current address with its operator before connecting or adding it to the public contact list. Do not extend the VPN route based on that listing.
