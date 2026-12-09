import { $ } from "../ui.js";

const VIEW_ID = "view-service";
let managerIsStandalone = false;
const STATUS_LABELS = Object.freeze({
  running: "运行中",
  starting: "启动中",
  stopping: "停止中",
  partial: "部分运行",
  stopped: "已停止",
  paused: "已暂停",
  failed: "异常",
  unknown: "状态未知",
  "not-installed": "未安装",
});
const ACTION_LABELS = Object.freeze({
  start: "启动",
  stop: "停止",
  restart: "重启",
  install: "安装并启用",
  uninstall: "卸载服务",
});
const KIND_LABELS = Object.freeze({
  systemd: "systemd",
  compose: "Compose",
  container: "Docker",
  "windows-service": "Windows",
});
const PLATFORM_LABELS = Object.freeze({ wsl: "WSL", windows: "Windows" });
const CATEGORY_LABELS = Object.freeze({
  audio: "音频服务",
  manager: "管理端",
  dify: "Dify",
  container: "容器",
  runtime: "运行时",
  systemd: "WSL 服务",
  "windows-local": "本机服务",
  "windows-system": "系统服务",
});

const SHELL = `
  <div class="service-overview-panel" data-role="service-overview" data-tone="pending">
    <div class="service-overview-head">
      <div class="service-overview-copy">
        <span class="service-kicker"><i aria-hidden="true"></i><span data-role="manager-label">正在连接管理端</span></span>
        <h2><strong data-role="service-count">—</strong> 项本机服务已纳入管理</h2>
        <p data-role="manager-note">正在读取 WSL、Docker 与 Windows 服务状态。</p>
      </div>
      <div class="service-overview-actions">
        <button class="mini service-refresh" type="button" data-role="refresh">刷新状态</button>
        <a class="mini service-standalone-link" data-role="standalone-link" href="http://localhost:8011/" target="_blank" rel="noopener noreferrer">独立管理页</a>
      </div>
    </div>
    <div class="service-stat-strip" aria-label="服务统计">
      <div><span>运行中</span><strong data-role="stat-running">—</strong></div>
      <div><span>已停止</span><strong data-role="stat-stopped">—</strong></div>
      <div><span>需关注</span><strong data-role="stat-attention">—</strong></div>
      <div><span>受保护</span><strong data-role="stat-protected">—</strong></div>
      <div><span>Dify 组件</span><strong data-role="stat-dify">—</strong></div>
    </div>
  </div>

  <div class="service-resource-grid" aria-label="系统资源概览">
    <article class="service-resource-card" data-role="metric-card-cpu">
      <span class="service-resource-label">WSL 处理器</span>
      <strong data-role="metric-cpu">—</strong>
      <div class="service-meter"><i data-role="meter-cpu"></i></div>
      <small data-role="metric-cpu-note">等待采样</small>
    </article>
    <article class="service-resource-card" data-role="metric-card-memory">
      <span class="service-resource-label">WSL 内存</span>
      <strong data-role="metric-memory">—</strong>
      <div class="service-meter"><i data-role="meter-memory"></i></div>
      <small data-role="metric-memory-note">等待采样</small>
    </article>
    <article class="service-resource-card" data-role="metric-card-gpu">
      <span class="service-resource-label">GPU 负载</span>
      <strong data-role="metric-gpu">—</strong>
      <div class="service-meter"><i data-role="meter-gpu"></i></div>
      <small data-role="metric-gpu-note">等待采样</small>
    </article>
    <article class="service-resource-card" data-role="metric-card-windows">
      <span class="service-resource-label">Windows</span>
      <strong data-role="metric-windows">离线</strong>
      <div class="service-meter"><i data-role="meter-windows"></i></div>
      <small data-role="metric-windows-note">尚未连接 Agent</small>
    </article>
  </div>

  <section class="service-trend-panel" aria-labelledby="service-trend-title">
    <header class="service-section-head">
      <div>
        <span class="settings-label" id="service-trend-title">资源趋势</span>
        <small>最近 30 分钟 · 每 5 秒采样</small>
      </div>
      <div class="service-trend-legend" aria-label="趋势图例">
        <span data-series="cpu"><i></i>WSL CPU</span>
        <span data-series="memory"><i></i>WSL 内存</span>
        <span data-series="gpu"><i></i>GPU</span>
      </div>
    </header>
    <div class="service-trend-chart" data-role="trend-chart">
      <svg viewBox="0 0 720 160" role="img" aria-label="资源使用率趋势">
        <g class="service-chart-grid">
          <line x1="0" y1="20" x2="720" y2="20"></line>
          <line x1="0" y1="60" x2="720" y2="60"></line>
          <line x1="0" y1="100" x2="720" y2="100"></line>
          <line x1="0" y1="140" x2="720" y2="140"></line>
        </g>
        <path class="service-chart-area" data-role="chart-area" d=""></path>
        <path class="service-chart-line is-cpu" data-role="chart-cpu" d=""></path>
        <path class="service-chart-line is-memory" data-role="chart-memory" d=""></path>
        <path class="service-chart-line is-gpu" data-role="chart-gpu" d=""></path>
      </svg>
      <p class="service-chart-empty" data-role="chart-empty">正在积累指标历史…</p>
    </div>
  </section>

  <section class="service-agent-panel" data-role="agent-panel" data-tone="idle">
    <div class="service-agent-copy">
      <span class="service-agent-mark" aria-hidden="true"><i></i></span>
      <div>
        <span class="settings-label">Windows Agent</span>
        <strong data-role="agent-title">正在检测</strong>
        <p data-role="agent-note">用于扫描和管理 Windows 本机服务。</p>
      </div>
    </div>
    <div class="service-agent-actions" data-role="agent-actions">
      <button class="mini" type="button" data-agent-action="install">安装 Agent</button>
    </div>
  </section>

  <section class="service-inventory-panel" aria-labelledby="service-inventory-title">
    <header class="service-section-head service-inventory-head">
      <div>
        <span class="settings-label" id="service-inventory-title">服务清单</span>
        <small><span data-role="visible-count">0</span> 项符合当前筛选</small>
      </div>
      <div class="service-toolbar">
        <label class="service-search">
          <svg aria-hidden="true"><use href="#icon-search"></use></svg>
          <input type="search" data-role="service-search" placeholder="搜索名称、端口或 ID" autocomplete="off">
        </label>
        <select data-role="filter-platform" aria-label="平台筛选">
          <option value="all">全部平台</option>
          <option value="wsl" selected>WSL（默认）</option>
          <option value="windows">Windows</option>
        </select>
        <select data-role="filter-status" aria-label="状态筛选">
          <option value="all">全部状态</option>
          <option value="running">运行中</option>
          <option value="attention">需关注</option>
          <option value="stopped">已停止</option>
          <option value="protected">受保护</option>
        </select>
        <select data-role="filter-category" aria-label="类型筛选">
          <option value="all">全部类型</option>
          <option value="audio">声笺服务</option>
          <option value="dify">Dify</option>
          <option value="container">本地容器</option>
          <option value="systemd">WSL 服务</option>
          <option value="windows">Windows 服务</option>
        </select>
      </div>
    </header>
    <div class="service-workspace">
      <div class="service-list" data-role="service-list" aria-live="polite">
        <div class="service-list-empty">正在读取服务清单…</div>
      </div>
      <aside class="service-detail" data-role="service-detail">
        <div class="service-detail-empty">
          <span class="service-detail-empty-mark" aria-hidden="true"></span>
          <strong>选择一个服务</strong>
          <p>从左侧列表查看运行状态、资源指标和可执行操作。</p>
        </div>
      </aside>
    </div>
  </section>

  <div class="service-page-status" data-role="service-page-status" aria-live="polite"></div>
`;

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatBytes(value) {
  const bytes = Number(value) || 0;
  if (bytes <= 0) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let size = bytes;
  let index = 0;
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024;
    index += 1;
  }
  return `${size >= 10 || index === 0 ? size.toFixed(0) : size.toFixed(1)} ${units[index]}`;
}

