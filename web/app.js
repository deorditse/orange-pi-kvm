(()=>{
const $=id=>document.getElementById(id),screen=$("screen"),status=$("status");let socket,cadChannel,cadTimer,buttons=0,onboardingComplete=false,streamFailed=false;
let session = null, currentProof = "", refreshTimer, authEpoch = 0;
let remoteAddress = "", remoteRevision = 0;
let refreshingEpoch = null, refreshFlight = null;
let setupState = null;
const validSetup = value => Boolean(value && typeof value.complete === "boolean" &&
  ["wifi", "tailscale", "verify", "ready"].includes(value.step) &&
  typeof value.wifi_ready === "boolean" && typeof value.tailscale_ready === "boolean" &&
  (value.complete ? value.step === "ready" : value.step !== "ready"));
const renderSetup = value => {
  setupState = validSetup(value) ? value : null;
  onboardingComplete = setupState?.complete === true;
  $("connectionWizard").hidden = onboardingComplete;
  $("kvmPanel").hidden = $("setupPanel").hidden = !onboardingComplete;
  const settings = $("setupPanel").classList.contains("active");
  $("settingsEntry").hidden = !onboardingComplete || settings;
  ["capture", "fullscreen"].forEach(id => { $(id).disabled = !onboardingComplete; $(id).hidden = !onboardingComplete || settings; });
  const step = setupState?.step || "wifi";
  $(onboardingComplete ? "settingsWifiHost" : "wizardWifi").append($("wifiSection"));
  $(onboardingComplete ? "settingsTailscaleHost" : "wizardTailscale").append($("remoteSettings"));
  $("wifiForm").hidden = false;
  $("remoteSettings").hidden = false;
  if (!onboardingComplete) { $("wifiSection").open = true; $("remoteSettings").open = true; }
  ["Wifi", "Tailscale", "Verify"].forEach(name => $("wizard" + name).hidden = step !== name.toLowerCase());
  if (!onboardingComplete) { leaveControl(); $("video").removeAttribute("src"); }
  connectionUI();
};

const boundedName = value => typeof value === "string" && value.trim() ? value.slice(0, 128) : "имя недоступно";
const clearHeader = () => {
  $("headerNetworks").hidden = true;
  $("headerWifi").textContent = $("headerTailscale").textContent = "";
};
const renderHeader = (network, ts) => {
  if (!normalSession()) { clearHeader(); return; }
  $("headerNetworks").hidden = false;
  let wifi = "Статус недоступен", tail = "Статус недоступен", wifiOK = false, tailOK = false;
  if (network && network.available !== false && !network.error) {
    if (network.mode === "setup") wifi = `Резервная точка доступа · ${boundedName(network.ssid)}`;
    else if (network.wifi_mode === "ap") wifi = `Точка доступа · ${boundedName(network.ssid)}`;
    else if (network.state === "connected" || (!network.state && network.mode === "client")) {
      wifiOK = true;
      const addresses = (Array.isArray(network.addresses) ? network.addresses : []).slice(0, 4).map(v => String(v).slice(0, 64));
      wifi = `Подключён · ${boundedName(network.ssid)}${addresses.length ? " · " + addresses.join(", ") : ""}`;
    } else if (["connecting", "prepare", "config", "ip-config"].includes(network.state)) wifi = "Подключение…";
    else if (["disconnected", "unavailable"].includes(network.state)) wifi = network.state === "unavailable" ? "Статус недоступен" : "Не подключён";
  }
  if (ts && ts.available !== false) {
    if (ts.connected === true && ts.state === "Running") { tailOK = true; tail = `Подключён · ${boundedName(ts.tailnet_name)}`; }
    else if (["NeedsLogin", "NeedsMachineAuth"].includes(ts.state)) tail = "Требуется авторизация";
    else if (["Starting", "Connecting"].includes(ts.state)) tail = "Подключение…";
    else if (["Stopped", "NoState"].includes(ts.state) || ts.connected === false) tail = "Не подключён";
  }
  $("headerWifi").textContent = `Wi‑Fi: ${wifi}`;
  $("headerTailscale").textContent = `Tailscale: ${tail}`;
  $("headerWifi").className = "network-indicator " + (wifiOK ? "ok" : "");
  $("headerTailscale").className = "network-indicator " + (tailOK ? "ok" : "");
};
const clearRemoteDashboard = () => {
  if (remoteAddress) remoteRevision++;
  remoteAddress = "";
  $("remoteConnection").hidden = true;
  $("remoteDashboardLink").removeAttribute("href");
  $("remoteAddress").value = "";
  $("remoteDevice").textContent = "";
  $("copyRemoteAddress").disabled = true;
  $("remoteCopyResult").textContent = "";
};
const renderRemote = (ts, hostname) => {
  let url;
  try {
    if (ts?.connected !== true || ts.state !== "Running" || ts.available === false || typeof ts.dashboard_url !== "string") throw new Error();
    url = new URL(ts.dashboard_url);
    if (url.href !== ts.dashboard_url || url.protocol !== "https:" || url.username || url.password || url.port || url.pathname !== "/" || url.search || url.hash) throw new Error();
    const parts = url.hostname.split(".");
    const tailnetIP = parts.length === 4 && parts.every(p => /^\d{1,3}$/.test(p) && Number(p) <= 255) && Number(parts[0]) === 100 && Number(parts[1]) >= 64 && Number(parts[1]) <= 127;
    const magicDNS = url.hostname.length <= 253 && url.hostname.endsWith(".ts.net") && parts.every(p => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(p));
    const ownDNS = typeof ts.dns_name === "string" ? ts.dns_name.toLowerCase().replace(/\.$/, "") : "";
    const ownIPs = [...(Array.isArray(ts.ips) ? ts.ips : []), ...(Array.isArray(ts.own_ips) ? ts.own_ips : [])];
    if (!((tailnetIP && ownIPs.includes(url.hostname)) || (magicDNS && ownDNS === url.hostname))) throw new Error();
  } catch { clearRemoteDashboard(); return; }
  if (remoteAddress !== url.href) { remoteRevision++; $("remoteCopyResult").textContent = ""; }
  remoteAddress = url.href;
  $("remoteConnection").hidden = false;
  $("remoteAddress").value = remoteAddress;
  $("remoteDevice").textContent = typeof ts.device_name === "string" && ts.device_name.trim() ? ts.device_name : (typeof hostname === "string" ? hostname : "Orange Pi");
  const link = $("remoteDashboardLink");
  link.href = remoteAddress; link.target = "_blank"; link.rel = "noopener noreferrer";
  $("copyRemoteAddress").disabled = false;
};

const normalSession = () => Boolean(session?.authenticated && !session.password_change_required);
const showLogin = () => {
  authEpoch++;
  clearHeader();
  clearRemoteDashboard();
  $("tailscaleUrl").hidden = true; $("tailscaleUrl").removeAttribute("href");
  $("remoteNext").hidden = true;
  currentProof = ""; session = null; onboardingComplete = false; setupState = null;
  clearInterval(refreshTimer); refreshTimer = undefined;
  leaveControl(); $("video").removeAttribute("src");
  ["loginPassword", "firstPassword", "passwordConfirmation", "hostnamePassword", "currentPassword", "newPassword", "settingsWifiPassword", "tailscaleKey"].forEach(id => $(id).value = "");
  ["loginForm", "passwordForm", "hostnameForm", "credentialsForm", "wifiForm", "tailscaleKeyForm"].forEach(id => delete $(id).dataset.busy);
  $("scanWifi").disabled = $("tailscaleLogin").disabled = $("verifyConnection").disabled = false;
  $("verifyResult").textContent = "";
  $("loginView").hidden = false; $("passwordView").hidden = true; $("dashboard").hidden = true;
};
const api = async (url, options = {}) => {
  if (!url.startsWith("/api/auth/") && !normalSession()) throw new Error("Войдите в панель");
  if (!url.startsWith("/api/auth/") && !onboardingComplete &&
      !["/api/status", "/api/setup/status", "/api/setup/verify", "/api/network/scan", "/api/network/connect", "/api/network/transaction", "/api/tailscale/status", "/api/tailscale/login", "/api/tailscale/key"].includes(url)) throw new Error("Сначала проверьте подключение устройства");
  const epoch = authEpoch;
  const response = await fetch(url, {cache: "no-store", credentials: "same-origin", ...options,
    headers: {"Content-Type": "application/json", ...(options.method && options.method !== "GET" && url !== "/api/auth/login" && session?.csrf_token ? {"X-CSRF-Token": session.csrf_token} : {}), ...(options.headers || {})}});
  const data = await response.json().catch(() => ({}));
  if (epoch !== authEpoch) throw new Error("Сессия завершена");
  if (response.status === 401 && url !== "/api/auth/login") {
    showLogin(); $("loginResult").textContent = "Сессия завершена. Войдите ещё раз.";
  }
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : `HTTP ${response.status}`);
    error.httpStatus = response.status;
    throw error;
  }
  return data;
};
const send=m=>{if(socket?.readyState===WebSocket.OPEN){socket.send(JSON.stringify(m));return true}status.textContent="Нет канала управления";status.className="bad";return false};
const connectionUI = () => {
  const active = Boolean(socket && socket.readyState < 2);
  $("capture").textContent = active ? "Отключиться" : "Подключиться";
  $("cad").disabled = !onboardingComplete || Boolean(cadChannel);
};
const connect = () => {
  const channel = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/input`);
  socket = channel;
  connectionUI();
  channel.onopen = () => { if (socket !== channel) return; status.textContent = "Управление подключено"; status.className = "ok"; connectionUI(); };
  channel.onmessage = event => {
    if (socket !== channel) return;
    try {
      const message = JSON.parse(event.data);
      if (!message.ok && message.error) { $("technicalDetails").textContent = message.error; status.textContent = "Управление недоступно. Проверьте подключение USB к компьютеру."; status.className = "bad"; }
    } catch { status.textContent = "Ошибка канала управления"; }
  };
  channel.onclose = event => {
    if (socket !== channel) return;
    socket = undefined;
    leaveControl();
    status.textContent = event.code === 4429 ? "Устройством уже управляет другой пользователь. Попробуйте позже." : "Связь закрыта. Нажмите «Подключиться», чтобы повторить.";
    status.className = "bad";
  };
};
const mark=(id,label,ok)=>{const e=$(id);e.textContent=`${label}: ${ok?"готово":"нет"}`;e.className=ok?"ok":"bad"};
const renderStatus=v=>{const grid=$("statusGrid");grid.replaceChildren();Object.entries(v).forEach(([k,x])=>{const card=document.createElement("div"),strong=document.createElement("strong"),span=document.createElement("span");card.className="card";strong.textContent=k;span.textContent=typeof x==="boolean"?(x?"готово":"нет"):String(x||"нет");card.append(strong,span);grid.append(card)})};
let fieldsInitialized = false;
const renderTransaction = data => {
  if (!data?.id) return;
  $("networkTransaction").textContent = `Операция ${data.id}: ${data.state || "неизвестно"}\n${data.error || ""}\nАдреса после переподключения: ${(data.addresses || []).join(", ")}\nРезервный доступ: OrangePi-KVM-Setup, http://192.168.4.1/. Используйте сохранённые учётные данные панели.`;
};
const handoffError = error => error.httpStatus ? error.message : "Связь прервалась; результат неизвестен. Переподключитесь к новой или предыдущей сети, либо OrangePi-KVM-Setup (192.168.4.1), войдите с сохранёнными учётными данными и проверьте результат операции.";
const refreshOnce = async () => {
  if (!normalSession() || refreshingEpoch === authEpoch) return;
  const epoch = authEpoch;
  refreshingEpoch = epoch;
  try {
    const s = await api("/api/status");
    if (epoch !== authEpoch || !normalSession()) return;
    renderSetup(s?.setup);
    renderHeader(s?.network, s?.tailscale);
    renderRemote(s?.tailscale, s?.hostname);
    $("wizardNetwork").textContent = setupState?.wifi_ready ? `Wi‑Fi сохранён: ${typeof s.network?.ssid === "string" && s.network.ssid.trim() ? s.network.ssid.slice(0, 128) : "имя недоступно"} · ${(Array.isArray(s.network?.addresses) ? s.network.addresses : []).join(", ")}` : "Выберите Wi‑Fi и введите пароль сети, не пароль панели.";
    try {
      const transaction = await api("/api/network/transaction");
      if (epoch !== authEpoch) return;
      renderTransaction(transaction);
    }
    catch (error) { /* No previous transaction or offline; keep last known result. */ }
    if (epoch !== authEpoch) return;
    const ts = s.tailscale || {};
    $("tailscaleStatus").textContent = [ts.connected ? "Подключён" : (ts.state || "Недоступен"), ts.dns_name, ...(ts.ips || []), ts.error].filter(Boolean).join(" · ");
    $("tailscaleSummary").textContent = ts.connected ? "Подключён" : "Не подключён";
    if (!onboardingComplete) return;
    ["remoteSettings", "deviceSettings", "videoSettings", "updateSettings", "backToScreen", "wifiForm", "advancedSettings", "screenAdvanced"].forEach(id => $(id).hidden = false);
    ["capture", "fullscreen"].forEach(id => $(id).disabled = false);
    connectionUI();
    if (!socket) { status.textContent = onboardingComplete ? "Готово к подключению" : "Завершите настройку устройства"; status.className = ""; }

    mark("keyboardState", "Клавиатура", s.keyboard);
    mark("mouseState", "Мышь", s.mouse);
    mark("videoState", "Видео", s.video && s.video_service);
    mark("networkState", "Wi‑Fi", s.network?.state === "connected" || ["client", "setup"].includes(s.network?.mode));
    mark("tailscaleState", "Tailscale", s.tailscale?.connected);
    $("remoteNext").hidden = !(normalSession() && (s.network?.state === "connected" || s.network?.mode === "client") && s.network?.mode !== "setup" && s.tailscale?.connected !== true);
    if (onboardingComplete) {
      try {
        const update = await api("/api/updates/status");
        if (epoch !== authEpoch) return;
        $("updateStatus").textContent = `Текущий SHA: ${update.current_sha || update.installed_sha || "неизвестен"}\nДоступный SHA: ${update.available_sha || "неизвестен"}\nПроверка: ${update.last_check || update.status || "нет данных"}\nОшибка: ${update.error || "нет"}\nОшибка отката: ${update.rollback_error || "нет"}`;
      } catch (error) {
        if (epoch !== authEpoch) return;
        $("updateStatus").textContent = `Статус обновлений недоступен: ${error.message}`;
      }
    }
    $("captureNotice").hidden = Boolean(s.video && s.video_service && onboardingComplete && !streamFailed);
    $("captureNotice").textContent = !onboardingComplete ? "Завершите настройку, чтобы открыть экран." : !s.video ? "Нет изображения. Подключите устройство захвата HDMI." : "Не удалось получить изображение. Проверьте подключение HDMI.";
    if (s.video && s.video_service && onboardingComplete) {
      if (!$("video").src) $("video").src = "/stream.mjpeg";
    } else {
      $("video").removeAttribute("src");
    }
    if (!fieldsInitialized) {
      $("settingsHostname").value = s.hostname || "orangepi-kvm";
      $("videoSize").value = s.video_settings?.size || "1280x720";
      $("videoFps").value = String(s.video_settings?.fps || 30);
      $("videoQuality").value = String(s.video_settings?.quality || 5);
      fieldsInitialized = true;
    }
    renderStatus({
      "USB клавиатура": Boolean(s.keyboard), "USB мышь": Boolean(s.mouse),
      "USB UDC configured (физическая проверка HID отдельно)": Boolean(s.managed_computer),
      "HDMI UVC capture": Boolean(s.video), "Video service": Boolean(s.video_service),
      "Wi‑Fi": [s.network?.mode, s.network?.connection, ...(s.network?.addresses || []), s.network?.error].filter(Boolean).join(" · "),
      "Tailscale": $("tailscaleStatus").textContent, "Hostname": s.hostname,
      "Первичная настройка": onboardingComplete ? "завершена" : "требуется"
    });
    const tab = document.querySelector('[data-panel="setupPanel"]');
    tab.classList.toggle("attention", !onboardingComplete);
    if (!onboardingComplete && !tab.classList.contains("active")) tab.click();
  } catch (error) {
    if (epoch !== authEpoch) return;
    clearRemoteDashboard();
    renderHeader(null, null);
    $("technicalDetails").textContent = error.message;
    status.textContent = "Нет связи с устройством. Проверьте подключение к сети."; status.className = "bad";
  } finally {
    if (refreshingEpoch === epoch) refreshingEpoch = null;
  }
};
const refresh = () => {
  if (refreshFlight?.epoch === authEpoch) return refreshFlight.promise;
  const flight = {epoch: authEpoch};
  flight.promise = refreshOnce().finally(() => { if (refreshFlight === flight) refreshFlight = null; });
  refreshFlight = flight;
  return flight.promise;
};
const release=()=>{buttons=0;if(socket?.readyState===WebSocket.OPEN)send({type:"release"})};
const capture = () => {
  if (!onboardingComplete) return;
  if (!socket || socket.readyState > WebSocket.OPEN) connect();
  screen.focus(); screen.requestPointerLock();
};
screen.onclick=capture;$("capture").onclick=()=>socket && socket.readyState < 2 ? leaveControl() : capture();
const leaveControl = () => {
  closeCAD();
  release();
  const channel = socket;
  socket = undefined;
  connectionUI();
  status.textContent = "Отключено"; status.className = "";
  if (channel && channel.readyState < 2) channel.close();
  if (document.pointerLockElement === screen) document.exitPointerLock();
};
const closeCAD = () => {
  clearTimeout(cadTimer);
  const channel = cadChannel; cadChannel = undefined;
  if (channel?.readyState === WebSocket.OPEN) channel.send(JSON.stringify({type:"release"}));
  if (channel && channel.readyState < 2) channel.close();
  connectionUI();
};
$("cad").onclick = () => {
  if (!onboardingComplete || cadChannel) return;
  if (socket?.readyState === WebSocket.OPEN) { send({type:"cad"}); return; }
  const channel = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/input`);
  cadChannel = channel; connectionUI();
  $("cadResult").textContent = "Отправка…";
  cadTimer = setTimeout(() => { if (cadChannel !== channel) return; $("cadResult").textContent = "Нет ответа. Попробуйте ещё раз."; closeCAD(); }, 5000);
  channel.onopen = () => { if (cadChannel === channel) channel.send(JSON.stringify({type:"cad"})); };
  channel.onmessage = event => {
    if (cadChannel !== channel) return;
    try {
      const message = JSON.parse(event.data);
      $("cadResult").textContent = message.ok ? "Комбинация отправлена" : "Не удалось отправить комбинацию. Проверьте подключение USB.";
    } catch { $("cadResult").textContent = "Не удалось получить ответ."; }
    closeCAD();
  };
  channel.onerror = () => { if (cadChannel !== channel) return; $("cadResult").textContent = "Нет соединения. Попробуйте ещё раз."; closeCAD(); };
  channel.onclose = () => {
    if (cadChannel !== channel) return;
    $("cadResult").textContent = "Управление недоступно или занято другой сессией.";
    closeCAD();
  };
};
$("release").onclick=leaveControl;$("fullscreen").onclick=async()=>{if (!onboardingComplete) return; return document.fullscreenElement?document.exitFullscreen():screen.requestFullscreen();};
document.onpointerlockchange=()=>{document.body.classList.toggle("pointer-locked",document.pointerLockElement===screen);if(document.pointerLockElement!==screen)leaveControl()};document.onfullscreenchange=()=>{if(!document.fullscreenElement)leaveControl()};document.onmousemove=e=>{if(document.pointerLockElement===screen&&(e.movementX||e.movementY))send({type:"mouse",dx:e.movementX,dy:e.movementY,wheel:0,buttons})};
document.onmousedown=e=>{if(document.pointerLockElement!==screen)return;e.preventDefault();buttons|=e.button===0?1:e.button===2?2:e.button===1?4:0;send({type:"mouse",dx:0,dy:0,wheel:0,buttons})};document.onmouseup=e=>{if(document.pointerLockElement!==screen)return;e.preventDefault();buttons&=~(e.button===0?1:e.button===2?2:e.button===1?4:0);send({type:"mouse",dx:0,dy:0,wheel:0,buttons})};document.addEventListener("wheel",e=>{if(document.pointerLockElement!==screen)return;e.preventDefault();send({type:"mouse",dx:0,dy:0,wheel:Math.sign(e.deltaY),buttons})},{passive:false});document.oncontextmenu=e=>{if(document.pointerLockElement===screen)e.preventDefault()};document.onkeydown=e=>{if(document.pointerLockElement===screen){e.preventDefault();if(!e.repeat)send({type:"key",code:e.code,down:true})}};document.onkeyup=e=>{if(document.pointerLockElement===screen){e.preventDefault();send({type:"key",code:e.code,down:false})}};window.onblur=leaveControl;window.onbeforeunload=release;
document.querySelectorAll(".tab").forEach(t=>t.onclick=()=>{if (!onboardingComplete) return; leaveControl();document.querySelectorAll(".tab,.panel").forEach(e=>e.classList.remove("active"));t.classList.add("active");$(t.dataset.panel).classList.add("active");
  const settings = t.dataset.panel !== "kvmPanel";
  $("capture").hidden = settings || !onboardingComplete; $("fullscreen").hidden = settings || !onboardingComplete;
  document.querySelector('[data-panel="setupPanel"]').hidden = settings});
const scan = async () => {
  if (!normalSession()) return;
  const epoch = authEpoch;
  const button = $("scanWifi"), list = $("wifiSelect"), out = $("scanResult");
  if (button.disabled) return;
  button.disabled = true;
  out.textContent = "Сканирование Wi‑Fi…";
  try {
    const data = await api("/api/network/scan");
    if (epoch !== authEpoch) return;
    list.replaceChildren();
    data.networks.forEach(network => {
      const option = document.createElement("option");
      option.value = network.ssid; option.textContent = `${network.ssid} · ${network.signal}% · ${network.security}`;
      list.append(option);
    });
    out.textContent = "Выберите сеть или введите SSID вручную, в том числе для скрытой сети.";
  } catch (error) {
    if (epoch !== authEpoch) return;
    out.textContent = `Сканирование недоступно; введите SSID вручную. ${error.message}`;
  } finally {
    if (epoch === authEpoch) button.disabled = false;
  }
};
$("scanWifi").onclick = scan;
$("remoteNext").onclick = () => {
  if (!normalSession() || $("remoteNext").hidden) return;
  document.querySelector('[data-panel="setupPanel"]').click();
  $("remoteSettings").open = true;
};
$("copyRemoteAddress").onclick = async () => {
  if (!normalSession() || !remoteAddress) return;
  const epoch = authEpoch, revision = remoteRevision, address = remoteAddress;
  const out = $("remoteCopyResult");
  try {
    if (!window.navigator?.clipboard?.writeText) throw new Error("Clipboard unavailable");
    await window.navigator.clipboard.writeText(address);
    if (epoch !== authEpoch || revision !== remoteRevision || !normalSession()) return;
    out.textContent = "Ссылка скопирована";
  } catch {
    if (epoch !== authEpoch || revision !== remoteRevision || !normalSession()) return;
    out.textContent = "Выделите адрес выше и скопируйте вручную.";
  }
};
const post = (url, body) => api(url, {method: "POST", body: JSON.stringify(body)});
$("verifyConnection").onclick = async () => {
  if (!normalSession() || setupState?.step !== "verify" || $("verifyConnection").disabled) return;
  const epoch = authEpoch;
  $("verifyConnection").disabled = true;
  $("verifyResult").textContent = "Проверяем подключение…";
  try {
    await post("/api/setup/verify", {});
    if (epoch !== authEpoch) return;
    if (refreshFlight?.epoch === epoch) await refreshFlight.promise;
    if (epoch !== authEpoch) return;
    await refresh();
    if (epoch !== authEpoch) return;
    if (onboardingComplete) document.querySelector('[data-panel="kvmPanel"]').click();
    else $("verifyResult").textContent = "Подключение ещё не подтверждено устройством. Повторите проверку.";
  } catch (error) {
    if (epoch !== authEpoch) return;
    $("verifyResult").textContent = error.message;
  } finally {
    if (epoch === authEpoch) $("verifyConnection").disabled = false;
  }
};
const settingForm = (formId, resultId, endpoint, payload, secrets = [], success = "Сохранено") => {
  $(formId).onsubmit = async event => {
    event.preventDefault();
    const form = $(formId), out = $(resultId);
    if (form.dataset.busy) return;
    const epoch = authEpoch;
    form.dataset.busy = "true";
    out.textContent = "Сохранение…";
    try {
      const data = await post(endpoint, payload());
      if (epoch !== authEpoch) return;
      if (formId === "wifiForm") renderTransaction(data);
      out.textContent = success;
      if (formId === "credentialsForm") {
        showLogin(); $("loginResult").textContent = "Учётные данные заменены. Войдите с новым логином и паролем.";
      }
    } catch (error) {
      if (epoch !== authEpoch) return;
      out.textContent = formId === "wifiForm" ? handoffError(error) : error.message;
    } finally {
      if (epoch === authEpoch) {
        secrets.forEach(id => $(id).value = "");
        delete form.dataset.busy;
      }
    }
  };
};
settingForm("hostnameForm", "hostnameResult", "/api/settings/hostname", () => ({
  hostname: $("settingsHostname").value, current_password: $("hostnamePassword").value
}), ["hostnamePassword"]);
settingForm("credentialsForm", "credentialsResult", "/api/settings/credentials", () => ({
  current_username: $("currentUsername").value, current_password: $("currentPassword").value,
  username: $("newUsername").value, password: $("newPassword").value
}), ["currentPassword", "newPassword"], "Учётные данные заменены. Войдите с новым логином и паролем.");
settingForm("wifiForm", "wifiResult", "/api/network/connect", () => ({
  ssid: ($("manualWifi").open ? $("settingsSsid").value : $("wifiSelect").value || $("settingsSsid").value), wifi_password: $("settingsWifiPassword").value, hidden: Boolean($("manualWifi").open && $("settingsWifiHidden").checked)
}), ["settingsWifiPassword"], "Запрос принят. Переподключитесь к новой сети; если она недоступна, вернитесь к предыдущей сети или OrangePi-KVM-Setup, 192.168.4.1.");
settingForm("tailscaleKeyForm", "tailscaleResult", "/api/tailscale/key", () => ({
  auth_key: $("tailscaleKey").value
}), ["tailscaleKey"], "Запрос Tailscale принят. Состояние обновляется независимо от локального доступа.");
$("tailscaleLogin").onclick = async () => {
  if (!normalSession() || (!onboardingComplete && setupState?.step !== "tailscale")) return;
  const epoch = authEpoch;
  const button = $("tailscaleLogin"), link = $("tailscaleUrl"), out = $("tailscaleResult");
  if (button.disabled) return;
  button.disabled = true; link.hidden = true; link.removeAttribute("href");
  out.textContent = "Ожидание ссылки Tailscale…";
  try {
    const data = await post("/api/tailscale/login", {});
    if (epoch !== authEpoch) return;
    const url = new URL(data.url);
    if (url.protocol !== "https:" || url.hostname !== "login.tailscale.com" || url.username || url.password || url.port) {
      throw new Error("Недопустимая ссылка Tailscale");
    }
    link.href = url.href; link.rel = "noopener noreferrer"; link.hidden = false;
    out.textContent = "Откройте ссылку для авторизации. Wi‑Fi не переключается.";
  } catch (error) {
    if (epoch !== authEpoch) return;
    out.textContent = error.message;
  } finally {
    if (epoch === authEpoch) button.disabled = false;
  }
};
$("videoForm").onsubmit = async event => {
  event.preventDefault();
  const epoch = authEpoch;
  try {
    await post("/api/video/settings", {size: $("videoSize").value, fps: Number($("videoFps").value), quality: Number($("videoQuality").value)});
    if (epoch !== authEpoch) return;
    status.textContent = "Видео настроено";
  } catch (error) {
    if (epoch !== authEpoch) return;
    status.textContent = error.message; status.className = "bad";
  }
};
$("restartService").onclick = async () => {
  if (!confirm(`Перезапустить ${$("serviceName").value}?`)) return;
  const epoch = authEpoch;
  try {
    await post("/api/system/restart", {service: $("serviceName").value, confirm: true});
    if (epoch !== authEpoch) return;
    status.textContent = "Сервис перезапущен";
  } catch (error) {
    if (epoch !== authEpoch) return;
    status.textContent = error.message; status.className = "bad";
  }
};
$("reboot").onclick = async () => {
  if (!confirm("Перезагрузить Orange Pi?")) return;
  const epoch = authEpoch;
  try {
    const data = await post("/api/system/reboot", {confirm: true});
    if (epoch !== authEpoch) return;
    status.textContent = data.message;
  } catch (error) {
    if (epoch !== authEpoch) return;
    status.textContent = error.message; status.className = "bad";
  }
};
const acceptSession = async (data, epoch) => {
  if (epoch !== authEpoch) return;
  session = data;
  $("factoryHint").hidden = !data.factory_login_available;
  if (!data.authenticated || (data.password_change_required && !currentProof)) { showLogin(); return; }
  $("loginView").hidden = true;
  $("passwordView").hidden = !data.password_change_required;
  if (!data.password_change_required) renderSetup(null);
  $("dashboard").hidden = Boolean(data.password_change_required);
  if (data.password_change_required) {
    clearHeader();
    $("renameLogin").open = false;
    $("replacementUsername").value = data.username;
    return;
  }
  currentProof = "";
  await refresh();
  if (epoch === authEpoch && normalSession()) {
    document.querySelector('[data-panel="kvmPanel"]').click();
    scan();
    clearInterval(refreshTimer);
    refreshTimer = setInterval(() => { if (epoch === authEpoch) return refresh(); }, 5000);
  }
};
$("loginForm").onsubmit = async event => {
  event.preventDefault();
  const form = $("loginForm");
  if (form.dataset.busy) return;
  const epoch = ++authEpoch;
  form.dataset.busy = "true";
  currentProof = $("loginPassword").value;
  $("loginPassword").value = "";
  $("loginResult").textContent = "";
  try {
    await acceptSession(await post("/api/auth/login", {username: $("loginUsername").value, password: currentProof}), epoch);
  } catch (error) { if (epoch !== authEpoch) return; showLogin(); $("loginResult").textContent = error.message; }
  finally { if (epoch === authEpoch) delete form.dataset.busy; }
};
$("passwordForm").onsubmit = async event => {
  event.preventDefault();
  const form = $("passwordForm");
  if (form.dataset.busy || !session?.password_change_required || !currentProof) return;
  const epoch = authEpoch;
  form.dataset.busy = "true";
  const payload = {password: $("firstPassword").value, password_confirmation: $("passwordConfirmation").value, current_password: currentProof};
  if ($("renameLogin").open) payload.username = $("replacementUsername").value;
  $("firstPassword").value = $("passwordConfirmation").value = "";
  try { await acceptSession(await post("/api/auth/password", payload), epoch); }
  catch (error) { if (epoch !== authEpoch) return; showLogin(); $("loginResult").textContent = `${error.message} Войдите ещё раз.`; }
  finally { if (epoch === authEpoch) { currentProof = ""; delete form.dataset.busy; } }
};
$("logout").onclick = async () => {
  if (!session?.authenticated) return;
  const csrf = session.csrf_token;
  showLogin();
  const epoch = authEpoch;
  try { await api("/api/auth/logout", {method: "POST", body: JSON.stringify({}), headers: csrf ? {"X-CSRF-Token": csrf} : {}}); }
  catch (error) { if (epoch !== authEpoch) return; $("loginResult").textContent = "Вы вышли на этой странице. Нет подтверждения от устройства; закройте страницу, если связь не восстановится."; }
};
const initialize = async () => {
  const epoch = authEpoch;
  try { await acceptSession(await api("/api/auth/session"), epoch); }
  catch (error) { if (epoch !== authEpoch) return; showLogin(); $("loginResult").textContent = "Нет связи с устройством. Попробуйте войти ещё раз."; }
};
$("loginUsername").value = "admin";
$("loginPassword").value = "";
$("video").onerror = () => {
  streamFailed = true;
  $("captureNotice").hidden = false;
  $("captureNotice").textContent = "Не удалось получить изображение. Проверьте подключение HDMI и обновите страницу.";
};
$("video").onload = () => { streamFailed = false; if (onboardingComplete) $("captureNotice").hidden = true; };
connectionUI();
initialize();
})();
