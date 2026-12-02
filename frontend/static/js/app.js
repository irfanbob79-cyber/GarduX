function garduxCockpit() {
  return {
    unlocked: false,
    stealth: false,
    lockMsg: "",
    lockWidget: null,
    lang: "id",
    activeTab: "overview",
    wsConnected: false,
    ws: null,

    serverName: "GarduX",
    serverMode: "generic",
    demoMode: false,

    host: {
      hostname: "-", os: "-", architecture: "-", cpu_model: "-",
      cpu_percent: 0, cpu_cores: 0, cpu_cores_physical: 0, cpu_freq_mhz: null,
      ram_percent: 0, ram_used_mb: 0, ram_total_mb: 0, ram_used_gb: 0, ram_total_gb: 0,
      swap_percent: 0, swap_used_gb: 0, swap_total_gb: 0,
      io_delay: 0, load_1m: 0, load_5m: 0, load_15m: 0,
      uptime_seconds: 0, boot_time: "-", processes_count: 0, ip_addresses: [],
      rx_mbps: 0, tx_mbps: 0,
      ping_ms: null, storage_pools: [], services: [],
      thermal: { available: false, cpu_package_c: null, cores_c: [], motherboard_c: null, fans_rpm: [] }
    },
    power: {
      current_watt: 0, today_kwh: 0, today_cost: 0, month_kwh: 0, month_cost: 0,
      currency: "IDR", currency_symbol: "Rp", tariff_per_kwh: 1444.7
    },
    webs: [],
    websSummary: { online: 0, down: 0, total: 0 },
    guestsSummary: { running: 0, stopped: 0, total: 0 },

    historyLabels: [],
    historyTemps: [],
    historyWatts: [],

    energySummary: {
      daily_history: [], weekly_history: [], monthly_history: [],
      yesterday_kwh: 0, yesterday_cost: 0, week_kwh: 0, week_cost: 0,
      projected_30d_kwh: 0, projected_30d_cost: 0,
      filtered_total_kwh: 0, filtered_total_cost: 0
    },
    energyViewMode: "daily",
    energyFilter: { start_date: "", end_date: "" },
    disks: [],
    blockDevices: [],
    guests: [],
    guestsEnabled: false,
    alerts: [],
    authAttempts: [],
    settingsForm: {},
    toastMsg: "",

    t(key) {
      return window.garduxTranslate(this.lang, key);
    },

    formatUptime(sec) {
      const d = Math.floor(sec / 86400);
      const h = Math.floor((sec % 86400) / 3600);
      const m = Math.floor((sec % 3600) / 60);
      return `${d}d ${h}h ${m}m`;
    },

    formatMoney(val) {
      const sym = this.power.currency_symbol || "Rp";
      return `${sym} ${Number(val || 0).toLocaleString("id-ID", { maximumFractionDigits: 2 })}`;
    },

    showToast(msg) {
      this.toastMsg = msg;
      setTimeout(() => { this.toastMsg = ""; }, 3500);
    },

    async init() {
      const st = await (await fetch("/api/auth/status")).json();
      if (!st.setup_completed) {
        window.location.href = "/setup";
        return;
      }

      const setupSt = await (await fetch("/api/setup/status")).json();
      this.lang = setupSt.language || "id";
      this.demoMode = setupSt.demo_mode;
      this.unlocked = st.authenticated;

      const svg = document.getElementById("lockSvg");
      this.lockWidget = new window.PatternLock(svg, {
        onTooShort: () => { this.lockMsg = this.t("pattern_too_short"); },
        onComplete: async (pat) => {
          const r = await fetch("/api/auth/verify", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ pattern: pat })
          });
          if (r.ok) {
            this.unlocked = true;
            this.lockMsg = "";
            await this.onUnlocked();
          } else {
            const d = await r.json();
            this.lockMsg = d.detail || "Invalid pattern";
            this.lockWidget.triggerError();
          }
        }
      });

      if (this.unlocked) {
        await this.onUnlocked();
      }
    },

    async onUnlocked() {
      this.$nextTick(() => {
        window.GarduXCharts.initGauge("gaugeCpu", this.t("cpu_usage"), "%", 100, "#38bdf8");
        window.GarduXCharts.initGauge("gaugeRam", this.t("ram_usage"), "%", 100, "#10b981");
        window.GarduXCharts.initGauge("gaugeIo", this.t("io_delay"), "%", 100, "#a855f7");
        window.GarduXCharts.initGauge("gaugeTemp", this.t("cpu_temp"), "°C", 100, "#f59e0b");
        window.GarduXCharts.initThermalPowerChart("thermalPowerChart");
        window.GarduXCharts.initEnergyBarChart("energyBarChart");
      });

      await this.loadInitialData();
      this.connectWebSocket();
    },

    async loadInitialData() {
      try {
        const [histR, energyR, disksR, guestsR, alertsR, settingsR] = await Promise.all([
          fetch("/api/history/metrics?range=24h"),
          fetch("/api/energy/summary"),
          fetch("/api/hardware/disks"),
          fetch("/api/proxmox/guests"),
          fetch("/api/alerts/logs"),
          fetch("/api/settings")
        ]);

        if (histR.ok) {
          const h = await histR.json();
          const pts = (h.points || []).slice(-60);
          this.historyLabels = pts.map((p) => (p.recorded_at || "").slice(11, 16));
          this.historyTemps = pts.map((p) => p.cpu_temp_c ?? 0);
          this.historyWatts = pts.map((p) => p.power_watt ?? 0);
          window.GarduXCharts.updateThermalPowerChart("thermalPowerChart", this.historyLabels, this.historyTemps, this.historyWatts);
        }
        if (energyR.ok) {
          this.energySummary = await energyR.json();
          this.updateEnergyChartAndView();
        }
        if (disksR.ok) {
          const dJson = await disksR.json();
          this.disks = dJson.disks || [];
          this.blockDevices = dJson.block_devices || [];
        }
        if (guestsR.ok) {
          const g = await guestsR.json();
          this.guestsEnabled = g.enabled;
          this.guests = g.guests || [];
        }
        if (alertsR.ok) {
          const a = await alertsR.json();
          this.alerts = a.alerts || [];
          this.authAttempts = a.auth_attempts || [];
        }
        if (settingsR.ok) {
          this.settingsForm = (await settingsR.json()).settings || {};
        }
      } catch (e) {
        console.error(e);
      }
    },

    connectWebSocket() {
      if (this.ws) {
        this.ws.close();
      }
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      this.ws = new WebSocket(`${proto}//${window.location.host}/ws/metrics`);

      this.ws.onopen = () => { this.wsConnected = true; };
      this.ws.onclose = () => {
        this.wsConnected = false;
        if (this.unlocked) {
          setTimeout(() => this.connectWebSocket(), 3000);
        }
      };
      this.ws.onmessage = (evt) => {
        const data = JSON.parse(evt.data);
        if (data.type === "ping") return;
        if (data.type === "metrics") {
          this.serverName = data.server_name;
          this.serverMode = data.server_mode;
          this.demoMode = data.demo_mode;
          this.host = data.host;
          this.power = data.power;
          this.webs = data.webs || [];
          this.websSummary = data.webs_summary || { online: 0, down: 0, total: 0 };
          this.guestsSummary = data.guests_summary || { running: 0, stopped: 0, total: 0 };

          window.GarduXCharts.updateGauge("gaugeCpu", this.host.cpu_percent, this.t("cpu_usage"));
          window.GarduXCharts.updateGauge("gaugeRam", this.host.ram_percent, this.t("ram_usage"));
          window.GarduXCharts.updateGauge("gaugeIo", this.host.io_delay, this.t("io_delay"));
          window.GarduXCharts.updateGauge("gaugeTemp", this.host.thermal?.cpu_package_c ?? 0, this.t("cpu_temp"));

          const nowLbl = new Date().toTimeString().slice(0, 8);
          this.historyLabels.push(nowLbl);
          this.historyTemps.push(this.host.thermal?.cpu_package_c ?? 0);
          this.historyWatts.push(this.power.current_watt ?? 0);
          if (this.historyLabels.length > 60) {
            this.historyLabels.shift();
            this.historyTemps.shift();
            this.historyWatts.shift();
          }
          if (this.activeTab === "overview") {
            window.GarduXCharts.updateThermalPowerChart("thermalPowerChart", this.historyLabels, this.historyTemps, this.historyWatts);
          }
        }
      };
    },

    switchTab(tab) {
      this.activeTab = tab;
      this.$nextTick(() => window.GarduXCharts.resizeAll());
      if (tab === "energy") {
        this.refreshEnergySummary();
      }
    },

    async refreshEnergySummary() {
      try {
        const params = new URLSearchParams();
        if (this.energyFilter.start_date) params.set("start_date", this.energyFilter.start_date);
        if (this.energyFilter.end_date) params.set("end_date", this.energyFilter.end_date);
        const qs = params.toString() ? `?${params.toString()}` : "";
        const energyR = await fetch(`/api/energy/summary${qs}`);
        if (energyR.ok) {
          this.energySummary = await energyR.json();
          this.updateEnergyChartAndView();
        }
      } catch (e) {
        console.error(e);
      }
    },

    setEnergyViewMode(mode) {
      this.energyViewMode = mode;
      this.updateEnergyChartAndView();
    },

    resetEnergyFilter() {
      this.energyFilter.start_date = "";
      this.energyFilter.end_date = "";
      this.refreshEnergySummary();
    },

    getEnergyRows() {
      if (this.energyViewMode === "weekly") return this.energySummary.weekly_history || [];
      if (this.energyViewMode === "monthly") return this.energySummary.monthly_history || [];
      return (this.energySummary.daily_history || []).map((d) => ({ ...d, period: d.date }));
    },

    getEnergyExportUrl() {
      const params = new URLSearchParams();
      if (this.energyFilter.start_date) params.set("start_date", this.energyFilter.start_date);
      if (this.energyFilter.end_date) params.set("end_date", this.energyFilter.end_date);
      const qs = params.toString() ? `?${params.toString()}` : "";
      return `/api/energy/export.csv${qs}`;
    },

    updateEnergyChartAndView() {
      const rows = this.getEnergyRows();
      const labels = rows.map((r) => this.energyViewMode === "daily" ? (r.period || "").slice(5) : r.period);
      const vals = rows.map((r) => r.total_kwh);
      window.GarduXCharts.updateEnergyBarChart("energyBarChart", labels, vals);
    },

    async toggleLanguage() {
      this.lang = this.lang === "id" ? "en" : "id";
      await fetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ updates: { language: this.lang } })
      });
    },

    async lockNow() {
      await fetch("/api/auth/logout", { method: "POST" });
      this.unlocked = false;
      this.ws?.close();
      this.lockWidget?.reset();
    },

    async syncWebsNow() {
      const r = await fetch("/api/services/webs/sync", { method: "POST" });
      if (r.ok) {
        const d = await r.json();
        this.webs = d.webs || [];
        this.showToast(`Synced ${d.count} Cloudflare web services`);
      }
    },

    async restartWebTarget(w) {
      if (!confirm(`Restart ${w.hostname} (${w.location})?`)) return;
      let r;
      if (w.source_type === "docker") {
        r = await fetch(`/api/docker/container/${w.source_id}/restart`, { method: "POST" });
      } else if (w.source_type === "proxmox_lxc" || w.source_type === "proxmox_vm") {
        const gtype = w.source_type === "proxmox_lxc" ? "lxc" : "qemu";
        r = await fetch(`/api/proxmox/guest/${gtype}/${w.source_id}/reboot`, { method: "POST" });
      }
      if (r && r.ok) this.showToast(`Restart triggered for ${w.hostname}`);
      else this.showToast("Restart failed or unsupported target");
    },

    async controlGuest(g, action) {
      if (!confirm(`${action.toUpperCase()} ${g.type.toUpperCase()} ${g.vmid} (${g.name})?`)) return;
      const r = await fetch(`/api/proxmox/guest/${g.type}/${g.vmid}/${action}`, { method: "POST" });
      if (r.ok) {
        this.showToast(`${action.toUpperCase()} sent to ${g.name}`);
        const gr = await fetch("/api/proxmox/guests");
        if (gr.ok) this.guests = (await gr.json()).guests || [];
      } else {
        this.showToast("Proxmox action failed");
      }
    },

    async saveSettings(subsetKeys = null) {
      const updates = {};
      const keys = subsetKeys || Object.keys(this.settingsForm);
      for (const k of keys) {
        if (this.settingsForm[k] !== undefined) updates[k] = this.settingsForm[k];
      }
      const r = await fetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ updates })
      });
      if (r.ok) {
        this.showToast("Settings saved");
        await this.loadInitialData();
      }
    },

    async testTelegram() {
      const r = await fetch("/api/alerts/test-telegram", { method: "POST" });
      if (r.ok) this.showToast("Telegram test alert sent!");
      else {
        const e = await r.json();
        this.showToast(e.detail || "Telegram test failed");
      }
    }
  };
}
window.garduxCockpit = garduxCockpit;