function formatPercent(value) {
  const number = Number(value);
  return Number.isFinite(number) ? `${number.toFixed(number >= 10 ? 0 : 1)}%` : "—";
}

function formatDuration(seconds) {
  const value = Math.max(0, Number(seconds) || 0);
  if (!value) return "—";
  const days = Math.floor(value / 86400);
  const hours = Math.floor((value % 86400) / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  if (days) return `${days} 天 ${hours} 小时`;
  if (hours) return `${hours} 小时 ${minutes} 分`;
  return `${Math.max(1, minutes)} 分钟`;
}

function formatTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(date);
}

function serviceTone(service) {
  if (service?.protected) return "protected";
  return service?.status_tone || service?.status || "idle";
}

function serviceMatches(service, filters) {
  if (filters.platform !== "all" && service.platform !== filters.platform) return false;
  if (filters.category !== "all") {
    if (filters.category === "windows" && service.platform !== "windows") return false;
    if (filters.category !== "windows" && service.category !== filters.category) return false;
  }
  if (filters.status === "running" && service.status !== "running") return false;
  if (filters.status === "attention" && !["partial", "failed", "paused", "starting", "stopping"].includes(service.status)) {
    return false;
  }
  if (filters.status === "stopped" && !["stopped", "not-installed"].includes(service.status)) return false;
  if (filters.status === "protected" && !service.protected) return false;
  if (!filters.query) return true;
  const haystack = [
    service.name,
    service.description,
    service.id,
    service.group,
    service.subtype,
    ...(service.ports || []),
  ].join(" ").toLowerCase();
  return haystack.includes(filters.query);
}

