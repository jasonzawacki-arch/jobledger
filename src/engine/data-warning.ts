// Issue #109: when a saved phone record cannot be read, load() keeps it under its own key and fires
// jobledger:data-corrupt. This puts one line above the app offering that copy back as a download, so
// the user can save it (or send it on) before using the app again. Nothing shows when nothing was set
// aside. Imported by the phone and Play entries, where the data is kept on the device.
// Once the copy has been downloaded, the line also offers to remove it from this phone (one confirm).
import { haptic } from '../util';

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

const NOTICE = 'Saved data could not be read, so JobLedger started empty. The unreadable copy is kept.';
const CLOSE = '<button class="corrupt-dismiss" type="button" data-corrupt-dismiss aria-label="Dismiss">×</button>';

/** Paints the line in one of its steps: offer the download; after a download, offer removal; or ask
 * once before removing. Dismiss is in every step and only hides the line, so the copy stays. */
function paint(el: HTMLElement, step: 'offer' | 'saved' | 'confirm'): void {
  if (step === 'confirm') {
    el.innerHTML = '<span>Remove the unreadable copy from this phone? This cannot be undone.</span>'
      + '<span class="corrupt-actions"><button class="btn danger" type="button" data-corrupt-remove-yes>Remove</button>'
      + '<button class="btn" type="button" data-corrupt-remove-no>Keep it</button>' + CLOSE + '</span>';
    return;
  }
  const remove = step === 'saved' ? '<button class="btn danger" type="button" data-corrupt-remove>Remove the copy from this phone</button>' : '';
  el.innerHTML = `<span>${NOTICE}</span>`
    + `<span class="corrupt-actions"><button class="btn" type="button" data-corrupt-download>Download the copy</button>${remove}${CLOSE}</span>`;
}

/** One line above the view, with the download. Added once; a second call does nothing. */
function show(): void {
  const flagged = (window as unknown as { __JL_CORRUPT__?: boolean }).__JL_CORRUPT__ === true;
  if (!flagged || !keptCopy() || document.getElementById('corrupt-banner')) return;
  const el = document.createElement('div');
  el.id = 'corrupt-banner';
  el.className = 'banner corrupt-banner';
  el.setAttribute('role', 'status');
  paint(el, 'offer');
  const wrap = document.querySelector('.wrap'), main = document.getElementById('view');
  if (wrap && main) wrap.insertBefore(el, main); else document.body.prepend(el);
}

document.addEventListener('click', (ev) => {
  const t = (ev.target as HTMLElement).closest<HTMLElement>(
    '[data-corrupt-download],[data-corrupt-dismiss],[data-corrupt-remove],[data-corrupt-remove-yes],[data-corrupt-remove-no]');
  if (!t) return;
  const el = document.getElementById('corrupt-banner');
  if (t.dataset.corruptDismiss !== undefined) { el?.remove(); return; }
  if (t.dataset.corruptRemove !== undefined && el) { paint(el, 'confirm'); return; }
  if (t.dataset.corruptRemoveNo !== undefined && el) { paint(el, 'saved'); return; }
  if (t.dataset.corruptRemoveYes !== undefined) {
    try { localStorage.removeItem(KEY); } catch { /* nothing to remove */ }
    (window as unknown as { __JL_CORRUPT__?: boolean }).__JL_CORRUPT__ = false;
    el?.remove();
    haptic('confirm'); // H-2: the one confirm of a removal
    return;
  }
  const text = keptCopy();
  if (!text) { el?.remove(); return; }
  download(text);
  if (el) paint(el, 'saved');
});

window.addEventListener('jobledger:data-corrupt', show);
