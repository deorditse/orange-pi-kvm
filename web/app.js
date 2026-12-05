(()=>{
const $=id=>document.getElementById(id),screen=$("screen"),status=$("status");let socket,cadChannel,cadTimer,buttons=0,onboardingComplete=false,streamFailed=false;
const api = async (url, options = {}) => {
  const response = await fetch(url, {cache: "no-store", ...options,
    headers: {"Content-Type": "application/json", ...(options.headers || {})}});
  const data = await response.json().catch(() => ({}));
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
const refresh = async () => {
  try {
    const s = await api("/api/status");
    onboardingComplete = Boolean(s.onboarding_complete);
    ["remoteSettings", "deviceSettings", "videoSettings", "updateSettings"].forEach(id => $(id).hidden = !onboardingComplete);
    ["setupForm", "setupNote"].forEach(id => $(id).hidden = onboardingComplete);
    $("bootstrapForm").hidden = true;
    $("setupNote").hidden = onboardingComplete || s.network?.mode !== "setup";
    $("backToScreen").hidden = !onboardingComplete;
    $("settingsTitle").textContent = onboardingComplete ? "Настройки" : "Настройка устройства";
    ["capture", "fullscreen"].forEach(id => $(id).disabled = !onboardingComplete);
    $("wifiForm").hidden = !onboardingComplete;
    $("advancedSettings").hidden = !onboardingComplete;
    $("screenAdvanced").hidden = !onboardingComplete;
    connectionUI();
    if (!socket) { status.textContent = onboardingComplete ? "Готово к подключению" : "Завершите настройку устройства"; status.className = ""; }

    mark("keyboardState", "Клавиатура", s.keyboard);
    mark("mouseState", "Мышь", s.mouse);
    mark("videoState", "Видео", s.video && s.video_service);
    mark("networkState", "Wi‑Fi", s.network?.state === "connected" || ["client", "setup"].includes(s.network?.mode));
    mark("tailscaleState", "Tailscale", s.tailscale?.connected);
    try { renderTransaction(await api("/api/network/transaction")); }
    catch (error) { /* No previous transaction or offline; keep last known result. */ }
    const ts = s.tailscale || {};
    $("tailscaleStatus").textContent = [ts.connected ? "Подключён" : (ts.state || "Недоступен"), ts.dns_name, ...(ts.ips || []), ts.error].filter(Boolean).join(" · ");
    $("tailscaleSummary").textContent = ts.connected ? "Подключён" : "Не подключён";
    if (onboardingComplete) {
      try {
        const update = await api("/api/updates/status");
        $("updateStatus").textContent = `Текущий SHA: ${update.current_sha || update.installed_sha || "неизвестен"}\nДоступный SHA: ${update.available_sha || "неизвестен"}\nПроверка: ${update.last_check || update.status || "нет данных"}\nОшибка: ${update.error || "нет"}\nОшибка отката: ${update.rollback_error || "нет"}`;
      } catch (error) {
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
    $("technicalDetails").textContent = error.message;
    status.textContent = "Нет связи с устройством. Проверьте подключение к сети."; status.className = "bad";
  }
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
$("release").onclick=leaveControl;$("fullscreen").onclick=async()=>document.fullscreenElement?document.exitFullscreen():screen.requestFullscreen();
document.onpointerlockchange=()=>{document.body.classList.toggle("pointer-locked",document.pointerLockElement===screen);if(document.pointerLockElement!==screen)leaveControl()};document.onfullscreenchange=()=>{if(!document.fullscreenElement)leaveControl()};document.onmousemove=e=>{if(document.pointerLockElement===screen&&(e.movementX||e.movementY))send({type:"mouse",dx:e.movementX,dy:e.movementY,wheel:0,buttons})};
document.onmousedown=e=>{if(document.pointerLockElement!==screen)return;e.preventDefault();buttons|=e.button===0?1:e.button===2?2:e.button===1?4:0;send({type:"mouse",dx:0,dy:0,wheel:0,buttons})};document.onmouseup=e=>{if(document.pointerLockElement!==screen)return;e.preventDefault();buttons&=~(e.button===0?1:e.button===2?2:e.button===1?4:0);send({type:"mouse",dx:0,dy:0,wheel:0,buttons})};document.addEventListener("wheel",e=>{if(document.pointerLockElement!==screen)return;e.preventDefault();send({type:"mouse",dx:0,dy:0,wheel:Math.sign(e.deltaY),buttons})},{passive:false});document.oncontextmenu=e=>{if(document.pointerLockElement===screen)e.preventDefault()};document.onkeydown=e=>{if(document.pointerLockElement===screen){e.preventDefault();if(!e.repeat)send({type:"key",code:e.code,down:true})}};document.onkeyup=e=>{if(document.pointerLockElement===screen){e.preventDefault();send({type:"key",code:e.code,down:false})}};window.onblur=leaveControl;window.onbeforeunload=release;
document.querySelectorAll(".tab").forEach(t=>t.onclick=()=>{leaveControl();document.querySelectorAll(".tab,.panel").forEach(e=>e.classList.remove("active"));t.classList.add("active");$(t.dataset.panel).classList.add("active");
  const settings = t.dataset.panel !== "kvmPanel";
  $("capture").hidden = settings || !onboardingComplete; $("fullscreen").hidden = settings || !onboardingComplete;
  document.querySelector('[data-panel="setupPanel"]').hidden = settings});
const scan = async () => {
  const button = $("scanWifi"), list = $("wifiOptions"), out = $("scanResult");
  if (button.disabled) return;
  button.disabled = true;
  out.textContent = "Сканирование Wi‑Fi…";
  try {
    const data = await api("/api/network/scan");
    list.replaceChildren();
    data.networks.forEach(network => {
      const option = document.createElement("option");
      option.value = network.ssid; option.label = `${network.signal}% · ${network.security}`;
      list.append(option);
    });
    out.textContent = "Выберите сеть или введите SSID вручную, в том числе для скрытой сети.";
  } catch (error) {
    out.textContent = `Сканирование недоступно; введите SSID вручную. ${error.message}`;
  } finally {
    button.disabled = false;
  }
};
$("scanWifi").onclick = scan;
$("setupForm").onsubmit = async event => {
  event.preventDefault();
  const form = $("setupForm"), out = $("setupResult");
  if (form.dataset.busy) return;
  form.dataset.busy = "true";
  out.textContent = "Сохранение… соединение может прерваться. После сохранения нужен новый логин и пароль.";
  const payload = {username: $("panelUsername").value, password: $("panelPassword").value, hostname: $("hostname").value};
  if ($("wifiSsid").value) Object.assign(payload, {ssid: $("wifiSsid").value,
    wifi_password: $("wifiPassword").value, hidden: $("wifiHidden").checked});
  try {
    const data = await api("/api/setup/complete", {method: "POST", body: JSON.stringify(payload)});
    renderTransaction(data);
    out.textContent = "Локальные настройки сохранены. Войдите с новым логином и паролем. Если сеть переключается, переподключитесь и проверьте результат операции. Tailscale настраивается отдельно.";
  } catch (error) {
    out.textContent = handoffError(error);
  } finally {
    $("wifiPassword").value = $("panelPassword").value = "";
    delete form.dataset.busy;
  }
};
const post = (url, body) => api(url, {method: "POST", body: JSON.stringify(body)});
$("bootstrapNote").textContent = "Получите код настройки у администратора в локальной консоли. Он действует 10 минут; вводите его только здесь. Откройте HTTPS-адрес устройства и проверьте сертификат. Стандартный вход через LAN запрещён. Действующая Wi‑Fi сеть сохранится.";
$("bootstrapForm").onsubmit = async event => {
  event.preventDefault();
  const form = $("bootstrapForm"), out = $("bootstrapResult");
  if (form.dataset.busy) return;
  form.dataset.busy = "true";
  try {
    if (location.protocol !== "https:") throw new Error("Откройте HTTPS-адрес устройства для настройки.");
    out.textContent = "Проверка кода настройки…";
    await api("/api/bootstrap/complete", {method: "POST", credentials: "omit", body: JSON.stringify({
      token: $("bootstrapToken").value, username: $("bootstrapUsername").value,
      password: $("bootstrapPassword").value, hostname: $("bootstrapHostname").value
    })});
    out.textContent = "Настройка завершена. Войдите с новым логином и паролем. Активная Wi‑Fi сеть сохранена.";
  } catch (error) {
    out.textContent = error.message;
  } finally {
    $("bootstrapToken").value = $("bootstrapPassword").value = "";
    delete form.dataset.busy;
  }
};
const settingForm = (formId, resultId, endpoint, payload, secrets = [], success = "Сохранено") => {
  $(formId).onsubmit = async event => {
    event.preventDefault();
    const form = $(formId), out = $(resultId);
    if (form.dataset.busy) return;
    form.dataset.busy = "true";
    out.textContent = "Сохранение…";
    try {
      const data = await post(endpoint, payload());
      if (formId === "wifiForm") renderTransaction(data);
      out.textContent = success;
    } catch (error) {
      out.textContent = formId === "wifiForm" ? handoffError(error) : error.message;
    } finally {
      secrets.forEach(id => $(id).value = "");
      delete form.dataset.busy;
    }
  };
};
settingForm("hostnameForm", "hostnameResult", "/api/settings/hostname", () => ({
  hostname: $("settingsHostname").value, current_password: $("hostnamePassword").value
}), ["hostnamePassword"]);
settingForm("credentialsForm", "credentialsResult", "/api/settings/credentials", () => ({
  current_username: $("currentUsername").value, current_password: $("currentPassword").value,
  username: $("newUsername").value, password: $("newPassword").value
}), ["currentPassword", "newPassword"], "Учётные данные заменены. Нужно заново войти с новым логином и паролем; при необходимости закройте окно браузера для повторной аутентификации.");
settingForm("wifiForm", "wifiResult", "/api/network/connect", () => ({
  ssid: $("settingsSsid").value, wifi_password: $("settingsWifiPassword").value, hidden: $("settingsWifiHidden").checked
}), ["settingsWifiPassword"], "Запрос принят. Переподключитесь к новой сети; если она недоступна, вернитесь к предыдущей сети или OrangePi-KVM-Setup, 192.168.4.1.");
settingForm("tailscaleKeyForm", "tailscaleResult", "/api/tailscale/key", () => ({
  auth_key: $("tailscaleKey").value
}), ["tailscaleKey"], "Запрос Tailscale принят. Состояние обновляется независимо от локального доступа.");
$("tailscaleLogin").onclick = async () => {
  if (!onboardingComplete) return;
  const button = $("tailscaleLogin"), link = $("tailscaleUrl"), out = $("tailscaleResult");
  if (button.disabled) return;
  button.disabled = true; link.hidden = true; link.removeAttribute("href");
  out.textContent = "Ожидание ссылки Tailscale…";
  try {
    const data = await post("/api/tailscale/login", {});
    const url = new URL(data.url);
    if (url.protocol !== "https:" || url.hostname !== "login.tailscale.com" || url.username || url.password || url.port) {
      throw new Error("Недопустимая ссылка Tailscale");
    }
    link.href = url.href; link.rel = "noopener noreferrer"; link.hidden = false;
    out.textContent = "Откройте ссылку для авторизации. Wi‑Fi не переключается.";
  } catch (error) {
    out.textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
$("videoForm").onsubmit=async e=>{e.preventDefault();try{await api("/api/video/settings",{method:"POST",body:JSON.stringify({size:$("videoSize").value,fps:Number($("videoFps").value),quality:Number($("videoQuality").value)})});status.textContent="Видео настроено"}catch(x){status.textContent=x.message;status.className="bad"}};
$("restartService").onclick=async()=>{if(!confirm(`Перезапустить ${$("serviceName").value}?`))return;try{await api("/api/system/restart",{method:"POST",body:JSON.stringify({service:$("serviceName").value,confirm:true})});status.textContent="Сервис перезапущен"}catch(e){status.textContent=e.message;status.className="bad"}};$("reboot").onclick=async()=>{if(!confirm("Перезагрузить Orange Pi?"))return;try{const d=await api("/api/system/reboot",{method:"POST",body:JSON.stringify({confirm:true})});status.textContent=d.message}catch(e){status.textContent=e.message;status.className="bad"}};
const initialize = async () => {
  try {
    const bootstrap = await api("/api/bootstrap/status", {credentials: "omit"});
    if (bootstrap.bootstrap_available && !bootstrap.complete) {
      ["setupForm", "setupNote", "deviceSettings", "remoteSettings", "videoSettings", "updateSettings", "scanWifi", "wifiSection", "advancedSettings", "screenAdvanced", "capture", "fullscreen", "backToScreen"].forEach(id => $(id).hidden = true);
      $("bootstrapForm").hidden = false;
      ["capture", "cad", "fullscreen"].forEach(id => $(id).disabled = true);
      document.querySelector('[data-panel="setupPanel"]').click();
      status.textContent = "Завершите настройку устройства";
      return;
    }
  } catch (error) {
    $("technicalDetails").textContent = error.message;
    status.textContent = "Не удалось проверить устройство. Обновите страницу.";
    return;
  }
  await refresh();
  scan();
  setInterval(refresh, 5000);
};
$("video").onerror = () => {
  streamFailed = true;
  $("captureNotice").hidden = false;
  $("captureNotice").textContent = "Не удалось получить изображение. Проверьте подключение HDMI и обновите страницу.";
};
$("video").onload = () => { streamFailed = false; if (onboardingComplete) $("captureNotice").hidden = true; };
connectionUI();
initialize();
})();