function setText(root, role, value) {
  const element = root.querySelector(`[data-role="${role}"]`);
  if (element) element.textContent = value;
}

function setStatusLine(element, message, tone = "") {
  if (!element) return;
  element.textContent = message;
  element.dataset.tone = tone;
}

function metricRows(service) {
  const metrics = service?.metrics || {};
  const rows = [];
  if (Number.isFinite(Number(metrics.cpu_percent)) && Number(metrics.cpu_percent) > 0) {
    rows.push(["CPU", formatPercent(metrics.cpu_percent)]);
  }
  if (Number(metrics.memory_used_bytes) > 0 || Number(metrics.memory_bytes) > 0) {
    rows.push(["内存", formatBytes(metrics.memory_used_bytes || metrics.memory_bytes)]);
  }
  if (Number(metrics.memory_percent) > 0) rows.push(["内存占比", formatPercent(metrics.memory_percent)]);
  if (Number(metrics.pids) > 0) rows.push(["进程数", String(metrics.pids)]);
  if (Number(metrics.tasks) > 0) rows.push(["任务数", String(metrics.tasks)]);
  if (Number(metrics.containers_total) > 0) {
    rows.push(["容器", `${metrics.containers_running || 0} / ${metrics.containers_total}`]);
  }
  if (Number(metrics.uptime_seconds) > 0) rows.push(["运行时长", formatDuration(metrics.uptime_seconds)]);
  if (Number(metrics.cpu_seconds) > 0) rows.push(["CPU 时间", `${Number(metrics.cpu_seconds).toFixed(1)} 秒`]);
  if (Number(metrics.pid) > 0) rows.push(["PID", String(metrics.pid)]);
  return rows.slice(0, 6);
}

function metadataRows(service) {
  const metadata = service?.metadata || {};
  const labels = {
    unit: "服务单元",
    active_state: "systemd 状态",
    sub_state: "子状态",
    unit_file_state: "开机启动",
    fragment_path: "单元文件",
    started_at: "启动时间",
    pid: "PID",
    project: "项目",
    compose_file: "编排文件",
    service: "Compose 服务",
    container: "容器名称",
    image: "镜像",
    state: "状态",
    health: "健康检查",
    start_mode: "启动方式",
    path: "程序路径",
    service_name: "服务名",
    container_id: "容器 ID",
    command: "启动命令",
    created_at: "创建时间",
    running_for: "运行时长",
  };
  return Object.entries(metadata)
    .filter(([key, value]) => labels[key] && value !== "" && value !== null && value !== undefined)
    .map(([key, value]) => {
      if (Array.isArray(value)) return [labels[key], `${value.length} 项`];
      if (typeof value === "object") return null;
      return [labels[key], String(value)];
    })
    .filter(Boolean)
    .slice(0, 10);
}

