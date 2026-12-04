// Issue #109: when a saved phone record cannot be read, load() keeps it under its own key and fires
// jobledger:data-corrupt. This puts one line above the app offering that copy back as a download, so
// the user can save it (or send it on) before using the app again. Nothing shows when nothing was set
// aside. Imported by the phone and Play entries, where the data is kept on the device.
const KEY = 'jobledger.data.corrupt';

function keptCopy(): string {
  try { return localStorage.getItem(KEY) || ''; } catch { return ''; }
}

/** The download name carries the device's local date, so a second copy does not overwrite the first. */
function fileName(): string {
  const d = new Date();
  const pad = (n: number): string => (n < 10 ? `0${n}` : String(n));
  return `jobledger-unreadable-data-${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}.json`;
}

function download(text: string): void {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
  a.download = fileName();
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

/** One line above the view, with the download. Added once; a second call does nothing. */
function show(): void {
  const flagged = (window as unknown as { __JL_CORRUPT__?: boolean }).__JL_CORRUPT__ === true;
  if (!flagged || !keptCopy() || document.getElementById('corrupt-banner')) return;
  const el = document.createElement('div');
  el.id = 'corrupt-banner';
  el.className = 'banner corrupt-banner';
  el.setAttribute('role', 'status');
  el.innerHTML = '<span>Saved data could not be read, so JobLedger started empty. The unreadable copy is kept.</span>'
    + '<span class="corrupt-actions"><button class="btn" type="button" data-corrupt-download>Download the copy</button>'
    + '<button class="corrupt-dismiss" type="button" data-corrupt-dismiss aria-label="Dismiss">\u00d7</button></span>';
  const wrap = document.querySelector('.wrap'), main = document.getElementById('view');
  if (wrap && main) wrap.insertBefore(el, main); else document.body.prepend(el);
}

document.addEventListener('click', (ev) => {
  const t = (ev.target as HTMLElement).closest<HTMLElement>('[data-corrupt-download],[data-corrupt-dismiss]');
  if (!t) return;
  const el = document.getElementById('corrupt-banner');
  if (t.dataset.corruptDismiss !== undefined) { el?.remove(); return; }
  const text = keptCopy();
  if (text) download(text); else el?.remove();
});

window.addEventListener('jobledger:data-corrupt', show);
