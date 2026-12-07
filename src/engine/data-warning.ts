// Issue #109: when a saved phone record cannot be read, load() keeps it under its own key and fires
// jobledger:data-corrupt. This puts one line above the app offering that copy back as a download, so
// the user can save it (or send it on) before using the app again. Nothing shows when nothing was set
// aside. Imported by the phone and Play entries, where the data is kept on the device.
const KEY = 'jobledger.data.corrupt';
const FILE = 'jobledger-unreadable-data.txt';

function keptCopy(): string {
  try { return localStorage.getItem(KEY) || ''; } catch { return ''; }
}

function download(text: string): void {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
  a.download = FILE;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

/** Once the copy is downloaded, the banner offers to let it go. Added once; the download stays for another try. */
function offerRemoval(el: HTMLElement | null): void {
  const actions = el?.querySelector('.corrupt-actions');
  if (!actions || actions.querySelector('[data-corrupt-remove]')) return;
  const btn = document.createElement('button');
  btn.className = 'btn';
  btn.type = 'button';
  btn.dataset.corruptRemove = '';
  btn.textContent = 'Remove the copy from this phone';
  actions.insertBefore(btn, actions.querySelector('[data-corrupt-dismiss]'));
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
  const t = (ev.target as HTMLElement).closest<HTMLElement>('[data-corrupt-download],[data-corrupt-dismiss],[data-corrupt-remove]');
  if (!t) return;
  const el = document.getElementById('corrupt-banner');
  if (t.dataset.corruptDismiss !== undefined) { el?.remove(); return; }
  if (t.dataset.corruptRemove !== undefined) {
    if (!window.confirm('Remove the kept copy from this phone? This cannot be undone.')) return;
    try { localStorage.removeItem(KEY); } catch { return; }  // storage unavailable: the copy and the line stay
    el?.remove();
    return;
  }
  const text = keptCopy();
  if (text) { download(text); offerRemoval(el); } else el?.remove();
});

window.addEventListener('jobledger:data-corrupt', show);