function renderOverview(root, data) {
  const summary = data?.summary || {};
  const manager = data?.manager || {};
  const errors = (data?.sources || []).filter(source => source.error).map(source => source.label);
  const overview = root.querySelector('[data-role="service-overview"]');
  overview.dataset.tone = "online";
  setText(root, "manager-label", "管理端在线");
  setText(root, "service-count", String(summary.total || 0));
  setText(
    root,
    "manager-note",
    errors.length
      ? `管理端 v${manager.version || "—"} · ${errors.join("、")} 当前不可用`
      : `管理端 v${manager.version || "—"} · 最后检测 ${formatTime(data?.checked_at)}`,
  );
  setText(root, "stat-running", String(summary.running || 0));
  setText(root, "stat-stopped", String(summary.stopped || 0));
  setText(root, "stat-attention", String(summary.attention || 0));
  setText(root, "stat-protected", String(summary.protected || 0));
  const dify = (data?.services || []).find(service => service.id === "compose:docker");
  setText(root, "stat-dify", String(dify?.metrics?.containers_total || 0));
}

function setMeter(root, role, value) {
  const meter = root.querySelector(`[data-role="${role}"]`);
  if (!meter) return;
  const number = Math.max(0, Math.min(100, Number(value) || 0));
  meter.style.width = `${number}%`;
}

function renderMetrics(root, data) {
  const metrics = data?.metrics || {};
  const wsl = metrics.wsl || {};
  const memory = wsl.memory || {};
  const gpu = metrics.gpu || {};
  const windows = metrics.windows || {};
  const windowsMemory = windows.memory || {};

  setText(root, "metric-cpu", formatPercent(wsl.cpu_percent));
  setText(root, "metric-cpu-note", wsl.load?.length ? `负载 ${wsl.load.join(" / ")}` : "实时采样");
  setMeter(root, "meter-cpu", wsl.cpu_percent);

  setText(root, "metric-memory", formatPercent(memory.used_percent));
  setText(root, "metric-memory-note", `${formatBytes(memory.used_bytes)} / ${formatBytes(memory.total_bytes)}`);
  setMeter(root, "meter-memory", memory.used_percent);

  setText(root, "metric-gpu", gpu.devices?.length ? formatPercent(gpu.utilization_percent) : "—");
  setText(
    root,
    "metric-gpu-note",
    gpu.devices?.length
      ? `${formatBytes(gpu.memory_used_bytes)} / ${formatBytes(gpu.memory_total_bytes)} · ${Math.round(gpu.temperature_c || 0)}°C`
      : "未检测到 NVIDIA GPU",
  );
  setMeter(root, "meter-gpu", gpu.utilization_percent);

  const agent = data?.agent || {};
  if (agent.online) {
    setText(root, "metric-windows", formatPercent(windows.cpu_percent));
    setText(
      root,
      "metric-windows-note",
      `${formatBytes(windowsMemory.used_bytes)} / ${formatBytes(windowsMemory.total_bytes)}`,
    );
    setMeter(root, "meter-windows", windows.cpu_percent);
  } else {
    setText(root, "metric-windows", agent.installed ? "未运行" : "离线");
    setText(root, "metric-windows-note", agent.error || "安装 Agent 后可读取 Windows 指标");
    setMeter(root, "meter-windows", 0);
  }
}

function chartPath(points, getter) {
  if (!points.length) return "";
  const width = 720;
  const top = 20;
  const height = 120;
  return points.map((point, index) => {
    const x = points.length === 1 ? width : (index / (points.length - 1)) * width;
    const value = Math.max(0, Math.min(100, Number(getter(point)) || 0));
    const y = top + ((100 - value) / 100) * height;
    return `${index ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`;
  }).join(" ");
}

function renderTrend(root, points) {
  const values = Array.isArray(points) ? points : [];
  const cpu = root.querySelector('[data-role="chart-cpu"]');
  const memory = root.querySelector('[data-role="chart-memory"]');
  const gpu = root.querySelector('[data-role="chart-gpu"]');
  const area = root.querySelector('[data-role="chart-area"]');
  const empty = root.querySelector('[data-role="chart-empty"]');
  const cpuPath = chartPath(values, point => point.wsl?.cpu_percent);
  const memoryPath = chartPath(values, point => point.wsl?.memory?.used_percent);
  const gpuPath = chartPath(values, point => point.gpu?.utilization_percent);
  const areaPath = cpuPath ? `${cpuPath} L720 140 L0 140 Z` : "";
  cpu?.setAttribute("d", cpuPath);
  memory?.setAttribute("d", memoryPath);
  gpu?.setAttribute("d", gpuPath);
  area?.setAttribute("d", areaPath);
  if (empty) empty.hidden = values.length > 0;
}

