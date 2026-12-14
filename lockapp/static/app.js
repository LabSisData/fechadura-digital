"use strict";
document.querySelectorAll("form[data-confirm]").forEach(function(form) {
  form.addEventListener("submit", function(event) {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
});
document.querySelectorAll("time[data-timestamp]").forEach(function(el) {
  el.textContent = new Date(Number(el.dataset.timestamp) * 1000).toLocaleString("pt-BR");
});
const statusEl = document.getElementById("live-status");
const enrollEl = document.getElementById("enroll-status");
const faceBenchEl = document.getElementById("face-bench-status");
if (statusEl || enrollEl || faceBenchEl) {
  let busy = false;
  async function refreshStatus() {
    if (busy || document.hidden) return;
    busy = true;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 4000);
    try {
      const response = await fetch("/api/status", {cache: "no-store", signal: controller.signal});
      if (!response.ok) throw new Error("Falha de status");
      const state = await response.json();
      if (statusEl && typeof state.status === "string") {
        const kiosk = document.body.dataset.page === "home";
        const nextText = kiosk ? state.status.toLocaleUpperCase("pt-BR") : state.status;
        if (statusEl.textContent !== nextText) statusEl.textContent = nextText;
      }
      if (faceBenchEl && typeof state.face_bench_status === "string") {
        const message = "Bancada: " + state.face_bench_status;
        const benchText = document.body.dataset.page === "home" ? message.toLocaleUpperCase("pt-BR") : message;
        if (faceBenchEl.textContent !== benchText) faceBenchEl.textContent = benchText;
      }
      if (enrollEl) {
        const active = state.enrollment_state === "active";
        const text = state.enrollment_result || "Informe o nome para começar.";
        if (enrollEl.textContent !== text) enrollEl.textContent = text;
        enrollEl.dataset.state = state.enrollment_state || "idle";
        document.getElementById("enroll-form").hidden = active;
        document.getElementById("enroll-cancel").hidden = !active;
        document.getElementById("enroll-progress-panel").hidden = !active;
        document.getElementById("enroll-done").hidden = state.enrollment_state !== "success";
        document.getElementById("enroll-progress").value = state.enrollment || 0;
        document.getElementById("enroll-count").textContent = (state.enrollment || 0) + "/5 amostras";
        document.getElementById("enroll-time").textContent = (state.enrollment_seconds || 0) + " s restantes";
      }
    } catch (error) {
      if (statusEl) statusEl.textContent = document.body.dataset.page === "home" ? "SEM COMUNICAÇÃO COM O SISTEMA" : "Sem comunicação com o sistema";
      if (faceBenchEl) faceBenchEl.textContent = "Bancada: estado indisponível.";
      if (enrollEl) enrollEl.textContent = "Não foi possível consultar o cadastro.";
    } finally {
      window.clearTimeout(timeout);
      busy = false;
    }
  }
  refreshStatus();
  window.setInterval(refreshStatus, 750);
}

const diagnosticsPanel = document.getElementById("diagnosticos");
if (diagnosticsPanel) {
  const fields = diagnosticsPanel.querySelectorAll("[data-diagnostic]");
  const message = document.getElementById("diagnostics-status");
  const cameraStates = {
    initializing: "Inicializando", active: "Captura ativa",
    reconnecting: "Reconectando", unavailable: "Indisponível",
    stalled: "Sem quadros recentes", error: "Falha interna", stopped: "Parada"
  };
  let busy = false;
  let timer;
  function displayValue(key, value) {
    if (key === "camera_state") return cameraStates[value] || "—";
    if (typeof value !== "number" || !Number.isFinite(value)) return "—";
    if (key === "uptime_seconds") {
      const hours = Math.floor(value / 3600);
      const minutes = Math.floor(value % 3600 / 60);
      return hours + "h " + minutes + "min";
    }
    const units = {cpu_percent: "%", memory_percent: "%", temperature_c: "°C", analysis_fps: "FPS", analysis_ms: "ms"};
    return value.toLocaleString("pt-BR", {maximumFractionDigits: 1}) + " " + units[key];
  }
  async function refreshDiagnostics() {
    if (busy || document.hidden) return;
    busy = true;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 4000);
    try {
      const response = await fetch(diagnosticsPanel.dataset.diagnosticsUrl, {
        cache: "no-store", signal: controller.signal
      });
      if (response.redirected || response.status === 401 || response.status === 403) {
        window.clearInterval(timer);
        fields.forEach(el => { el.textContent = "—"; });
        message.textContent = "Sessão encerrada. Entre novamente nas configurações.";
        return;
      }
      if (!response.ok) throw new Error("diagnostics");
      const state = await response.json();
      fields.forEach(el => {
        el.textContent = displayValue(el.dataset.diagnostic, state[el.dataset.diagnostic]);
      });
      if (message.textContent !== "Leituras atualizadas.") message.textContent = "Leituras atualizadas.";
    } catch (error) {
      fields.forEach(el => { el.textContent = "—"; });
      message.textContent = "Não foi possível consultar os diagnósticos.";
    } finally {
      window.clearTimeout(timeout);
      busy = false;
    }
  }
  timer = window.setInterval(refreshDiagnostics, 5000);
  refreshDiagnostics();
}


