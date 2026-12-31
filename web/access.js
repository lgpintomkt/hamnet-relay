"use strict";

window.stationAccess = function (connect) {
  const get = (id) => document.getElementById(id);
  const main = get("connect"), forget = get("forget-browser");
  const input = get("callsign"), intro = get("intro"), panel = get("contacts");
  let status, timer, code, working = false;
  const licensed = get("licensed"), privacy = get("include-diag");
  const auto = get("auto-use"), otp = get("qso-otp");
  let required = false;
  let saved = false;
  function resetLogin() {
    auto.checked = false;
    otp.value = "";
  }
  if (auto) auto.onchange = syncSetup;
  function syncSetup() {
    privacy.disabled = !licensed.checked;
    if (privacy.disabled) privacy.checked = false;
    if (auto) {
      auto.disabled = !licensed.checked || !saved || get("auto-box").hidden;
      if (auto.disabled || !auto.checked) resetLogin();
      get("auto-fields").hidden = !auto.checked || !saved;
      get("manual-warning").hidden = required || !!(auto.checked && saved) || status !== "approved";
    }
    get("setup-hint").textContent = !licensed.checked
      ? "Confirm your licence above to enable the diagnostics option."
      : privacy.checked ? "QSO One will include your callsign and account in diagnostics."
      : "QSO One will leave your callsign and account out of diagnostics.";
  }
  if (licensed && privacy) {
    licensed.onchange = privacy.onchange = syncSetup;
    licensed.checked = privacy.checked = false;
    syncSetup();
  }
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
      add("p", "Relay queues this request for " + station.operator +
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
    const message = "Hello " + station.operator + ", this is " + callsign +
      ". Please approve my browser for " + station.name + ". Request code " + code + ". 73";
    copyButton("Copy request message", message);
    if (!automatic_alerts && contact.winlink?.address)
      add("p", "Winlink · " + contact.winlink.address);
  }

  function showEnrollment(data) {
    const active = data.status === "approved" && data.autoLogin && !data.hasLogin;
    get("enroll-help").hidden = !active;
    get("auto-choice").hidden = !data.hasLogin;
    get("legacy-note").hidden = !data.legacyLogin;
    const link = get("enroll-mail"), area = get("enroll-text");
    const ref = active ? data.browserRef : "";
    const email = active ? data.enrollmentEmail : "";
    get("browser-ref").textContent = active ? data.callsign + " · " + ref : "";
    get("enroll-contact").textContent = active ? email || "your station operator" : "";
    const subject = "WebDV enrollment request – " + data.callsign;
    const message = active ? [
      "Hello " + (data.station.operator || "WebDV team") + ",", "",
      "Please send me the offline WebDV enrollment file for " + data.station.name + ".",
      "Callsign: " + data.callsign, "Browser reference: " + ref, "",
      "73,", data.callsign
    ].join("\r\n") : "";
    area.value = message;
    link.hidden = !email;
    if (email) link.href = "mailto:" + email + "?subject=" + encodeURIComponent(subject) +
      "&body=" + encodeURIComponent(message);
    else link.removeAttribute?.("href");
    get("copy-status").textContent = "";
    get("copy-enroll").onclick = async () => {
      area.select();
      let copied = false;
      try {
        if (window.isSecureContext && navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(area.value);
          copied = true;
        } else copied = document.execCommand("copy");
      } catch { /* The selected message is still available for manual copying. */ }
      get("copy-status").textContent = copied ? "Message copied." : "Use your device’s Copy command on the selected text.";
    };
  }

  function render(data) {
    const phone = data.telephone;
    const phonePanel = get("telephone");
    if (phonePanel) {
      phonePanel.hidden = !phone;
      if (phone) {
        get("phone-number").textContent = phone.number;
        get("phone-id").textContent = phone.id;
        get("phone-info").textContent = !data.hasLogin
          ? "Complete authenticator enrollment below first."
          : phone.linked
            ? "Call with a fresh authenticator code. From another network, enter your ID followed by # first."
            : "Link this browser’s enrollment to use its authenticator for telephone access.";
        const button = get("phone-action");
        button.hidden = !data.hasLogin;
        button.textContent = phone.linked ? "Disable telephone access" : "Enable telephone access";
        button.onclick = () => update(phone.linked ? "unlink-phone" : "link-phone");
      }
    }
    const previous = status;
    const box = get("save-login");
    if (box) {
      get("profiles").hidden = !data.profiles;
      if (!data.profiles || previous !== "approved") box.checked = false;
      get("delete-profile").hidden = !data.saved;
      get("profile-state").textContent = data.saved ? "Saved profile available on this browser" : "";
    }
    status = data.status;
    const pending = status === "pending", fresh = status === "new";
    const station = data.station;
    get("station-name").hidden = false;
    get("station-name").textContent = [station.name, station.location, station.municipality, station.country].filter(Boolean).join(" · ");
    get("call-label").hidden = !fresh;
    main.hidden = pending;
    const setup = get("setup-options");
    if (setup) {
      setup.hidden = status !== "approved";
      if (auto) {
        required = !!data.requireOtp;
        get("auto-box").hidden = !data.autoLogin || setup.hidden;
        showEnrollment(data);
        if (saved !== !!data.hasLogin || previous !== "approved") resetLogin();
        saved = !!data.hasLogin;

        get("remove-login").hidden = !saved && !data.legacyLogin;
        get("remove-login").textContent = saved ? "Delete saved login" : "Delete old HTTP login";
        syncSetup();
      }
      if (setup.hidden || previous !== "approved") {
        licensed.checked = privacy.checked = false;
        syncSetup();
      }
    }
    const mic = get("join-mic");
    if (mic) mic.hidden = status !== "approved" || !window.canShareMic?.();
    main.firstChild.textContent = fresh ? "Request access " : "Connect ";
    if (required && !pending && !fresh) main.firstChild.textContent = "Connect with authenticator ";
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
    // Keep the browser gesture for audio while rechecking access.
    const requested = action === "connect" && !!auto?.checked;
    let mic;
    clearTimeout(timer);
    main.disabled = forget.disabled = true;
    try {
      if (action === "connect" && status === "approved" &&
          get("share-mic")?.checked && window.canShareMic?.())
        mic = window.prepareMic();
      if (["request", "forget", "delete-profile", "remove-login", "link-phone", "unlink-phone"].includes(action)) {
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
        get("setup-options").hidden = false;
        get("join-mic").hidden = !window.canShareMic?.();
        syncSetup();
        main.firstChild.textContent = "Connect ";
        main.onclick = () => connect(licensed.checked && get("share-mic").checked &&
          window.canShareMic?.() ? window.prepareMic() : null);
        intro.textContent = "QSO One is ready. Confirm your licence to connect.";
        return;
      }
      render(data);
      if (action === "request" && status === "new")
        intro.textContent = "Allow cookies for this station and try again.";
      if (action === "connect" && status === "approved") {
        const box = get("save-login");
        const useProfile = !!(data.profiles && box?.checked);
        if (box) box.checked = false;
        const useOtp = data.autoLogin && saved && auto?.checked && !auto.disabled;
        if (requested && !useOtp) {
          intro.textContent = "Auto login is no longer available. Review your enrollment.";
          return;
        }
        if (required && !useOtp) {
          intro.textContent = "This station requires automatic login. Confirm your licence and select automatic login.";
          return;
        }
        if (useOtp && !/^[0-9]{6}$/.test(otp.value)) {
          intro.textContent = "Enter the six-digit WebDV authenticator code.";
          otp.focus();
          return;
        }
        if (useOtp) connect(mic, false, otp.value);
        else connect(mic, useProfile);
        mic = null;
      }
    } catch {
      intro.textContent = "Cannot check access. Retrying…";
      timer = setTimeout(() => update(), 10000);
    } finally {
      mic?.cancel();
      working = false;
      main.disabled = forget.disabled = false;
    }
  }
  input.onkeydown = (event) => {
    if (event.key === "Enter") main.click();
  };
  main.onclick = () => update(status === "new" ? "request" : "connect");
  if (get("save-login")) get("save-login").checked = false;
  if (get("delete-profile")) get("delete-profile").onclick = () => {
    if (confirm("Delete this browser’s QSO One backup from the station?")) update("delete-profile");
  };
  if (get("remove-login")) get("remove-login").onclick = () => {
    if (confirm("Delete the QSO One login saved for this browser?")) update("remove-login");
  };
  forget.onclick = () => {
    if (saved && !confirm("Forget this browser and delete its saved QSO One login?")) return;
    if (get("delete-profile")?.hidden === false &&
        !confirm("Forget this browser and delete its saved QSO One backup?")) return;
    return update("forget");
  };
  window.refreshAccess = () => update();
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && !get("idle").hidden) update();
  });
  intro.textContent = "Checking access…";
  update();
};
