// The Home and Lock Screen widget (owner, 2026-12-20: « Widget iPhone avec vos trois anneaux et la séance du jour »).
// It reads what the app wrote in the app's group (src/widget-native.ts): nothing of its own goes on the network.
/** @type {import('@bacons/apple-targets/app.plugin').ConfigFunction} */
module.exports = config => ({
  type: 'widget',
  name: 'PaceForgeWidget',
  displayName: 'PaceForge',
  bundleIdentifier: '.widget',
  deploymentTarget: '17.0',
  frameworks: ['SwiftUI', 'WidgetKit'],
  colors: {
    $accent: { color: '#0B5F6E', darkColor: '#5FB7C4' },
    $widgetBackground: { color: '#FFFFFF', darkColor: '#111315' },
    sommeil: { color: '#5046E5', darkColor: '#8A83F5' },
    recup: { color: '#0B5F6E', darkColor: '#5FB7C4' },
    entrainement: { color: '#0F1B1F', darkColor: '#F2F4F5' },
    track: { color: '#E6ECEE', darkColor: '#2A2E31' },
  },
  entitlements: {
    'com.apple.security.application-groups': config.ios.entitlements['com.apple.security.application-groups'],
  },
});
