/**
 * Interactive 3x3 SVG Pattern Lock (Touch + Mouse + Stealth Mode)
 */
class PatternLock {
  constructor(svgEl, options = {}) {
    this.svg = svgEl;
    this.minNodes = options.minNodes || 5;
    this.stealth = Boolean(options.stealth);
    this.onComplete = options.onComplete || (() => {});
    this.onTooShort = options.onTooShort || (() => {});

    this.coords = [
      { id: 1, x: 50, y: 50 },
      { id: 2, x: 140, y: 50 },
      { id: 3, x: 230, y: 50 },
      { id: 4, x: 50, y: 140 },
      { id: 5, x: 140, y: 140 },
      { id: 6, x: 230, y: 140 },
      { id: 7, x: 50, y: 230 },
      { id: 8, x: 140, y: 230 },
      { id: 9, x: 230, y: 230 }
    ];

    this.selected = [];
    this.drawing = false;
    this.pointerPos = null;
    this.errorState = false;

    this._renderBase();
    this._bindEvents();
  }

  setStealth(enabled) {
    this.stealth = Boolean(enabled);
    this._redraw();
  }

  triggerError() {
    this.errorState = true;
    this.svg.classList.remove("shake-error");
    void this.svg.offsetWidth;
    this.svg.classList.add("shake-error");
    this._redraw();
    setTimeout(() => {
      this.errorState = false;
      this.reset();
    }, 550);
  }

  reset() {
    this.selected = [];
    this.drawing = false;
    this.pointerPos = null;
    this._redraw();
  }

  _renderBase() {
    this.svg.setAttribute("viewBox", "0 0 280 280");
    this.svg.innerHTML = `
      <g class="pl-lines"></g>
      <g class="pl-nodes"></g>
    `;
    this.linesGroup = this.svg.querySelector(".pl-lines");
    this.nodesGroup = this.svg.querySelector(".pl-nodes");
    this._redraw();
  }

  _getSvgPoint(evt) {
    const rect = this.svg.getBoundingClientRect();
    const scaleX = 280 / rect.width;
    const scaleY = 280 / rect.height;
    return {
      x: (evt.clientX - rect.left) * scaleX,
      y: (evt.clientY - rect.top) * scaleY
    };
  }

  _hitTest(pt) {
    for (const c of this.coords) {
      const dx = pt.x - c.x;
      const dy = pt.y - c.y;
      if (Math.hypot(dx, dy) <= 26) {
        return c;
      }
    }
    return null;
  }

  _bindEvents() {
    this.svg.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      this.svg.setPointerCapture(e.pointerId);
      this.errorState = false;
      this.selected = [];
      this.drawing = true;
      const pt = this._getSvgPoint(e);
      this.pointerPos = pt;
      const hit = this._hitTest(pt);
      if (hit) this.selected.push(hit.id);
      this._redraw();
    });

    this.svg.addEventListener("pointermove", (e) => {
      if (!this.drawing) return;
      const pt = this._getSvgPoint(e);
      this.pointerPos = pt;
      const hit = this._hitTest(pt);
      if (hit && !this.selected.includes(hit.id)) {
        this.selected.push(hit.id);
      }
      this._redraw();
    });

    const finish = () => {
      if (!this.drawing) return;
      this.drawing = false;
      this.pointerPos = null;
      const result = [...this.selected];
      this._redraw();
      if (result.length > 0 && result.length < this.minNodes) {
        this.triggerError();
        this.onTooShort(result);
      } else if (result.length >= this.minNodes) {
        this.onComplete(result);
      }
    };

    this.svg.addEventListener("pointerup", finish);
    this.svg.addEventListener("pointercancel", finish);
  }

  _redraw() {
    const strokeColor = this.errorState ? "#f43f5e" : "#38bdf8";
    let linesHtml = "";
    if (!this.stealth && this.selected.length > 0) {
      const pts = this.selected.map((id) => this.coords.find((c) => c.id === id));
      for (let i = 0; i < pts.length - 1; i++) {
        linesHtml += `<line x1="${pts[i].x}" y1="${pts[i].y}" x2="${pts[i + 1].x}" y2="${pts[i + 1].y}" stroke="${strokeColor}" stroke-width="5" stroke-linecap="round" stroke-opacity="0.8" />`;
      }
      if (this.drawing && this.pointerPos) {
        const last = pts[pts.length - 1];
        linesHtml += `<line x1="${last.x}" y1="${last.y}" x2="${this.pointerPos.x}" y2="${this.pointerPos.y}" stroke="${strokeColor}" stroke-width="4" stroke-linecap="round" stroke-opacity="0.45" />`;
      }
    }
    this.linesGroup.innerHTML = linesHtml;

    let nodesHtml = "";
    for (const c of this.coords) {
      const active = !this.stealth && this.selected.includes(c.id);
      const outerStroke = active ? strokeColor : "rgba(148,163,184,0.35)";
      const outerFill = active ? "rgba(56,189,248,0.14)" : "rgba(15,23,42,0.75)";
      const innerFill = active ? strokeColor : "#64748b";
      nodesHtml += `
        <circle cx="${c.x}" cy="${c.y}" r="20" fill="${outerFill}" stroke="${outerStroke}" stroke-width="2" />
        <circle cx="${c.x}" cy="${c.y}" r="6.5" fill="${innerFill}" />
      `;
    }
    this.nodesGroup.innerHTML = nodesHtml;
  }
}

window.PatternLock = PatternLock;
