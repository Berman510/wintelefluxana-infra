'use strict';
// Everything here improves pages that already work without it: menus are <details>, showcase tabs are links to
// sections, screenshots are links to the original files, and commands can be selected by hand.
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

// ---------- Header menus: Escape and a click or focus elsewhere close them; one is open at a time.
const menu = $('#site-menu');
const menuButton = $('.menu-button');
const groups = $$('.group', menu || document);
const closeGroups = (except) => groups.forEach((g) => { if (g !== except) g.open = false; });
const setMenu = (open) => {
  menu.classList.toggle('open', open);
  menuButton.setAttribute('aria-expanded', String(open));
};
if (menu && menuButton) {
  groups.forEach((g) => g.addEventListener('toggle', () => { if (g.open) closeGroups(g); }));
  menuButton.addEventListener('click', () => setMenu(!menu.classList.contains('open')));
  document.addEventListener('click', (e) => {
    if (menu.contains(e.target) || menuButton.contains(e.target)) {
      if (e.target.closest('a')) { closeGroups(); setMenu(false); }
      return;
    }
    closeGroups();
    setMenu(false);
  });
  menu.addEventListener('focusout', (e) => {
    if (e.relatedTarget && !menu.contains(e.relatedTarget) && e.relatedTarget !== menuButton) { closeGroups(); setMenu(false); }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    const open = groups.find((g) => g.open);
    if (open) { open.open = false; $('summary', open).focus(); }
    else if (menu.classList.contains('open')) { setMenu(false); menuButton.focus(); }
  });
}

// ---------- Showcase: links to sections become tabs (arrow keys, Home, End). The address follows, so Back works.
const tabList = $('.view-tabs');
if (tabList) {
  const tabs = $$('a', tabList);
  const views = $('.views');
  const panel = (tab) => document.getElementById(tab.hash.slice(1));
  const show = (tab) => {
    tabs.forEach((t) => {
      const on = t === tab;
      t.setAttribute('aria-selected', String(on));
      t.tabIndex = on ? 0 : -1;
      panel(t).classList.toggle('on', on);
    });
    // Keep the chosen tab in sight on small screens without moving the page.
    tabList.scrollTo({ left: tab.offsetLeft - (tabList.clientWidth - tab.offsetWidth) / 2 });
  };
  const fromAddress = () => tabs.find((t) => t.hash === location.hash);
  tabList.setAttribute('role', 'tablist');
  $$('li', tabList).forEach((li) => li.setAttribute('role', 'presentation'));
  tabs.forEach((t) => {
    t.id = 'tab-' + t.hash.slice(1);
    t.setAttribute('role', 'tab');
    t.setAttribute('aria-controls', t.hash.slice(1));
    panel(t).setAttribute('role', 'tabpanel');
    panel(t).setAttribute('aria-labelledby', t.id);
    t.addEventListener('click', (e) => {
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault();
      if (t.getAttribute('aria-selected') === 'true') return;
      history.pushState(null, '', t.hash);
      show(t);
    });
  });
  tabList.addEventListener('keydown', (e) => {
    const i = tabs.indexOf(document.activeElement);
    const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (e.key === ' ') { e.preventDefault(); document.activeElement.click(); return; }
    if (i < 0 || next === undefined) return;
    e.preventDefault();
    const tab = tabs[(next + tabs.length) % tabs.length];
    tab.focus();
    history.replaceState(null, '', tab.hash);
    show(tab);
  });
  views.classList.add('live');
  show(fromAddress() || tabs[0]);
  addEventListener('popstate', () => show(fromAddress() || tabs[0]));
}

// ---------- Canvas overview: healthy, warning, critical. All three are in the page; one is shown.
const states = $('.state-switch');
if (states) {
  states.addEventListener('click', (e) => {
    const button = e.target.closest('button');
    if (!button) return;
    $$('button', states).forEach((b) => b.setAttribute('aria-pressed', String(b === button)));
    $$('[data-state]', states.closest('.view')).forEach((el) => {
      if (!states.contains(el)) el.hidden = el.dataset.state !== button.dataset.state;
    });
  });
}

