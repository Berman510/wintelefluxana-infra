'use strict';
const button = document.getElementById('copy-command');
const command = document.getElementById('install-command');
const status = document.getElementById('copy-status');
if (button && command && status && navigator.clipboard && window.isSecureContext) {
  button.hidden = false;
  button.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(command.textContent); status.textContent = 'Command copied.'; }
    catch { status.textContent = 'Copy failed. Select and copy the command manually.'; }
  });
}
