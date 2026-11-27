window.GarduXCharts = {
  instances: {},

  initGauge(id, title, unit, maxVal = 100, color = "#38bdf8") {
    const el = document.getElementById(id);
    if (!el || typeof echarts === "undefined") return;
    if (this.instances[id]) this.instances[id].dispose();
    const chart = echarts.init(el, null, { renderer: "svg" });
    chart.setOption({
      series: [{
        type: "gauge",
        startAngle: 200,
        endAngle: -20,
        min: 0,
        max: maxVal,
        splitNumber: 4,
        progress: { show: true, width: 10, itemStyle: { color } },
        pointer: { show: false },
        axisLine: { lineStyle: { width: 10, color: [[1, "rgba(148,163,184,0.15)"]] } },
        axisTick: { show: false },
        splitLine: { show: false },
        axisLabel: { show: false },
        title: { offsetCenter: [0, "58%"], fontSize: 11, color: "#94a3b8" },
        detail: {
          valueAnimation: true,
          offsetCenter: [0, "5%"],
          fontSize: 22,
          fontWeight: 700,
          color: "#f1f5f9",
          formatter: `{value}${unit}`
        },
        data: [{ value: 0, name: title }]
      }]
    });
    this.instances[id] = chart;
  },

  updateGauge(id, val, title) {
    const chart = this.instances[id];
    if (!chart) return;
    const safeVal = val === null || val === undefined ? 0 : Number(val);
    chart.setOption({
      series: [{ data: [{ value: safeVal, name: title }] }]
    });
  },

  initThermalPowerChart(id) {
    const el = document.getElementById(id);
    if (!el || typeof echarts === "undefined") return;
    if (this.instances[id]) this.instances[id].dispose();
    const chart = echarts.init(el);
    chart.setOption({
      backgroundColor: "transparent",
      tooltip: { trigger: "axis" },
      legend: { data: ["CPU Temp (°C)", "Power (W)"], textStyle: { color: "#cbd5e1", fontSize: 11 }, top: 0 },
      grid: { left: 42, right: 42, top: 34, bottom: 26 },
      xAxis: { type: "category", data: [], axisLabel: { color: "#64748b", fontSize: 10 }, axisLine: { lineStyle: { color: "#1e293b" } } },
      yAxis: [
        { type: "value", name: "°C", nameTextStyle: { color: "#f59e0b" }, axisLabel: { color: "#94a3b8", fontSize: 10 }, splitLine: { lineStyle: { color: "rgba(148,163,184,0.08)" } } },
        { type: "value", name: "W", nameTextStyle: { color: "#38bdf8" }, axisLabel: { color: "#94a3b8", fontSize: 10 }, splitLine: { show: false } }
      ],
      series: [
        { name: "CPU Temp (°C)", type: "line", smooth: true, showSymbol: false, yAxisIndex: 0, lineStyle: { color: "#f59e0b", width: 2 }, areaStyle: { color: "rgba(245,158,11,0.12)" }, data: [] },
        { name: "Power (W)", type: "line", smooth: true, showSymbol: false, yAxisIndex: 1, lineStyle: { color: "#38bdf8", width: 2 }, areaStyle: { color: "rgba(56,189,248,0.12)" }, data: [] }
      ]
    });
    this.instances[id] = chart;
  },

  updateThermalPowerChart(id, labels, temps, watts) {
    const chart = this.instances[id];
    if (!chart) return;
    chart.setOption({
      xAxis: { data: labels },
      series: [{ data: temps }, { data: watts }]
    });
  },

  initEnergyBarChart(id) {
    const el = document.getElementById(id);
    if (!el || typeof echarts === "undefined") return;
    if (this.instances[id]) this.instances[id].dispose();
    const chart = echarts.init(el);
    chart.setOption({
      tooltip: { trigger: "axis" },
      grid: { left: 45, right: 20, top: 20, bottom: 28 },
      xAxis: { type: "category", data: [], axisLabel: { color: "#64748b", fontSize: 10 } },
      yAxis: { type: "value", axisLabel: { color: "#94a3b8", fontSize: 10 }, splitLine: { lineStyle: { color: "rgba(148,163,184,0.08)" } } },
      series: [{ name: "kWh", type: "bar", itemStyle: { color: "#10b981", borderRadius: [4, 4, 0, 0] }, data: [] }]
    });
    this.instances[id] = chart;
  },

  updateEnergyBarChart(id, dates, kwhs) {
    const chart = this.instances[id];
    if (!chart) return;
    chart.setOption({
      xAxis: { data: dates },
      series: [{ data: kwhs }]
    });
  },

  resizeAll() {
    Object.values(this.instances).forEach((c) => c && c.resize());
  }
};

window.addEventListener("resize", () => window.GarduXCharts.resizeAll());