// ---------- Screenshots open in a dialog. The browser gives it Escape, a focus trap and the return of focus.
const shots = $$('a.zoom, .shot > a').filter((a) => /\.png$/.test(a.pathname));
if (shots.length && window.HTMLDialogElement) {
  const box = document.createElement('dialog');
  box.className = 'lightbox';
  box.setAttribute('aria-label', 'Screenshot');
  box.innerHTML = '<div class="lightbox-bar"><p></p><button type="button" class="button secondary small" aria-pressed="false">Zoom</button>'
    + '<a class="button secondary small">Open original</a><button type="button" class="button primary small">Close</button></div>'
    + '<div class="lightbox-stage" tabindex="0" role="group" aria-label="Screenshot, scrolls at actual size"><img alt=""></div>';
  document.body.append(box);
  const [caption, stage, image, original] = ['p', '.lightbox-stage', 'img', 'a'].map((s) => $(s, box));
  const [size, close] = $$('button', box);
  const setFull = (full) => {
    stage.classList.toggle('full', full);
    size.setAttribute('aria-pressed', String(full));
  };
  shots.forEach((a) => a.addEventListener('click', (e) => {
    if (e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    const shown = $('img', a);
    image.src = a.href;
    image.alt = shown.alt;
    original.href = a.href;
    caption.textContent = a.dataset.caption || $('figcaption', a.closest('figure') || document.createElement('i'))?.textContent.trim() || '';
    const phone = matchMedia('(max-width: 640px)').matches;
    setFull(phone && Number(shown.getAttribute('width')) > Number(shown.getAttribute('height')));
    box.showModal();
    close.focus();
  }));
  size.addEventListener('click', () => setFull(!stage.classList.contains('full')));
  image.addEventListener('click', () => setFull(!stage.classList.contains('full')));
  stage.addEventListener('click', (e) => { if (e.target === stage) box.close(); });
  close.addEventListener('click', () => box.close());
  box.addEventListener('close', () => { image.removeAttribute('src'); });
}

// ---------- Copy buttons on commands, where the clipboard is available (HTTPS or localhost).
const live = document.createElement('p');
live.className = 'sr-only';
live.setAttribute('role', 'status');
document.body.append(live);
if (navigator.clipboard && window.isSecureContext) {
  $$('pre').forEach((pre, i) => {
    const wrap = document.createElement('div');
    wrap.className = 'code-block';
    pre.before(wrap);
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'copy-code';
    button.textContent = 'Copy';
    button.setAttribute('aria-label', 'Copy command block ' + (i + 1));
    button.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(pre.innerText.replace(/\n$/, ''));
        button.textContent = 'Copied';
        live.textContent = 'Commands copied.';
      } catch {
        live.textContent = 'Copy failed. Select and copy the commands by hand.';
      }
      setTimeout(() => { button.textContent = 'Copy'; live.textContent = ''; }, 2000);
    });
    wrap.append(pre, button);
  });
}

// ---------- Tables of three or more columns: labels for the stacked layout on phones. The roles keep them tables there.
$$('.table-wrap table').forEach((table) => {
  const heads = $$('thead th', table);
  if (heads.length < 3) return;
  table.classList.add('stack');
  table.setAttribute('role', 'table');
  $$('thead, tbody', table).forEach((el) => el.setAttribute('role', 'rowgroup'));
  $$('tr', table).forEach((row) => {
    row.setAttribute('role', 'row');
    [...row.cells].forEach((cell, i) => {
      if (cell.tagName === 'TD') { cell.setAttribute('role', 'cell'); cell.dataset.label = heads[i] ? heads[i].firstChild.textContent.trim() : ''; const body = document.createElement('div'); body.append(...cell.childNodes); cell.append(body); }
      else cell.setAttribute('role', cell.closest('thead') ? 'columnheader' : 'rowheader');
    });
  });
});

// ---------- Documents: a link on every heading, and the current section in the contents.
$$('.prose h2[id], .prose h3[id], .prose h4[id]').forEach((h) => {
  const a = document.createElement('a');
  a.className = 'anchor';
  a.href = '#' + h.id;
  a.textContent = '#';
  a.setAttribute('aria-label', 'Link to this section: ' + h.textContent.trim());
  h.append(a);
});
const toc = $('.toc');
if (toc) {
  const small = matchMedia('(max-width: 1020px)');
  const fold = () => { $('details', toc).open = !small.matches; };
  fold();
  small.addEventListener('change', fold);
  const links = $$('a', toc);
  const targets = links.map((a) => document.getElementById(decodeURIComponent(a.hash.slice(1))));
  let waiting = false;
  const mark = () => {
    waiting = false;
    let current = 0;
    targets.forEach((t, i) => { if (t.getBoundingClientRect().top < 140) current = i; });
    links.forEach((a, i) => (i === current ? a.setAttribute('aria-current', 'true') : a.removeAttribute('aria-current')));
  };
  addEventListener('scroll', () => { if (!waiting) { waiting = true; requestAnimationFrame(mark); } }, { passive: true });
  mark();
}

// ---------- Documentation: the list of guides is open beside the text, folded on small screens.
const guides = $('.guides details');
if (guides) {
  const narrow = matchMedia('(max-width: 1020px)');
  const fold = () => { guides.open = !narrow.matches; };
  fold();
  narrow.addEventListener('change', fold);
}
