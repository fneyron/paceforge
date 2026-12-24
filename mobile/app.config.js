// app.json, plus the Android app's Firebase settings (push: docs/notifications.md). The file is not in this public
// repository: it is the variable GOOGLE_SERVICES_JSON of EAS (production), a path once read by the build
// (.github/workflows/android-play.yml). Without it, the app builds and keeps its own reminders only.
module.exports = ({ config }) => {
  const file = process.env.GOOGLE_SERVICES_JSON;
  return file ? { ...config, android: { ...config.android, googleServicesFile: file } } : config;
};
