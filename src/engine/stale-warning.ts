// Issue #555: a second tab (or a webview beside a tab) holding an older copy of the record used to
// overwrite every change the other window had made, silently. save() now compares the stored saved_at
// with the one this tab loaded or last wrote, refuses the write when the stored record is newer, and
// fires jobledger:data-stale. This puts one calm line above the app saying so, with a Reload that
// brings the newer record in. Nothing was written, so the newer record is untouched either way.
// Imported by store.ts, the module that fires the event: wherever data is saved on the device.

/** One line above the view, with the Reload. Shown once, however many saves are refused. */
function show(): void {
  if (document.getElementById('stale-banner')) return;
  const el = document.createElement('div');
  el.id = 'stale-banner';
  el.className = 'banner';
  el.setAttribute('role', 'status');
  el.innerHTML = '<span>Your jobs changed in another window. Reload to see them.</span>'
    + '<button class="btn" type="button" data-stale-reload>Reload</button>';
  const wrap = document.querySelector('.wrap'), main = document.getElementById('view');
  if (wrap && main) wrap.insertBefore(el, main); else document.body.prepend(el);
}

document.addEventListener('click', (ev) => {
  if (!(ev.target as HTMLElement).closest<HTMLElement>('[data-stale-reload]')) return;
  location.reload();
});

window.addEventListener('jobledger:data-stale', show);

export {};
