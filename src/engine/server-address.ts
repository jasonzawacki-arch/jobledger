// The address a phone is pointed at for its JobLedger server. Only the origin and path are kept: a password,
// query or fragment typed into the address is refused, not silently dropped, so it is never believed to be used.

/** Returns the server base (origin plus path, no trailing slash) for an address typed into the connect box. Throws
 *  with a message the phone can show. The message never repeats what was typed, so a password stays out of it. */
export function serverBase(address: string): string {
  let url: URL;
  try { url = new URL(address.trim()); } catch { throw new Error('Enter the full address, starting with https://'); }
  if (url.username || url.password || url.search || url.hash) {
    throw new Error('Enter just the address (for example https://name.tailnet.ts.net). The password goes in the token box, not the address.');
  }
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
  if (url.protocol !== 'https:' && !(local && url.protocol === 'http:')) throw new Error('The address must start with https://, which Tailscale or your cloud host provides.');
  return url.origin + url.pathname.replace(/\/+$/, '');
}