function renderAgent(root, data) {
  const agent = data?.agent || {};
  const panel = root.querySelector('[data-role="agent-panel"]');
  const actions = root.querySelector('[data-role="agent-actions"]');
  if (!panel || !actions) return;
  panel.dataset.tone = agent.online ? "online" : agent.installed ? "warning" : "idle";
  if (agent.online) {
    setText(root, "agent-title", "Windows Agent 在线");
    setText(
      root,
      "agent-note",
      `127.0.0.1:${agent.port || 8012} · ${agent.summary?.total || (agent.services || []).length} 项 Windows 服务可读取`,
    );
    actions.innerHTML = `
      <button class="mini" type="button" data-agent-action="stop">停止</button>
      <button class="mini" type="button" data-agent-action="restart">重启</button>
      <button class="mini" type="button" data-agent-action="install">重新安装</button>
      <button class="mini is-quiet-danger" type="button" data-agent-action="uninstall">卸载</button>
    `;
  } else if (agent.installed) {
    setText(root, "agent-title", "Agent 已安装但未连接");
    setText(root, "agent-note", agent.error || "Windows 计划任务存在，但本机 8012 端口暂时不可用。");
    actions.innerHTML = `
      <button class="mini" type="button" data-agent-action="start">启动</button>
      <button class="mini" type="button" data-agent-action="restart">重启</button>
      <button class="mini" type="button" data-agent-action="install">重新安装</button>
      <button class="mini is-quiet-danger" type="button" data-agent-action="uninstall">卸载</button>
    `;
  } else {
    setText(root, "agent-title", "尚未安装");
    setText(root, "agent-note", agent.error || "安装后可集中管理 Windows 服务并读取系统指标。");
    actions.innerHTML = `<button class="mini service-agent-install" type="button" data-agent-action="install">安装 Agent</button>`;
  }
}

function filteredServices(data, filters) {
  return (data?.services || []).filter(service => serviceMatches(service, filters));
}

function renderServiceList(root, services) {
  const list = root.querySelector('[data-role="service-list"]');
  if (!list) return;
  setText(root, "visible-count", String(services.length));
  if (!services.length) {
    list.innerHTML = `
      <div class="service-list-empty">
        <strong>没有匹配的服务</strong>
        <p>调整搜索词或状态筛选后再试。</p>
      </div>
    `;
    return;
  }
  list.innerHTML = services.map(service => {
    const selected = service.id === root.dataset.selectedService;
    const tone = serviceTone(service);
    const tags = [
      PLATFORM_LABELS[service.platform] || service.platform,
      KIND_LABELS[service.kind] || service.kind,
      CATEGORY_LABELS[service.category] || service.category,
      service.protected ? "只读" : "",
    ].filter(Boolean);
    const memory = service.metrics?.memory_used_bytes || service.metrics?.memory_bytes;
    const metric = service.metrics?.cpu_percent
      ? `${formatPercent(service.metrics.cpu_percent)} CPU`
      : memory
        ? formatBytes(memory)
        : service.ports?.length
          ? `:${service.ports[0]}`
          : "";
    return `
      <button class="service-row${selected ? " is-selected" : ""}" type="button"
        data-service-id="${escapeHtml(service.id)}" data-tone="${escapeHtml(tone)}">
        <span class="service-row-marker" aria-hidden="true"></span>
        <span class="service-row-main">
          <strong>${escapeHtml(service.name || service.id)}</strong>
          <small>${escapeHtml(service.description || service.id)}</small>
          <span class="service-row-tags">${tags.map(tag => `<i>${escapeHtml(tag)}</i>`).join("")}</span>
        </span>
        <span class="service-row-side">
          <span class="service-status-badge" data-tone="${escapeHtml(tone)}">${escapeHtml(STATUS_LABELS[service.status] || service.status_label || "未知")}</span>
          <small>${escapeHtml(metric)}</small>
        </span>
      </button>
    `;
  }).join("");
}