// O atalho existe somente na página administrativa que contém o formulário.
const cameraRestartForm = document.querySelector('#camera form[action="/restart-camera"]');
if (cameraRestartForm) {
  const restartButton = cameraRestartForm.querySelector('button[type="submit"]');
  if (restartButton) {
    restartButton.textContent += " (F8)";
    restartButton.setAttribute("aria-keyshortcuts", "F8");
    document.addEventListener("keydown", function(event) {
      if (event.key !== "F8" || event.defaultPrevented || event.repeat ||
          event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      event.preventDefault();
      if (window.confirm("Reiniciar a câmera agora?")) {
        cameraRestartForm.requestSubmit(restartButton);
      }
    });
  }
}

// Navigation is progressive enhancement: without JS every form remains available.
const dashboard = document.querySelector(".admin-layout");
if (dashboard) {
  const pages = {
    "visao-geral": ["overview", "Visão geral"],
    "pessoas": ["people", "Pessoas"],
    "cadastro": ["enrollment", "Novo cadastro"],
    "camera": ["camera", "Câmera"],
    "funcionamento": ["relay", "Relé e Arduino"],
    "arduino": ["relay", "Relé e Arduino"],
    "historico": ["history", "Histórico"],
    "acesso": ["advanced", "Configurações avançadas"],
    "seguranca": ["advanced", "Configurações avançadas"],
    "diagnosticos": ["advanced", "Configurações avançadas"]
  };
  const panels = dashboard.querySelectorAll("[data-admin-view]");
  const navLinks = dashboard.querySelectorAll("[data-view-link]");
  function renderView() {
    const requested = window.location.hash.slice(1);
    const key = Object.prototype.hasOwnProperty.call(pages, requested) ? requested : "visao-geral";
    const [view, title] = pages[key];
    dashboard.dataset.view = view;
    const enrollVideo = document.getElementById("enroll-video");
    if (enrollVideo) {
      if (view === "enrollment") {
        if (!enrollVideo.hasAttribute("src")) enrollVideo.src = enrollVideo.dataset.src;
      }
      else enrollVideo.removeAttribute("src");
    }
    const settingsVideo = document.getElementById("settings-video");
    if (settingsVideo) {
      if (view === "camera") {
        if (!settingsVideo.hasAttribute("src")) settingsVideo.src = settingsVideo.dataset.src;
      } else settingsVideo.removeAttribute("src");
    }
    dashboard.querySelector("#dashboard-title").textContent = title;
    dashboard.querySelector("[data-overview]").hidden = view !== "overview";
    panels.forEach(panel => { panel.hidden = !panel.dataset.adminView.split(" ").includes(view); });
    navLinks.forEach(link => {
      const active = link.getAttribute("href") === "#" + key;
      if (active) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });
    const section = document.getElementById(key);
    const details = section && section.querySelector("details.advanced-section");
    if (details) details.open = true;
    if (key !== "visao-geral" && section && !section.hidden) section.scrollIntoView({block: "start"});
    else window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", renderView);
  renderView();
}
