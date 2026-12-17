"use strict";

window.stationAccess = function (connect) {
  const get = (id) => document.getElementById(id);
  const main = get("connect"), forget = get("forget-browser");
  const input = get("callsign"), intro = get("intro"), panel = get("contacts");
  let status, timer, code, working = false;

  function add(tag, text, parent = panel) {
    const node = document.createElement(tag);
    node.textContent = text;
    parent.append(node);
    return node;
  }

  function copyButton(label, text) {
    const button = add("button", label);
    button.onclick = () => {
      // Plain HTTP may lack navigator.clipboard. Leave selectable text on failure.
      const area = add("textarea", text);
      area.readOnly = true;
      area.select();
      try {
        if (document.execCommand("copy")) {
          area.remove();
          button.textContent = "Copied";
          setTimeout(() => { button.textContent = label; }, 1800);
        } else button.hidden = true;
      } catch {
        button.hidden = true;
      }
    };
  }

  function contacts({ station, contact, callsign, code, expires, automatic_alerts }) {
    panel.replaceChildren();
    add("strong", code);
    if (automatic_alerts) {
      add("p", "Relay automatically requests approval from " + station.operator +
        " via Winlink. No email is needed from you.");
      add("p", "For faster review, share your callsign and code by VoIP, RF or EchoLink.");
    } else {
      add("p", "Contact " + station.operator + " with your callsign and this code.");
    }
    add("p", "Valid until " + new Date(expires * 1000).toLocaleString() +
      ". You can close this page and return in the same browser.");
    const phone = contact.hamnet_voip;
    if (phone && (phone.voice || phone.text)) {
      const action = phone.voice && phone.text ? "Call or text" : phone.voice ? "Call" : "Text";
      add("h2", action + " via HAMNET VoIP");
      add("span", phone.extension);
      copyButton("Copy extension", phone.extension);
    }
    for (const rf of contact.rf || []) {
      add("h2", "RF · " + rf.name + " · " + rf.callsign);
      add("p", [rf.frequency, rf.mode, rf.offset, rf.ctcss && "CTCSS " + rf.ctcss].filter(Boolean).join(" · "));
    }
    if (contact.echolink?.callsign)
      add("h2", "EchoLink · " + contact.echolink.callsign);
    const subject = "//WL2K HAMNET Relay - Access Request";
    const message = "Hello " + station.operator + ", this is " + callsign +
      ". Please approve my browser for " + station.name + ". Request code " + code + ". 73";
    copyButton("Copy request message", message);
    const mail = contact.winlink;
    let target = panel;
    if (automatic_alerts && mail?.address) {
      target = add("details", "");
      add("summary", "Send a Winlink follow-up", target);
    }
    if (mail?.address) {
      add("h2", "Winlink" + (mail.hf ? " · HF" : "") + (mail.hamnet ? " · HAMNET" : ""), target);
      const link = add("a", mail.address, target);
      link.href = "mailto:" + mail.address + "?subject=" + encodeURIComponent(subject) +
        "&body=" + encodeURIComponent(message);
      add("p", "The address opens your default mail app. For Winlink Express, copy the message and send it from there.", target);
    }
    if (mail?.hamnet && mail.show_instructions) {
      const details = add("details", "", target);
      add("summary", "Winlink Express over HAMNET", details);
      add("p", "Create a Winlink message to " + mail.address + ". Paste your request, post it to the Outbox and select Telnet Post Office → Open Session → Add server.", details);
      for (const gateway of mail.gateways || [])
        add("div", gateway.callsign + " · " + gateway.host + ":" + gateway.port, details);
      add("p", "Choose a reachable server and start the session to exchange mail.", details);
    }
  }

  function render(data) {
    const previous = status;
    status = data.status;
    const pending = status === "pending", fresh = status === "new";
    const station = data.station;
    get("station-name").hidden = false;
    get("station-name").textContent = [station.name, station.location, station.municipality, station.country].filter(Boolean).join(" · ");
    get("call-label").hidden = !fresh;
    main.hidden = pending;
    main.firstChild.textContent = fresh ? "Request access " : "Connect ";
    forget.hidden = fresh;
    forget.textContent = pending ? "Cancel request" : "Forget this browser";
    panel.hidden = !pending;
    document.body.classList.toggle("requesting", pending);
    if (pending) {
      intro.textContent = "Waiting for approval · " + data.callsign;
      if (code !== data.code) contacts(data);
      timer = setTimeout(() => update(), document.hidden ? 60000 : 10000);
    } else {
      intro.textContent = fresh ? "Request approval from the station operator." :
        "Approved · " + data.callsign + (data.expires ? " until " + new Date(data.expires * 1000).toLocaleDateString() : "");
      if (fresh && previous === "pending")
        intro.textContent = "Request closed. You can request access again.";
      if (fresh && previous === "approved")
        intro.textContent = "This browser needs a new approval.";
      panel.replaceChildren();
    }
    code = data.code;
  }

  async function update(action) {
    if (working) return;
    working = true;
    clearTimeout(timer);
    main.disabled = forget.disabled = true;
    try {
      if (action === "request" || action === "forget") {
        const response = await fetch("/access/" + action, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ callsign: input.value }),
        });
        if (!response.ok) {
          intro.textContent = (await response.json()).error || "Request failed. Reload and retry.";
          return;
        }
      }
      const response = await fetch("/access", { cache: "no-store" });
      if (!response.ok) throw Error();
      const data = await response.json();
      if (!data.enabled) {
        main.onclick = connect;
        intro.textContent = "The station owner must approve each session.";
        return;
      }
      render(data);
      if (action === "request" && status === "new")
        intro.textContent = "Allow cookies for this station and try again.";
      if (action === "connect" && status === "approved") connect();
    } catch {
      intro.textContent = "Cannot check access. Retrying…";
      timer = setTimeout(() => update(), 10000);
    } finally {
      working = false;
      main.disabled = forget.disabled = false;
    }
  }
  input.onkeydown = (event) => {
    if (event.key === "Enter") main.click();
  };
  main.onclick = () => update(status === "new" ? "request" : "connect");
  forget.onclick = () => update("forget");
  window.refreshAccess = () => update();
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && !get("idle").hidden) update();
  });
  intro.textContent = "Checking access…";
  update();
};
