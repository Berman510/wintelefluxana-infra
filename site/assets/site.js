'use strict';
// Copy buttons: the one-line installer on the home page, and every command block on the guides.
// Only shown where the clipboard API works (HTTPS); without it the commands stay selectable as before.
const canCopy = navigator.clipboard && window.isSecureContext;
async function copyText(text, status, what) {
  try { await navigator.clipboard.writeText(text); status.textContent = what + ' copied.'; }
  catch { status.textContent = 'Copy failed. Select and copy the ' + what.toLowerCase() + ' manually.'; }
}
const button = document.getElementById('copy-command');
const command = document.getElementById('install-command');
const status = document.getElementById('copy-status');
if (button && command && status && canCopy) {
  button.hidden = false;
  button.addEventListener('click', () => copyText(command.textContent, status, 'Command'));
}
if (canCopy) {
  const blocks = document.querySelectorAll('.prose pre');
  if (blocks.length) {
    const live = document.createElement('p');
    live.className = 'sr-only'; live.setAttribute('role', 'status');
    document.body.appendChild(live);
    blocks.forEach((pre, i) => {
      const wrap = document.createElement('div');
      wrap.className = 'code-block';
      pre.parentNode.insertBefore(wrap, pre);
      wrap.appendChild(pre);
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'copy-code'; b.textContent = 'Copy';
      b.setAttribute('aria-label', 'Copy command block ' + (i + 1));
      b.addEventListener('click', async () => {
        await copyText(pre.innerText.replace(/\n$/, ''), live, 'Commands');
        b.textContent = live.textContent.startsWith('Commands copied') ? 'Copied' : 'Copy';
        setTimeout(() => { b.textContent = 'Copy'; }, 2000);
      });
      wrap.appendChild(b);
    });
  }
}

// The tour on the home page moves by itself: a button stops it. With reduced motion the page shows a still picture and no button.
const tourImage = document.getElementById('tour-image');
const tourToggle = document.getElementById('tour-toggle');
if (tourImage && tourToggle && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
  const moving = tourImage.getAttribute('src');
  tourToggle.hidden = false;
  tourToggle.addEventListener('click', () => {
    const pause = tourImage.getAttribute('src') === moving;
    tourImage.src = pause ? tourImage.dataset.still : moving;
    tourToggle.textContent = pause ? 'Play' : 'Pause';
  });
}
