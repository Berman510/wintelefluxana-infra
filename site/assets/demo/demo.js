'use strict';
// The recorded session on /demo.html: linked graphs, one crosshair, a guided story. No library: every recorded second
// is drawn as it is, so there is nothing to thin out and no peak to lose. A second without a reading stays empty.
(() => {
  const MIN_SPAN = 30;

  // ---------- Pure functions (tests/test_demo.py runs them in Node)
  const pad = (n) => String(n).padStart(2, '0');
  // Times are the PC's own local time, whatever time zone the visitor is in.
  const clockText = (data, i) => {
    const d = new Date(Date.parse(data.start) + i * 1000 + data.offset * 60000);
    return `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`;
  };
  const parseClock = (data, text) => {
    const m = /^([01]\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?$/.exec(text || '');
    if (!m) return null;
    const first = new Date(Date.parse(data.start) + data.offset * 60000);
    const start = first.getUTCHours() * 3600 + first.getUTCMinutes() * 60 + first.getUTCSeconds();
    const i = (m[1] * 3600 + m[2] * 60 + Number(m[3] || 0) - start + 86400) % 86400;
    return i <= data.seconds ? i : null;
  };
  const decode = (metric) => {
    let last = 0;
    const scale = 10 ** metric.decimals;
    return metric.values.map((v) => (v === null ? null : (last += v) / scale));
  };
  const clampRange = (from, to, n) => {
    const span = Math.min(n, Math.max(MIN_SPAN, Math.round(to - from)));
    const start = Math.min(n - span, Math.max(0, Math.round(from)));
    return [start, start + span];
  };
  const around = (at, span, n) => clampRange(at - span / 2, at + span / 2, n);
  const zoom = (from, to, at, factor, n) => {
    const span = Math.min(n, Math.max(MIN_SPAN, (to - from) * factor));
    const share = Math.min(1, Math.max(0, (at - from) / (to - from)));
    return clampRange(at - span * share, at - span * share + span, n);
  };
  const nextEvent = (events, at, direction) => {
    const times = [...new Set(events.map((e) => e.at))];
    const found = direction > 0 ? times.find((t) => t > at) : times.reverse().find((t) => t < at);
    return found === undefined ? null : found;
  };
  // Errors at most five seconds apart belong to one failure
  const incidents = (events) => events.reduce((out, e) => {
    const last = out[out.length - 1];
    if (last && e.at - last[last.length - 1].at <= 5) last.push(e); else out.push([e]);
    return out;
  }, []);
  // Anything in the address that does not fit is ignored, piece by piece
  const parseState = (search, data, standard) => {
    const q = new URLSearchParams(search);
    const n = data.seconds;
    const known = data.metrics.map((m) => m.id);
    const from = parseClock(data, q.get('from')), to = parseClock(data, q.get('to')), at = parseClock(data, q.get('at'));
    const wanted = (q.get('show') || '').split(',').filter((id) => known.includes(id));
    const step = /^\d{1,2}$/.test(q.get('step') || '') ? Number(q.get('step')) : 0;
    let range = [0, n];
    if (from !== null && to !== null && to > from) range = clampRange(from, to, n);
    else if (at !== null && /^\d{1,5}$/.test(q.get('span') || '')) range = around(at, Number(q.get('span')), n);
    const cursor = Math.min(n - 1, Math.max(0, at === null ? range[0] : at));
    return { from: range[0], to: range[1], at: cursor, show: wanted.length ? known.filter((id) => wanted.includes(id)) : standard, step };
  };
  const formatState = (data, s, standard) => {
    const q = [];
    if (s.from !== 0 || s.to !== data.seconds) q.push(`from=${clockText(data, s.from)}`, `to=${clockText(data, s.to)}`);
    if (s.at) q.push(`at=${clockText(data, s.at)}`);
    if (s.show.join() !== standard.join()) q.push(`show=${s.show.join()}`);
    if (s.step) q.push(`step=${s.step}`);
    return q.length ? '?' + q.join('&') : '';
  };
  const emptyRuns = (values, from, to) => {
    const runs = [];
    for (let i = from; i < to; i++) {
      if (values[i] !== null) continue;
      const begin = i;
      while (i < to && values[i] === null) i++;
      runs.push([begin, i]);
    }
    return runs;
  };
  const extent = (values, from, to) => {
    let low = null, high = null;
    for (let i = from; i < to; i++) {
      const v = values[i];
      if (v === null) continue;
      if (low === null || v < low) low = v;
      if (high === null || v > high) high = v;
    }
    return low === null ? null : [low, high];
  };
  const tickStep = (span, room) => [5, 10, 30, 60, 120, 300, 600, 1200, 1800, 3600].find((s) => span / s <= room) || 7200;
  const usable = (data) => Boolean(data && data.seconds > 0 && Array.isArray(data.metrics) && data.metrics.length && data.metrics.every((m) => m.values.length === data.seconds));

  if (typeof module !== 'undefined') {
    module.exports = { clockText, parseClock, decode, clampRange, around, zoom, nextEvent, incidents, parseState, formatState, emptyRuns, extent, tickStep, usable };
    return;
  }

  // ---------- The page
  const root = document.getElementById('explorer');
  if (!root) return;
  const $ = (s, el = root) => el.querySelector(s);
  const $$ = (s, el = root) => [...el.querySelectorAll(s)];
  const status = $('.x-status');
  const calm = matchMedia('(prefers-reduced-motion: reduce)');

  const load = () => {
    status.textContent = 'Loading the recording…';
    $('.x-retry').hidden = true;
    let arrived = false;
    window.wtfaRecording = (data) => { arrived = true; if (usable(data)) start(data); else fail('This recording holds no readings.'); };
    const script = document.createElement('script');
    script.src = root.dataset.recording;
    script.onload = () => { if (!arrived) fail('The recording could not be read.'); };
    script.onerror = () => { script.remove(); fail('The recording could not be loaded. Check your connection.'); };
    document.head.append(script);
  };
  const fail = (text) => { status.textContent = text; $('.x-retry').hidden = false; };
  $('.x-retry').addEventListener('click', load);

  const start = (data) => {
    const n = data.seconds;
    const standard = root.dataset.show.split(' ');
    const series = new Map(data.metrics.map((m) => [m.id, { ...m, values: decode(m) }]));
    const failures = incidents(data.events);
    const steps = $$('.x-steps > li');
    const s = parseState(location.search, data, standard);
    if (s.step > steps.length) s.step = 0;
    const graphs = $('.x-graphs'), plot = $('.x-plot'), slider = $('.x-overview'), lane = $('.x-lane');
    const styles = getComputedStyle(document.documentElement);
    const ink = (name) => styles.getPropertyValue(name).trim();
    const color = { line: ink('--accent'), grid: ink('--line'), text: ink('--text-3'), bad: ink('--bad'), empty: '#ffffff0d' };
    const gutter = 46;

    const reading = (m, i) => (m.values[i] === null ? 'no reading' : `${m.values[i].toFixed(m.decimals)} ${m.unit}`);
    const shown = () => s.show.map((id) => series.get(id));
    const say = (text) => { $('.x-live').textContent = text; };
    const describe = () => `${clockText(data, s.at)}. ` + shown().map((m) => `${m.label} ${reading(m, s.at)}`).join(', ');

    // One graph per metric, each with its own axis
    const rows = new Map();
    for (const m of series.values()) {
      const el = document.createElement('div');
      el.className = 'x-graph';
      el.innerHTML = '<p class="x-head"><span></span><b></b><small></small></p><canvas aria-hidden="true"></canvas>';
      $('span', el).textContent = m.label;
      graphs.append(el);
      rows.set(m.id, el);
      const label = document.createElement('label');
      label.innerHTML = '<input type="checkbox"><span></span>';
      $('input', label).value = m.id;
      $('span', label).textContent = m.label;
      $('.x-choose').append(label);
    }

    const context = (canvas) => {
      const w = canvas.clientWidth, h = canvas.clientHeight, ratio = window.devicePixelRatio || 1;
      canvas.width = Math.round(w * ratio);
      canvas.height = Math.round(h * ratio);
      const c = canvas.getContext('2d');
      c.scale(ratio, ratio);
      c.font = `${matchMedia('(min-width: 2000px)').matches ? 13 : 12}px ${ink('--sans')}`;
      return [c, w, h];
    };
    const drawLine = (c, m, from, to, x0, w, top, h) => {
      const [low, high] = m.axis;
      const x = (i) => x0 + (i - from) / (to - from) * w;
      const y = (v) => top + h - (v - low) / (high - low) * h;
      c.fillStyle = color.empty;
      emptyRuns(m.values, from, to).forEach(([a, b]) => c.fillRect(x(a), top, x(b) - x(a), h));
      // Each reading is a level that lasts one second, joined only to a reading right next to it
      c.beginPath();
      let pen = false;
      for (let i = from; i < to; i++) {
        const v = m.values[i];
        if (v === null) { pen = false; continue; }
        if (pen) c.lineTo(x(i), y(v)); else c.moveTo(x(i), y(v));
        c.lineTo(x(i + 1), y(v));
        pen = true;
      }
      c.strokeStyle = color.line;
      c.lineWidth = 1.5;
      c.stroke();
    };
    const drawEvents = (c, from, to, x0, w, h) => {
      c.strokeStyle = color.bad;
      c.lineWidth = 1;
      c.setLineDash([4, 3]);
      data.events.forEach((e) => {
        if (e.at < from || e.at >= to) return;
        const x = Math.round(x0 + (e.at - from) / (to - from) * w) + 0.5;
        c.beginPath(); c.moveTo(x, 0); c.lineTo(x, h); c.stroke();
      });
      c.setLineDash([]);
    };
    const drawGraph = (m) => {
      const [c, width, h] = context($('canvas', rows.get(m.id)));
      const w = width - gutter;
      const [low, high] = m.axis;
      c.textBaseline = 'middle';
      c.textAlign = 'right';
      [0, 0.5, 1].forEach((part) => {
        const y = Math.round(6 + (h - 12) * (1 - part)) + 0.5;
        c.strokeStyle = color.grid;
        c.beginPath(); c.moveTo(gutter, y); c.lineTo(width, y); c.stroke();
        c.fillStyle = color.text;
        c.fillText(String(Number((low + (high - low) * part).toFixed(2))), gutter - 7, y);
      });
      drawLine(c, m, s.from, s.to, gutter, w, 6, h - 12);
      drawEvents(c, s.from, s.to, gutter, w, h);
      const range = extent(m.values, s.from, s.to);
      $('small', rows.get(m.id)).textContent = range ? `${range[0].toFixed(m.decimals)} to ${range[1].toFixed(m.decimals)} in view` : 'no readings in view';
    };
    const drawAxis = () => {
      const [c, width, h] = context($('.x-axis'));
      const w = width - gutter, step = tickStep(s.to - s.from, w / 90);
      const offset = Date.parse(data.start) / 1000 + data.offset * 60;
      c.fillStyle = color.text;
      c.textBaseline = 'middle';
      c.textAlign = 'center';
      for (let i = Math.ceil((s.from + offset) / step) * step - offset; i < s.to; i += step) {
        const x = gutter + (i - s.from) / (s.to - s.from) * w;
        if (x < gutter + 22 || x > width - 26) continue;
        c.fillText(clockText(data, i).slice(0, step < 60 ? 8 : 5), x, h / 2);
      }
    };
    const drawOverview = () => {
      const [c, w, h] = context($('canvas', slider));
      drawLine(c, series.get(root.dataset.overview), 0, n, 0, w, 4, h - 8);
      drawEvents(c, 0, n, 0, w, h);
    };

    let timer = 0;
    // The two failures, as buttons above the graphs
    const marks = failures.map((f) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = clockText(data, f[0].at);
      b.setAttribute('aria-label', `${clockText(data, f[0].at)}: ${f.length} errors from the ${f[0].text}, ${f[0].source} event ${f[0].id}. Go there.`);
      b.addEventListener('click', () => go(f[0].at, 60));
      lane.append(b);
      return [b, f[0].at];
    });

    // A mouse over the graphs only looks: hover is shown, and s.at (the link, the keyboard, playback) stays where it was
    let address = 0, drawn = '', hover = null, spoken = 0;
    const cursor = () => {
      const at = hover === null ? s.at : hover;
      const width = plot.clientWidth - gutter;
      const inside = at >= s.from && at < s.to;
      const line = $('.x-cursor');
      line.hidden = !inside;
      line.style.transform = `translateX(${gutter + (at + 0.5 - s.from) / (s.to - s.from) * width}px)`;
      $('.x-time').textContent = clockText(data, at);
      shown().forEach((m) => {
        const value = $('b', rows.get(m.id));
        value.textContent = reading(m, at);
        value.classList.toggle('none', m.values[at] === null);
      });
      $('.x-here').style.left = `${s.at / n * 100}%`;
      slider.setAttribute('aria-valuenow', s.at);
      if (!timer || performance.now() - spoken > 2000) { spoken = performance.now(); slider.setAttribute('aria-valuetext', describe()); }
      clearTimeout(address);
      address = setTimeout(() => history.replaceState(null, '', location.pathname + formatState(data, s, standard) + location.hash), 400);
    };
    const render = () => {
      hover = null;
      const key = [s.from, s.to, s.show.join(), plot.clientWidth, window.devicePixelRatio].join('|');
      if (key !== drawn) {
        drawn = key;
        rows.forEach((el, id) => { el.hidden = !s.show.includes(id); });
        $$('.x-choose input').forEach((box) => {
          box.checked = s.show.includes(box.value);
          box.disabled = box.checked && s.show.length === 1;
        });
        shown().forEach(drawGraph);
        drawAxis();
        const span = s.to - s.from;
        const frame = $('.x-window');
        frame.style.left = `${s.from / n * 100}%`;
        frame.style.width = `${span / n * 100}%`;
        $$('[data-span]').forEach((b) => b.setAttribute('aria-pressed', String(span === (b.dataset.span === 'all' ? n : Number(b.dataset.span)))));
        $('.x-range').textContent = `${clockText(data, s.from)} to ${clockText(data, s.to)}`;
        marks.forEach(([b, at]) => {
          b.hidden = at < s.from || at >= s.to;
          b.style.left = `${gutter + (at - s.from) / span * (plot.clientWidth - gutter)}px`;
          b.classList.toggle('flip', parseFloat(b.style.left) + 84 > plot.clientWidth);
        });
      }
      cursor();
    };
    const view = (range) => { [s.from, s.to] = range; render(); };
    // Move the crosshair; the window follows when it leaves
    const seek = (at) => {
      s.at = Math.min(n - 1, Math.max(0, Math.round(at)));
      const span = s.to - s.from;
      if (s.at < s.from) [s.from, s.to] = clampRange(s.at - span * 0.1, s.at + span * 0.9, n);
      else if (s.at >= s.to) [s.from, s.to] = clampRange(s.at - span * 0.1, s.at + span * 0.9, n);
      render();
    };
    const go = (at, span) => { stop(); s.at = at; view(around(at, span || Math.min(300, s.to - s.from), n)); say(describe()); };
    const toEvent = (direction) => {
      const at = nextEvent(data.events, s.at, direction);
      if (at === null) say(direction > 0 ? 'No later event.' : 'No earlier event.'); else go(at);
    };

    // Playback, only when asked for
    const playButton = $('.x-play');
    const stop = () => {
      if (!timer) return;
      clearInterval(timer);
      timer = 0;
      playButton.textContent = 'Play';
      cursor();
    };
    const play = () => {
      if (timer) { stop(); return; }
      if (s.at >= n - 1) s.at = s.from;
      playButton.textContent = 'Pause';
      const beat = calm.matches ? 1000 : 100;
      let position = s.at, last = performance.now();
      timer = setInterval(() => {
        const now = performance.now();
        position += (now - last) / 1000 * Number($('.x-speed').value);
        last = now;
        seek(Math.floor(position));
        if (position >= n - 1) stop();
      }, beat);
    };
    playButton.addEventListener('click', play);

    // Mouse: move to read, drag to select a range. Touch: a sideways drag moves the crosshair, the page still scrolls.
    const position = (e) => {
      const box = plot.getBoundingClientRect();
      return s.from + Math.min(0.9999, Math.max(0, (e.clientX - box.left - gutter) / (box.width - gutter))) * (s.to - s.from);
    };
    const select = $('.x-select');
    let drag = null;
    const paint = (e) => {
      const width = plot.clientWidth - gutter, a = Math.min(drag, position(e)), b = Math.max(drag, position(e));
      select.hidden = Math.abs(b - a) / (s.to - s.from) * width < 6;
      select.style.left = `${gutter + (a - s.from) / (s.to - s.from) * width}px`;
      select.style.width = `${(b - a) / (s.to - s.from) * width}px`;
    };
    plot.addEventListener('pointerdown', (e) => {
      if (e.button || e.target.closest('button')) return;
      stop();
      if (e.pointerType === 'mouse') { drag = position(e); plot.setPointerCapture(e.pointerId); e.preventDefault(); }
      seek(Math.floor(position(e)));
    });
    plot.addEventListener('pointermove', (e) => {
      if (timer || (e.pointerType === 'pen' && !e.pressure)) return;
      if (drag !== null) paint(e);
      if (e.pointerType === 'mouse') hover = Math.floor(position(e)); else s.at = Math.floor(position(e));
      cursor();
    });
    plot.addEventListener('pointerleave', () => { if (hover !== null) { hover = null; cursor(); } });
    plot.addEventListener('pointerup', (e) => {
      if (drag === null) return;
      const from = Math.min(drag, position(e)), to = Math.max(drag, position(e)), chosen = !select.hidden;
      drag = null;
      select.hidden = true;
      if (chosen) view(clampRange(from, to, n));
    });
    plot.addEventListener('pointercancel', () => { drag = null; select.hidden = true; });
    plot.addEventListener('dblclick', (e) => { if (!e.target.closest('button')) view([0, n]); });

    // The strip for the whole session: click or drag moves the window; the keyboard works here
    const slide = (e) => {
      const box = slider.getBoundingClientRect();
      const at = Math.min(n - 1, Math.max(0, Math.floor((e.clientX - box.left) / box.width * n)));
      s.at = at;
      view(around(at, s.to - s.from, n));
    };
    slider.addEventListener('pointerdown', (e) => { if (e.button) return; stop(); slider.setPointerCapture(e.pointerId); slide(e); });
    slider.addEventListener('pointermove', (e) => { if (slider.hasPointerCapture(e.pointerId)) slide(e); });
    const keys = {
      ArrowRight: (e) => seek(s.at + (e.shiftKey ? 10 : 1)), ArrowLeft: (e) => seek(s.at - (e.shiftKey ? 10 : 1)),
      ArrowUp: (e) => seek(s.at + (e.shiftKey ? 10 : 1)), ArrowDown: (e) => seek(s.at - (e.shiftKey ? 10 : 1)),
      Home: () => seek(0), End: () => seek(n - 1), PageDown: () => toEvent(1), PageUp: () => toEvent(-1),
      '+': () => view(zoom(s.from, s.to, s.at, 0.5, n)), '=': () => view(zoom(s.from, s.to, s.at, 0.5, n)),
      '-': () => view(zoom(s.from, s.to, s.at, 2, n)), 0: () => view([0, n]), ' ': () => play(),
    };
    slider.addEventListener('keydown', (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey || !Object.hasOwn(keys, e.key)) return;
      e.preventDefault();
      if (e.key !== ' ') stop();
      keys[e.key](e);
    });

    $$('[data-span]').forEach((b) => b.addEventListener('click', () => {
      stop();
      view(b.dataset.span === 'all' ? [0, n] : around(s.at, Number(b.dataset.span), n));
    }));
    $$('[data-failure]').forEach((b) => b.addEventListener('click', () => {
      const f = failures[Number(b.dataset.failure)];
      if (f) go(f[0].at, 60);
    }));
    $$('[data-event]').forEach((b) => b.addEventListener('click', () => toEvent(Number(b.dataset.event))));
    $('.x-choose').addEventListener('change', () => {
      const chosen = $$('.x-choose input').filter((box) => box.checked).map((box) => box.value);
      s.show = data.metrics.map((m) => m.id).filter((id) => chosen.includes(id));
      render();
    });
    const copy = $('.x-copy');
    copy.hidden = !(navigator.clipboard && window.isSecureContext);
    copy.addEventListener('click', async () => {
      let done = 'Link copied';
      try { await navigator.clipboard.writeText(location.origin + location.pathname + formatState(data, s, standard) + '#explore'); } catch { done = 'Copy failed'; }
      copy.textContent = done;
      say(done);
      setTimeout(() => { copy.textContent = 'Copy link'; }, 2000);
    });

    // The guided story: each step is written in the page and brings its own view
    const guide = $('.x-guide'), next = $('.x-next'), back = $('.x-back');
    const tell = (step, move) => {
      s.step = step;
      steps.forEach((li, i) => li.classList.toggle('on', i === step - 1));
      $('.x-intro').hidden = step > 0;
      $('.x-count').textContent = step ? `Step ${step} of ${steps.length}` : 'Guided investigation';
      back.hidden = $('.x-again').hidden = $('.x-leave').hidden = !step;
      next.textContent = !step ? 'Start' : step === steps.length ? 'Finish' : 'Next';
      if (!step || !move) return;
      stop();
      const { from, to, at, show } = steps[step - 1].dataset;
      s.at = parseClock(data, at);
      s.show = show ? data.metrics.map((m) => m.id).filter((id) => show.split(' ').includes(id)) : standard;
      view([parseClock(data, from), parseClock(data, to)]);
      render();
    };
    const leave = () => { stop(); tell(0); s.show = standard; view([0, n]); next.focus(); };
    // On a narrow screen the card sits above the graphs: bring it to the top, so the graphs show below it
    const narrow = matchMedia('(max-width: 1020px)');
    const follow = () => {
      $('.x-steps > li.on').focus({ preventScroll: true });
      if (narrow.matches || guide.getBoundingClientRect().top < 64) guide.scrollIntoView({ block: 'start' });
    };
    next.addEventListener('click', () => {
      if (s.step === steps.length) { leave(); return; }
      tell(s.step + 1, true);
      follow();
    });
    back.addEventListener('click', () => { if (s.step === 1) leave(); else { tell(s.step - 1, true); follow(); } });
    $('.x-again').addEventListener('click', () => tell(s.step, true));
    $('.x-leave').addEventListener('click', leave);
    steps.forEach((li) => { li.tabIndex = -1; });

    slider.setAttribute('aria-valuemax', n - 1);
    status.hidden = true;
    root.classList.add('ready');
    tell(s.step, s.step > 0 && !/[?&](from|at)=/.test(location.search));
    drawOverview();
    render();
    new ResizeObserver(() => { drawOverview(); render(); }).observe(plot);
  };
  load();
})();