function renderServiceDetail(root, service, notice) {
  const detail = root.querySelector('[data-role="service-detail"]');
  if (!detail) return;
  if (!service) {
    detail.innerHTML = `
      <div class="service-detail-empty">
        <span class="service-detail-empty-mark" aria-hidden="true"></span>
        <strong>选择一个服务</strong>
        <p>从左侧列表查看运行状态、资源指标和可执行操作。</p>
      </div>
    `;
    return;
  }
  const tone = serviceTone(service);
  const actions = (service.available_actions || []).map(action => {
    const style = action === "restart"
      ? "btn btn-light"
      : action === "uninstall"
        ? "btn btn-danger-soft"
        : action === "start" || action === "install"
          ? "btn btn-primary"
          : "btn btn-light";
    return `<button class="${style}" type="button" data-service-action="${escapeHtml(action)}" data-service-id="${escapeHtml(service.id)}">${escapeHtml(ACTION_LABELS[action] || action)}</button>`;
  }).join("");
  const metrics = metricRows(service);
  const metadata = metadataRows(service);
  const endpoints = (service.endpoints || []).map(endpoint => `
    <a href="${escapeHtml(endpoint.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(endpoint.label || endpoint.url)}<span>${escapeHtml(endpoint.url)}</span></a>
  `).join("");
  const protectedNote = service.protected
    ? `<div class="service-protected-note"><strong>受保护服务</strong><p>${escapeHtml(service.protected_reason || "仅允许查看状态。")}</p></div>`
    : "";
  const noActions = !actions && !service.protected
    ? `<p class="service-no-actions">当前状态没有可执行操作。</p>`
    : "";
  detail.innerHTML = `
    <div class="service-detail-head">
      <div>
        <span class="service-status-badge" data-tone="${escapeHtml(tone)}">${escapeHtml(service.status_label || STATUS_LABELS[service.status] || "未知")}</span>
        <h3>${escapeHtml(service.name || service.id)}</h3>
        <p>${escapeHtml(service.description || "")}</p>
      </div>
      <span class="service-detail-kind">${escapeHtml(KIND_LABELS[service.kind] || service.kind || "")}</span>
    </div>
    <code class="service-detail-id">${escapeHtml(service.id)}</code>
    <div class="service-detail-actions">${actions || `<span class="service-readonly-label">${service.protected ? "只读" : "无可用操作"}</span>`}</div>
    ${noActions}
    ${protectedNote}
    ${metrics.length ? `
      <div class="service-detail-metrics">
        ${metrics.map(([label, value]) => `<div><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`).join("")}
      </div>
    ` : ""}
    ${endpoints ? `<div class="service-endpoints"><span class="settings-label">访问入口</span>${endpoints}</div>` : ""}
    ${metadata.length ? `
      <details class="service-metadata">
        <summary>运行详情</summary>
        <dl>${metadata.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join("")}</dl>
      </details>
    ` : ""}
    <div class="service-detail-status" data-role="service-detail-status" data-tone="${escapeHtml(notice?.tone || "")}" aria-live="polite">${escapeHtml(notice?.message || "")}</div>
  `;
}

