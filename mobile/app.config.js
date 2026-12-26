// app.json, plus the Android app's Firebase settings (push: docs/notifications.md). The file is not in this public
// repository: it is the variable GOOGLE_SERVICES_JSON of EAS (production), a path once read by the build
// (.github/workflows/android-play.yml). Without it, the app builds and keeps its own reminders only.
// The runtime version of each platform is its native part's fingerprint (scripts/native-version.mjs): an update sent over
// the air never reaches a version it was not made for (docs/mises-a-jour-app.md).
const withRuntime = config => {
  // The fingerprint being computed cannot hold itself; and an Android permission is no reason for a new iPhone version
  const computed = process.env.PF_NATIVE_VERSION;
  const { bundleIdentifier, entitlements } = config.ios, { package: name, adaptiveIcon } = config.android;
  if (computed === 'ios') return { ...config, android: { package: name, adaptiveIcon } };
  // nor what only the iPhone build reads (scenes, the start without a screen) for a new Android version
  if (computed) {
    const plugins = config.plugins.filter(plugin => plugin !== './plugins/with-background-start').map(plugin => {
      if (plugin[0] !== 'expo-build-properties') return plugin;
      const { enableSceneSupport, ...ios } = plugin[1].ios;
      return [plugin[0], { ...plugin[1], ios }];
    });
    return { ...config, plugins, ios: { bundleIdentifier, entitlements } };
  }
  const native = require('./native-version.json');
  return { ...config, ios: { ...config.ios, runtimeVersion: native.ios }, android: { ...config.android, runtimeVersion: native.android } };
};

module.exports = ({ config: base }) => {
  const config = withRuntime(base);
  const file = process.env.GOOGLE_SERVICES_JSON;
  return file ? { ...config, android: { ...config.android, googleServicesFile: file } } : config;
};
