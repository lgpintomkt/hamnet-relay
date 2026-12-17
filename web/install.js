"use strict";

(() => {
  const buttons = document.querySelectorAll(".install");
  const byId = (id) => document.getElementById(id);
  const dialog = byId("add-app");
  const standalone = window.matchMedia("(display-mode: standalone)");
  let installed = false, promptEvent, download;

  function update() {
    for (const button of buttons) {
      button.hidden = installed || standalone.matches || navigator.standalone === true;
    }
  }

  function showOptions() {
    const ua = navigator.userAgent;
    const windows = /Windows NT/i.test(ua);
    const appleMobile = /iPhone|iPad|iPod/.test(ua) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    let method = "Bookmark this station";
    let steps = "Press " + (/Mac/.test(ua) ? "⌘ + D" : "Ctrl + D") +
      " to save Relay in this browser.";
    if (appleMobile) {
      method = "Add to Home Screen";
      steps = "In Safari, tap Share, choose Add to Home Screen, then tap Add.";
    } else if (/Android/.test(ua)) {
      method = "Save on Android";
      steps = "Open the browser menu and choose Add to Home screen if available. You can also bookmark this station.";
    } else if (windows && /Firefox\//.test(ua)) {
      method = "Install with Firefox Web Apps";
      steps = "In a regular Firefox window, select the Web Apps button in the address bar and confirm pinning. Find Relay in Start or on the taskbar. Requires Firefox 143+ on Windows, or 150+ from the Microsoft Store.";
    } else if (/Edg\//.test(ua)) {
      method = "Install in Microsoft Edge";
      steps = "Open … → More tools → Apps → Install this site as an app. If unavailable, bookmark this station.";
    }
    if (/Chrome\//.test(ua) && !/Android|Edg\//.test(ua) && !appleMobile) {
      method = "Install with Chrome";
      steps = "Open ⋮ → Cast, save and share → Install page as app, if available. If no install option appears, check the browser settings below and try again after relaunch.";
    }
    byId("add-method").textContent = method;
    byId("add-steps").textContent = steps;
    byId("add-host").textContent = location.host;
    byId("add-tip").textContent = tunnelTip();
    byId("desktop-link").hidden = !windows;
    if (windows) {
      // Only the station root belongs in a shortcut. Never store session data.
      const content = "[InternetShortcut]\r\nURL=" + location.origin + "/\r\n";
      download = URL.createObjectURL(new Blob([content], {type: "application/octet-stream"}));
      byId("download-link").href = download;
    }
    dialog.showModal();
  }

  function tunnelTip() {
    return location.protocol === "http:" && !["localhost", "127.0.0.1"].includes(location.hostname)
      ? "Use a browser with access to HAMNET. If only Firefox has your proxy settings, pin or bookmark Relay there."
      : "Open the saved station while the server is running.";
  }

  byId("close-add").onclick = () => dialog.close();
  dialog.addEventListener("close", () => {
    if (download) {
      URL.revokeObjectURL(download);
      byId("download-link").removeAttribute("href");
      download = null;
    }
  });
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    promptEvent = event;
    update();
  });
  window.addEventListener("appinstalled", () => {
    installed = true;
    if (dialog.open) dialog.close();
    update();
  });
  standalone.addEventListener("change", update);
  for (const button of buttons) {
    button.onclick = async () => {
      if (!promptEvent) return showOptions();
      const event = promptEvent;
      promptEvent = null;
      update();
      try {
        await event.prompt();
        if ((await event.userChoice)?.outcome === "accepted") installed = true;
      } catch {
        if (!installed && !dialog.open) showOptions();
      }
      update();
    };
  }
  update();
})();