async function managerRequest(path, { method = "GET", body = null } = {}) {
  // 主工作台通过 8010 的同源代理访问管理端；独立页直接访问 8011。
  const endpoint = !managerIsStandalone && path.startsWith("/api/metrics")
    ? `/api/services${path.slice("/api".length)}`
    : path;
  const response = await fetch(endpoint, {
    method,
    cache: "no-store",
    headers: {
      "X-Service-Manager": "1",
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    throw new Error(payload?.detail || `服务管理请求失败（${response.status}）`);
  }
  return payload && typeof payload === "object" ? payload : {};
}

export function initServiceControl({ standalone = false } = {}) {
  const root = $('[data-role="service-manager"]');
  if (!root) return;
  managerIsStandalone = standalone;
  root.innerHTML = SHELL;
  const view = document.getElementById(VIEW_ID);
  const searchInput = root.querySelector('[data-role="service-search"]');
  const platformFilter = root.querySelector('[data-role="filter-platform"]');
  const statusFilter = root.querySelector('[data-role="filter-status"]');
  const categoryFilter = root.querySelector('[data-role="filter-category"]');
  const refreshButton = root.querySelector('[data-role="refresh"]');
  const pageStatus = root.querySelector('[data-role="service-page-status"]');

  const state = {
    data: null,
    history: [],
    selectedId: null,
    busy: false,
    offline: false,
    notice: null,
    filters: { query: "", platform: "wsl", status: "all", category: "all" },
  };

  const isActive = () => standalone || !view?.hidden;
  const visibleServices = () => filteredServices(state.data, state.filters);

  const render = () => {
    if (!state.data) return;
    const services = visibleServices();
    if (!services.some(service => service.id === state.selectedId)) {
      state.selectedId = services[0]?.id || null;
    }
    root.dataset.selectedService = state.selectedId || "";
    root.dataset.busy = state.busy ? "true" : "false";
    root.dataset.offline = "false";
    renderOverview(root, state.data);
    renderMetrics(root, state.data);
    renderTrend(root, state.history);
    renderAgent(root, state.data);
    renderServiceList(root, services);
    const selected = (state.data.services || []).find(service => service.id === state.selectedId) || null;
    renderServiceDetail(root, selected, state.notice);
    if (state.busy) disableButtons();
  };

  const setBusy = busy => {
    state.busy = busy;
    root.dataset.busy = busy ? "true" : "false";
    if (busy) disableButtons();
    else root.querySelectorAll("button").forEach(button => { button.disabled = false; });
  };

  const disableButtons = () => {
    root.querySelectorAll("button").forEach(button => { button.disabled = true; });
  };

  const renderOffline = error => {
    state.offline = true;
    root.dataset.offline = "true";
    const overview = root.querySelector('[data-role="service-overview"]');
    overview.dataset.tone = "offline";
    setText(root, "manager-label", "管理端未连接");
    setText(root, "service-count", "—");
    setText(root, "manager-note", error?.message || "8011 管理端暂不可用。");
    setText(root, "stat-running", "—");
    setText(root, "stat-stopped", "—");
    setText(root, "stat-attention", "—");
    setText(root, "stat-protected", "—");
    setText(root, "stat-dify", "—");
    const list = root.querySelector('[data-role="service-list"]');
    list.innerHTML = `
      <div class="service-list-empty">
        <strong>无法读取服务清单</strong>
        <p>${escapeHtml(error?.message || "请确认本机 8011 管理端正在运行。")}</p>
        <a href="http://localhost:8011/" target="_blank" rel="noopener noreferrer">打开独立管理页</a>
      </div>
    `;
    const detail = root.querySelector('[data-role="service-detail"]');
    detail.innerHTML = `
      <div class="service-detail-empty">
        <span class="service-detail-empty-mark" aria-hidden="true"></span>
        <strong>管理端离线</strong>
        <p>音频服务停止时，独立管理页仍可用于重新启动服务。</p>
      </div>
    `;
    setText(root, "metric-cpu", "—");
    setText(root, "metric-memory", "—");
    setText(root, "metric-gpu", "—");
    setText(root, "metric-windows", "—");
    setStatusLine(pageStatus, error?.message || "服务管理端不可用。", "error");
    renderAgent(root, {
      agent: { installed: false, online: false, error: "管理端离线，Agent 操作已暂停。" },
    });
    root.querySelectorAll('[data-agent-action]').forEach(button => { button.disabled = true; });
  };

  const refresh = async ({ quiet = false } = {}) => {
    if (state.busy || !isActive()) return;
    if (!quiet) {
      refreshButton.disabled = true;
      setStatusLine(pageStatus, "正在刷新 WSL 与 Windows 服务状态…");
    }
    try {
      const [dashboard, historyPayload] = await Promise.all([
        managerRequest("/api/services"),
        managerRequest("/api/metrics/history?minutes=30&max_points=120").catch(() => ({ points: [] })),
      ]);
      state.data = dashboard;
      state.offline = false;
      state.history = Array.isArray(historyPayload?.points) ? historyPayload.points : [];
      render();
      if (!quiet) {
        setStatusLine(pageStatus, `状态已更新 · ${formatTime(dashboard.checked_at)}`, "success");
      }
    } catch (error) {
      renderOffline(error);
    } finally {
      refreshButton.disabled = false;
    }
  };

  const confirmAction = (service, action) => {
    if (!["stop", "restart", "uninstall"].includes(action)) return true;
    const verb = ACTION_LABELS[action] || action;
    return window.confirm(`确认${verb}“${service.name || service.id}”吗？\n\n操作将在本机执行，结果会显示在当前页面。`);
  };

  const executeServiceAction = async (service, action) => {
    if (!service || state.busy || state.offline) return;
    if (!confirmAction(service, action)) return;
    const label = ACTION_LABELS[action] || action;
    setBusy(true);
    setStatusLine(pageStatus, `正在${label}“${service.name || service.id}”…`);
    state.notice = { message: `${label}请求已提交，正在等待结果。`, tone: "" };
    renderServiceDetail(root, service, state.notice);
    try {
      const payload = await managerRequest("/api/services/action", {
        method: "POST",
        body: { service_id: service.id, action },
      });
      state.notice = { message: payload.message || `${label}操作已完成。`, tone: "success" };
      if (payload.service) {
        const index = state.data.services.findIndex(item => item.id === payload.service.id);
        if (index >= 0) state.data.services[index] = payload.service;
      }
      setStatusLine(pageStatus, state.notice.message, "success");
    } catch (error) {
      state.notice = { message: error.message, tone: "error" };
      setStatusLine(pageStatus, error.message, "error");
    } finally {
      setBusy(false);
      if (!state.offline) await refresh({ quiet: true });
      else renderServiceDetail(root, service, state.notice);
    }
  };

  const createAgentActionHandler = action => async () => {
    if (state.busy || state.offline) return;
    const confirmations = {
      stop: "确认暂时停止 Windows Agent？Windows 服务将变为只读，直到重新启动。",
      restart: "确认重启 Windows Agent？",
      uninstall: "确认卸载 Windows Agent？该操作需要 Windows UAC 确认，并会移除本机服务扫描能力。",
      install: "安装或重新安装 Windows Agent 需要一次 Windows UAC 确认，是否继续？",
    };
    if (confirmations[action] && !window.confirm(confirmations[action])) return;
    setBusy(true);
    setStatusLine(pageStatus, action === "install" ? "等待 Windows UAC 确认…" : "正在更新 Windows Agent…");
    try {
      const endpoint = `/api/agent/${action}`;
      const payload = await managerRequest(endpoint, { method: "POST", body: {} });
      const message = payload?.message || "Windows Agent 操作已完成。";
      setStatusLine(pageStatus, message, "success");
      state.busy = false;
      if (payload?.dashboard) {
        state.data = payload.dashboard;
        state.notice = { message, tone: "success" };
        render();
      } else {
        await refresh({ quiet: true });
      }
    } catch (error) {
      setStatusLine(pageStatus, error.message, "error");
    } finally {
      setBusy(false);
    }
  };

  root.addEventListener("click", event => {
    const serviceRow = event.target.closest("[data-service-id].service-row");
    if (serviceRow) {
      state.selectedId = serviceRow.dataset.serviceId;
      root.dataset.selectedService = state.selectedId;
      renderServiceList(root, visibleServices());
      const service = (state.data?.services || []).find(item => item.id === state.selectedId);
      renderServiceDetail(root, service, state.notice);
      return;
    }
    const serviceAction = event.target.closest("[data-service-action]");
    if (serviceAction) {
      const service = (state.data?.services || []).find(item => item.id === serviceAction.dataset.serviceId);
      executeServiceAction(service, serviceAction.dataset.serviceAction);
      return;
    }
    const agentAction = event.target.closest("[data-agent-action]");
    if (agentAction) {
      createAgentActionHandler(agentAction.dataset.agentAction)();
    }
  });

  refreshButton?.addEventListener("click", () => refresh());
  searchInput?.addEventListener("input", () => {
    state.filters.query = searchInput.value.trim().toLowerCase();
    render();
  });
  platformFilter?.addEventListener("change", () => {
    state.filters.platform = platformFilter.value;
    render();
  });
  statusFilter?.addEventListener("change", () => {
    state.filters.status = statusFilter.value;
    render();
  });
  categoryFilter?.addEventListener("change", () => {
    state.filters.category = categoryFilter.value;
    render();
  });

  window.addEventListener("view:changed", event => {
    if (event.detail?.viewId === VIEW_ID) refresh({ quiet: true });
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && isActive()) refresh({ quiet: true });
  });
  window.setInterval(() => {
    if (!document.hidden && isActive() && !state.busy) refresh({ quiet: true });
  }, 8000);

  if (isActive()) refresh();
}
