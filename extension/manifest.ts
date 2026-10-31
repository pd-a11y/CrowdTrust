// Manifest V3 (NFR-CP-1). Host access: X and the API origin only.
export function manifest(apiBaseUrl: string, publicKey: string): chrome.runtime.ManifestV3 {
  const icons = { 16: 'icons/icon-16.png', 32: 'icons/icon-32.png', 48: 'icons/icon-48.png', 128: 'icons/icon-128.png' };
  const x = ['https://x.com/*', 'https://twitter.com/*'];
  return {
    manifest_version: 3,
    name: 'CrowdTrust',
    version: '0.1.0',
    description: 'Check a post on X: its Trust Index, the main reasons and the score history.',
    minimum_chrome_version: '116',
    icons,
    action: { default_title: 'Check with CrowdTrust', default_icon: { 16: icons[16], 32: icons[32] } },
    side_panel: { default_path: 'sidepanel.html' },
    background: { service_worker: 'background.js', type: 'module' },
    permissions: ['sidePanel', 'contextMenus', 'storage', 'identity'],
    host_permissions: [...x, `${new URL(apiBaseUrl).origin}/*`],
    content_scripts: [{ matches: x, js: ['content.js'], run_at: 'document_idle' }],
    ...(publicKey ? { key: publicKey } : {}),
  };
}
