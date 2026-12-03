// Google sign-in for Drive sync. The OAuth client ID is public by design (it names the app to Google; it is not a
// secret). Empty: sync is not offered. v1 is file-only (Jason's 2026-12-02 ruling), so the shipped value stays
// empty and the sync code stays behind it for a later release. Tests set window.GSYNC_CLIENT_ID ('' turns sync off)
// for a stand-in for Google.
export const GOOGLE_CLIENT_ID = '';
export const clientId = (): string => {
  const w = window as any;
  return typeof w.GSYNC_CLIENT_ID === 'string' ? w.GSYNC_CLIENT_ID : GOOGLE_CLIENT_ID;
};
